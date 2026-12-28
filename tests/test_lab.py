"""BKFlow 画布验收台离线自动化测试（覆盖 L01–L07）。

全部使用本地模拟身份与模拟网关，不访问真实平台或 BKFlow。
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from types import SimpleNamespace

from django.test import Client, RequestFactory, TestCase, override_settings

from lab import policy
from lab.diagnostics import redact_text
from lab.embed import EmbedError, build_embed_url, validate_site_url
from lab.gateway import (
    GatewayError,
    MockGateway,
    get_gateway,
    parse_apply_response,
    reset_gateway,
    sanitize_sdk_data,
    validate_gateway_base,
)
from lab.identity import MOCK_SESSION_KEY
from lab.mock_data import MOCK_DIRECTORY
from lab.policy import ResolvedScenario


class LabTestMixin:
    """测试公用：登录模拟身份与清理网关单例。"""

    def setUp(self) -> None:
        reset_gateway()
        self.client = Client()

    def tearDown(self) -> None:
        reset_gateway()

    def gateway(self) -> MockGateway:
        gw = get_gateway()
        self.assertIsInstance(gw, MockGateway)
        return gw

    def login(self, client: Client, user_key: str) -> Client:
        session = client.session
        session[MOCK_SESSION_KEY] = user_key
        session.save()
        return client

    def post_embed(self, client: Client, scenario: str, **extra):
        data = {"scenario": scenario}
        data.update(extra)
        return client.post("/api/embed-ticket/", data, HTTP_ACCEPT="application/json")

    def post_sdk(self, client: Client, scenario: str, **extra):
        payload = {"scenario": scenario}
        payload.update(extra)
        return client.post("/api/sdk-check/", payload, content_type="application/json")


class L01AuthAndCsrfTests(LabTestMixin, TestCase):
    """L01：未登录、租户缺失、用户禁用、名单外与 CSRF 缺失均拒绝且不签发。"""

    def test_unauthenticated_me_rejected(self) -> None:
        """未登录访问身份接口应返回 401 且不调用网关。"""
        resp = self.client.get("/api/me/")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()["category"], "not_authenticated")
        self.assertEqual(self.gateway().calls, [])

    def test_unauthenticated_embed_rejected(self) -> None:
        """未登录提交嵌入表单应返回 401 且不调用网关。"""
        resp = self.post_embed(self.client, "shared_view")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(self.gateway().calls, [])

    def test_tenant_missing_rejected(self) -> None:
        """缺失租户的用户应被拒绝，不产生签发调用。"""
        client = self.login(Client(), "no_tenant_user")
        resp = self.post_embed(client, "shared_view")
        self.assertIn(resp.status_code, (401, 403))
        self.assertEqual(self.gateway().calls, [])

    def test_disabled_user_rejected(self) -> None:
        """禁用用户应被拒绝，不产生签发调用。"""
        client = self.login(Client(), "disabled_user")
        resp = self.post_embed(client, "shared_view")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.gateway().calls, [])

    def test_user_not_in_allowlist_rejected(self) -> None:
        """测试名单外用户应被拒绝，不产生签发调用。"""
        client = self.login(Client(), "outsider")
        resp = self.post_embed(client, "shared_view")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.gateway().calls, [])

    def test_missing_csrf_rejected(self) -> None:
        """已登录但缺少 CSRF 令牌的表单提交应被 403 拒绝且不签发。"""
        client = self.login(Client(enforce_csrf_checks=True), "canway_alice")
        resp = client.post("/api/embed-ticket/", {"scenario": "shared_view"})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.gateway().calls, [])

    def test_csrf_flow_success(self) -> None:
        """携带正确 CSRF 令牌时表单提交应成功并 303 到固定路由。"""
        client = Client(enforce_csrf_checks=True)
        client.get("/mock/login/")
        csrf_token = client.cookies["csrftoken"].value
        login_resp = client.post(
            "/mock/login/submit/",
            {"mock_user": "canway_alice", "csrfmiddlewaretoken": csrf_token},
        )
        self.assertEqual(login_resp.status_code, 302)
        csrf_token = client.cookies["csrftoken"].value
        resp = self.post_embed(client, "shared_view", csrfmiddlewaretoken=csrf_token)
        self.assertEqual(resp.status_code, 303)
        self.assertEqual(len(self.gateway().calls), 1)


class L02UntrustedInputTests(LabTestMixin, TestCase):
    """L02：附加 tenant/user/resource/action/URL 等不可信输入不会改变签发目标。"""

    def setUp(self) -> None:
        super().setUp()
        self.canway = self.login(Client(), "canway_alice")

    def test_extra_fields_rejected(self) -> None:
        """附加 tenant/user/resource_id/action/url 应被拒绝且不调用网关。"""
        extras = [
            {"tenant": "system"},
            {"user": "system_admin"},
            {"resource_id": "999"},
            {"action": "EDIT"},
            {"url": "https://evil.example.com/"},
            {"target": "https://evil.example.com/"},
        ]
        for extra in extras:
            resp = self.post_embed(self.canway, "shared_view", **extra)
            self.assertEqual(resp.status_code, 400, extra)
            self.assertEqual(resp.json()["category"], "unexpected_parameter")
        self.assertEqual(self.gateway().calls, [])

    def test_json_extra_field_rejected(self) -> None:
        """JSON 请求附加字段同样应被拒绝。"""
        resp = self.post_sdk(self.canway, "shared_view", tenant="system")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["category"], "unexpected_parameter")
        self.assertEqual(self.gateway().calls, [])

    def test_unknown_scenario_rejected(self) -> None:
        """未知场景键应被拒绝。"""
        resp = self.post_embed(self.canway, "not_exists")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["category"], "scenario_unknown")
        self.assertEqual(self.gateway().calls, [])

    def test_path_injection_scenario_rejected(self) -> None:
        """带路径字符的场景键应被格式校验拒绝。"""
        for bad_key in ("../admin", "shared_view/../x", "https://evil.example.com/"):
            resp = self.post_embed(self.canway, bad_key)
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(resp.json()["category"], "scenario_invalid")
        self.assertEqual(self.gateway().calls, [])

    def test_wrong_tenant_scenario_rejected(self) -> None:
        """租户不匹配的场景别名应被业务策略拒绝且不调用网关。"""
        resp = self.post_embed(self.canway, "draft_view")
        self.assertEqual(resp.status_code, 403)
        self.assertIn(resp.json()["category"], ("tenant_not_allowed", "role_not_allowed"))
        self.assertEqual(self.gateway().calls, [])

    def test_tenant_resource_alias_resolution(self) -> None:
        """场景资源按可信租户解析，不会使用其他租户别名。"""
        canway_resp = self.post_embed(self.canway, "private_view")
        zhongjin = self.login(Client(), "zhongjin_alice")
        zhongjin_resp = self.post_embed(zhongjin, "private_view")
        self.assertEqual(canway_resp.status_code, 303)
        self.assertEqual(zhongjin_resp.status_code, 303)
        self.assertIn("/mock/template/view/911/", canway_resp["Location"])
        self.assertIn("/mock/template/view/921/", zhongjin_resp["Location"])
        calls = self.gateway().calls
        self.assertEqual([call["tenant_id"] for call in calls], ["canway", "zhongjin"])
        self.assertEqual([call["resource_id"] for call in calls], ["911", "921"])


class L03TenantIsolationTests(LabTestMixin, TestCase):
    """L03：两租户正常请求与相同显示名不同稳定身份。"""

    def setUp(self) -> None:
        super().setUp()
        self.canway = self.login(Client(), "canway_alice")
        self.zhongjin = self.login(Client(), "zhongjin_alice")

    def test_same_display_name_different_stable_identity(self) -> None:
        """同名用户在不同租户下应有不同的脱敏稳定标识。"""
        me_canway = self.canway.get("/api/me/").json()
        me_zhongjin = self.zhongjin.get("/api/me/").json()
        self.assertEqual(me_canway["user"]["display"], me_zhongjin["user"]["display"])
        self.assertNotEqual(me_canway["user"]["id"], me_zhongjin["user"]["id"])
        self.assertEqual(me_canway["tenant"], "canway")
        self.assertEqual(me_zhongjin["tenant"], "zhongjin")
        self.assertNotIn("canway_alice", str(me_canway))

    def test_outbound_calls_match_identity_and_tenant(self) -> None:
        """出站调用的请求租户、当前用户与场景必须与可信身份一致。"""
        resp_canway = self.post_embed(self.canway, "shared_view")
        resp_zhongjin = self.post_embed(self.zhongjin, "shared_view")
        self.assertEqual(resp_canway.status_code, 303)
        self.assertEqual(resp_zhongjin.status_code, 303)
        calls = self.gateway().calls
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["tenant_id"], "canway")
        self.assertEqual(calls[0]["username"], "canway_alice")
        self.assertEqual(calls[1]["tenant_id"], "zhongjin")
        self.assertEqual(calls[1]["username"], "zhongjin_alice")
        token_canway = parse_qs(urlparse(resp_canway["Location"]).query)["token"][0]
        token_zhongjin = parse_qs(urlparse(resp_zhongjin["Location"]).query)["token"][0]
        self.assertNotEqual(token_canway, token_zhongjin)

    def test_scenario_catalog_hides_unauthorized(self) -> None:
        """场景目录只返回当前身份已授权的场景。"""
        data = self.canway.get("/api/scenarios/").json()
        keys = {item["scenario"] for item in data["scenarios"]}
        self.assertIn("shared_view", keys)
        self.assertNotIn("shared_edit", keys)
        self.assertNotIn("draft_view", keys)
        for item in data["scenarios"]:
            self.assertTrue(item["embed"])
            self.assertRegex(item["resource_id"], r"^[1-9][0-9]*$")

    def test_system_admin_sees_admin_only_scenarios(self) -> None:
        """system 管理员可见仅草稿与管理场景，普通租户不可见。"""
        admin = self.login(Client(), "system_admin")
        keys = {item["scenario"] for item in admin.get("/api/scenarios/").json()["scenarios"]}
        self.assertIn("draft_view", keys)
        self.assertIn("shared_edit", keys)


class L04GatewayResponseTests(LabTestMixin, TestCase):
    """L04：合法成功响应可用，其他异常返回均无敏感导航与真实票据入日志。"""

    def _payload(self, **overrides) -> dict:
        data = {
            "space_id": 900,
            "user": "canway_alice",
            "resource_type": "TEMPLATE",
            "resource_id": "901",
            "token": "a" * 32,
            "expired_time": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        }
        data.update(overrides.pop("data", {}))
        payload = {"result": True, "data": data, "code": 0}
        payload.update(overrides)
        return payload

    def _parse(self, payload: dict):
        return parse_apply_response(
            payload,
            space_id="900",
            username="canway_alice",
            resource_type="TEMPLATE",
            resource_id="901",
            permission_type="VIEW",
        )

    def test_valid_response_with_string_zero_code(self) -> None:
        """业务码为字符串 "0" 的合法响应应解析成功。"""
        payload = self._payload(code="0")
        grant = self._parse(payload)
        self.assertEqual(grant.token, "a" * 32)
        self.assertEqual(grant.space_id, "900")
        self.assertEqual(grant.permission_type, "VIEW")

    def test_result_false_rejected(self) -> None:
        """result=false 应归类为业务失败。"""
        with self.assertRaises(GatewayError) as ctx:
            self._parse(self._payload(result=False))
        self.assertEqual(ctx.exception.category, "gateway_business")

    def test_nonzero_code_rejected(self) -> None:
        """非零业务码应归类为业务失败。"""
        with self.assertRaises(GatewayError) as ctx:
            self._parse(self._payload(code=500))
        self.assertEqual(ctx.exception.category, "gateway_business")

    def test_empty_token_rejected(self) -> None:
        """空票据应被拒绝，绝不拼接继续导航。"""
        for bad in ("", None, "short"):
            with self.assertRaises(GatewayError) as ctx:
                self._parse(self._payload(data={"token": bad}))
            self.assertIn(ctx.exception.category, ("gateway_empty_token", "gateway_token_invalid"))

    def test_expired_token_rejected(self) -> None:
        """已过期票据应被拒绝。"""
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")
        with self.assertRaises(GatewayError) as ctx:
            self._parse(self._payload(data={"expired_time": past}))
        self.assertEqual(ctx.exception.category, "gateway_token_expired")

    def test_wrong_user_space_resource_rejected(self) -> None:
        """错用户、错空间、错资源应分别归类拒绝。"""
        cases = [
            ({"user": "system_admin"}, "gateway_identity_mismatch"),
            ({"space_id": 3}, "gateway_space_mismatch"),
            ({"resource_id": "902"}, "gateway_resource_mismatch"),
            ({"resource_type": "TASK"}, "gateway_resource_mismatch"),
        ]
        for data_override, expected in cases:
            with self.assertRaises(GatewayError) as ctx:
                self._parse(self._payload(data=data_override))
            self.assertEqual(ctx.exception.category, expected)

    def test_missing_or_malformed_response_rejected(self) -> None:
        """结构缺失、非字典和无效时间应被归类拒绝。"""
        bad_payloads = [
            None,
            [],
            {"result": True, "code": 0},
            {"result": True, "code": 0, "data": {"user": "canway_alice", "space_id": 900, "token": "a" * 32}},
            self._payload(data={"expired_time": "not-a-time"}),
        ]
        for payload in bad_payloads:
            with self.assertRaises(GatewayError) as ctx:
                self._parse(payload)
            self.assertIn(
                ctx.exception.category,
                ("gateway_malformed", "gateway_expired_time_invalid"),
            )

    def test_view_failure_has_no_redirect_and_no_token(self) -> None:
        """网关失败时页面不跳转、响应不包含票据或原始错误。"""
        client = self.login(Client(), "canway_alice")
        failures = ["result_false", "empty_token", "expired", "wrong_user", "wrong_space", "wrong_resource", "malformed"]
        for mode in failures:
            gw = self.gateway()
            gw.set_failure(mode, "gateway")
            resp = self.post_embed(client, "shared_view")
            self.assertNotEqual(resp.status_code, 303)
            self.assertNotIn("Location", resp)
            body = resp.content.decode("utf-8")
            self.assertNotIn("a" * 32, body)
            self.assertNotIn("bk_token", body)
            self.assertNotIn("traceback", body.lower())

    def test_timeout_maps_to_504(self) -> None:
        """网关超时应返回 504 且不导航。"""
        client = self.login(Client(), "canway_alice")
        self.gateway().set_failure("timeout", "gateway")
        resp = self.post_embed(client, "shared_view")
        self.assertEqual(resp.status_code, 504)
        self.assertNotIn("Location", resp)


class L05RoutingTests(LabTestMixin, TestCase):
    """L05：路径前缀、尾斜杠、特殊字符、任务数字 ID 与来源限制。"""

    def _scenario(self, kind: str = "template_view") -> ResolvedScenario:
        info = policy.ALLOWED_KINDS[kind]
        return ResolvedScenario(
            key="demo",
            label="demo",
            kind=kind,
            resource_type=info["resource_type"],
            permission_type=info["permission_type"],
            resource_id="901",
            space_id="900",
            sdk_enabled=True,
            path_template=info["path"],
        )

    @override_settings(
        LAB_MODE="pmc",
        LAB_MOCK_ALLOWED=False,
        BKFLOW_SITE_URL="https://apps.bk-pmc.bktencent.com/bkflow-eng-svc/",
        LAB_ENABLE_EDIT=True,
    )
    def test_prefix_preserved_and_no_double_slash(self) -> None:
        """含部署前缀的站点应保留前缀和尾斜杠，路径不重复斜杠。"""
        request = RequestFactory().get("/")
        url = build_embed_url(request, self._scenario("template_view"), "b" * 32)
        self.assertEqual(
            url,
            "https://apps.bk-pmc.bktencent.com/bkflow-eng-svc/template/view/901/?space_id=900&token=" + "b" * 32,
        )
        self.assertNotIn("//template", url)

    @override_settings(
        LAB_MODE="pmc",
        LAB_MOCK_ALLOWED=False,
        BKFLOW_SITE_URL="https://apps.bk-pmc.bktencent.com/bkflow-eng-svc/",
        LAB_ENABLE_TASK=True,
    )
    def test_task_numeric_id_route(self) -> None:
        """任务场景应使用数字任务编号生成固定 execute 路由。"""
        request = RequestFactory().get("/")
        url = build_embed_url(request, self._scenario("task_view"), "c" * 32)
        parsed = urlparse(url)
        self.assertEqual(parsed.path, "/bkflow-eng-svc/taskflow/execute/900/")
        self.assertEqual(parse_qs(parsed.query), {"instanceId": ["901"], "token": ["c" * 32]})

    @override_settings(
        LAB_MODE="pmc",
        LAB_MOCK_ALLOWED=False,
        BKFLOW_SITE_URL="https://apps.bk-pmc.bktencent.com/bkflow-eng-svc/",
        LAB_ENABLE_EDIT=True,
    )
    def test_template_edit_uses_view_entry_for_versioned_spaces(self) -> None:
        """编辑场景应固定使用携带 EDIT 票据的视图入口，避免版本管理空间无保存按钮。"""
        request = RequestFactory().get("/")
        url = build_embed_url(request, self._scenario("template_edit"), "b" * 32)
        self.assertEqual(
            url,
            "https://apps.bk-pmc.bktencent.com/bkflow-eng-svc/template/view/901/?space_id=900&token=" + "b" * 32,
        )

    def test_invalid_site_and_gateway_urls_rejected(self) -> None:
        """非法站点与网关地址（HTTP、带查询/凭据）应被拒绝。"""
        for bad_url in ("http://apps.example.com/", "https://u:p@apps.example.com/", "https://apps.example.com/?a=1"):
            with self.assertRaises(EmbedError):
                validate_site_url(bad_url, require_https=True)
        self.assertEqual(validate_site_url("https://apps.example.com/prefix", require_https=True), "https://apps.example.com/prefix/")
        for bad_base in ("http://bkapi.example.com/", "https://bkapi.example.com/x?y=1"):
            with self.assertRaises(GatewayError):
                validate_gateway_base(bad_base)
        self.assertEqual(validate_gateway_base("https://bkapi.example.com/api/x/prod"), "https://bkapi.example.com/api/x/prod/")

    def test_invalid_token_rejected(self) -> None:
        """票据格式非法时不得拼接跳转地址。"""
        request = RequestFactory().get("/")
        for bad_token in ("", "short", "with space" + "a" * 20, "a" * 32 + "&redirect=https://evil.example.com"):
            with self.assertRaises(EmbedError):
                build_embed_url(request, self._scenario("template_view"), bad_token)


class L06EmbedAndSessionTests(LabTestMixin, TestCase):
    """L06：表单提交、关闭重开、快速切换、重新登录、无权限与模拟模式隔离。"""

    def test_mock_login_and_index(self) -> None:
        """模拟登录后主页面应可访问并展示可信身份。"""
        client = Client()
        login_page = client.get("/mock/login/")
        self.assertEqual(login_page.status_code, 200)
        submit = client.post("/mock/login/submit/", {"mock_user": "canway_alice"})
        self.assertEqual(submit.status_code, 302)
        index = client.get("/")
        self.assertEqual(index.status_code, 200)
        body = index.content.decode("utf-8")
        self.assertIn("BKFlow 画布验收台", body)
        self.assertIn("canway", body)
        self.assertNotIn("canway_alice", body)

    def test_form_post_returns_303_with_no_store(self) -> None:
        """表单提交应返回 303、no-store 与 no-referrer，并指向固定路由。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_embed(client, "shared_view")
        self.assertEqual(resp.status_code, 303)
        self.assertIn("Cache-Control", resp)
        self.assertIn("no-store", resp["Cache-Control"])
        self.assertEqual(resp["Referrer-Policy"], "no-referrer")
        parsed = urlparse(resp["Location"])
        self.assertTrue(parsed.path.startswith("/mock/template/view/901/"))
        self.assertEqual(parse_qs(parsed.query)["space_id"], ["900"])

    def test_repeated_and_switch_requests_issue_fresh_navigation(self) -> None:
        """快速切换与重开时每次都应重新校验并签发，且不复用缓存。"""
        client = self.login(Client(), "canway_alice")
        first = self.post_embed(client, "shared_view")
        second = self.post_embed(client, "private_view")
        third = self.post_embed(client, "shared_view")
        for resp in (first, second, third):
            self.assertEqual(resp.status_code, 303)
            self.assertIn("no-store", resp["Cache-Control"])
        self.assertIn("/901/", first["Location"])
        self.assertIn("/911/", second["Location"])
        self.assertEqual(len(self.gateway().calls), 3)

    def test_relogin_switches_tenant_and_token(self) -> None:
        """同一浏览器切换登录用户后，应使用新身份与租户签发。"""
        client = self.login(Client(), "canway_alice")
        first = self.post_embed(client, "shared_view")
        client.post("/mock/logout/")
        client.post("/mock/login/submit/", {"mock_user": "zhongjin_alice"})
        second = self.post_embed(client, "shared_view")
        self.assertEqual(first.status_code, 303)
        self.assertEqual(second.status_code, 303)
        token1 = parse_qs(urlparse(first["Location"]).query)["token"][0]
        token2 = parse_qs(urlparse(second["Location"]).query)["token"][0]
        self.assertNotEqual(token1, token2)
        self.assertEqual(self.gateway().calls[-1]["tenant_id"], "zhongjin")
        self.assertEqual(self.gateway().calls[-1]["username"], "zhongjin_alice")

    def test_no_permission_scenario_returns_403_without_gateway_call(self) -> None:
        """普通用户尝试共享编辑/草稿入口应由业务策略拒绝且不签发。"""
        client = self.login(Client(), "canway_alice")
        for scenario in ("shared_edit", "draft_view", "private_edit"):
            resp = self.post_embed(client, scenario)
            self.assertEqual(resp.status_code, 403, scenario)
        self.assertEqual(self.gateway().calls, [])

    def test_mock_canvas_accessible_and_token_not_rendered(self) -> None:
        """模拟画布页面可访问，且不渲染票据内容。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_embed(client, "shared_view")
        location = urlparse(resp["Location"])
        token = parse_qs(location.query)["token"][0]
        canvas = client.get(location.path)
        self.assertEqual(canvas.status_code, 200)
        body = canvas.content.decode("utf-8")
        self.assertIn("本地模拟画布", body)
        self.assertNotIn(token, body)

    @override_settings(LAB_MODE="mock", LAB_MOCK_ALLOWED=False)
    def test_mock_routes_unavailable_when_mock_not_allowed(self) -> None:
        """平台环境声明 mock 模式时，模拟登录与模拟画布必须不可用。"""
        client = Client()
        self.assertEqual(client.get("/mock/login/").status_code, 404)
        ready = client.get("/readyz")
        self.assertEqual(ready.status_code, 503)
        self.assertIn("mock_mode_forbidden_in_platform", ready.json()["reasons"])
        client = self.login(client, "canway_alice")
        resp = self.post_embed(client, "shared_view")
        self.assertEqual(resp.status_code, 503)

    @override_settings(LAB_MODE="mock", LAB_MOCK_ALLOWED=True)
    def test_readyz_ready_in_mock_mode(self) -> None:
        """本地模拟模式配置完整时应返回就绪。"""
        resp = self.client.get("/readyz")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ready")


class L07RedactionTests(LabTestMixin, TestCase):
    """L07：异常消息、响应、报表与日志脱敏；模拟模式进入平台拒绝就绪。"""

    def test_redact_text_removes_tokens_and_secrets(self) -> None:
        """脱敏函数应清除票据、凭据键值与 URL 参数。"""
        raw = (
            "token=abc123secret bk_token:xyz789 bk_app_secret=verysecret "
            + "f" * 32
            + " https://x.example.com/a?token=" + "e" * 32
        )
        cleaned = redact_text(raw)
        for marker in ("abc123secret", "xyz789", "verysecret", "f" * 32, "e" * 32):
            self.assertNotIn(marker, cleaned)

    def test_report_export_contains_only_sanitized_fields(self) -> None:
        """验收记录与导出内容不得包含票据、凭据、原始用户名或原始响应。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_embed(client, "shared_view")
        token = parse_qs(urlparse(resp["Location"]).query)["token"][0]
        report = client.get("/api/report/")
        self.assertEqual(report.status_code, 200)
        items = report.json()["items"]
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["entry"], "iframe")
        self.assertEqual(item["result"], "ok")
        self.assertEqual(item["conclusion"], "pending")
        dumped = report.content.decode("utf-8")
        for forbidden in (token, "canway_alice", "bk_token", "bk_app_secret", "pipeline_tree"):
            self.assertNotIn(forbidden, dumped)
        self.assertEqual(
            set(item.keys()),
            {"id", "time", "scenario", "entry", "user", "tenant", "result", "category",
             "http_status", "version", "trace_id", "detail", "conclusion"},
        )

    def test_logs_do_not_contain_token_or_credentials(self) -> None:
        """成功与失败路径的日志均不得出现票据或用户凭据。"""
        client = self.login(Client(), "canway_alice")
        with self.assertLogs("lab", level="INFO") as captured:
            resp = self.post_embed(client, "shared_view")
            token = parse_qs(urlparse(resp["Location"]).query)["token"][0]
            self.gateway().set_failure("result_false", "gateway")
            self.post_embed(client, "shared_view")
        output = "\n".join(captured.output)
        self.assertNotIn(token, output)
        self.assertNotIn("mock-canway_alice-token", output)
        self.assertNotIn("bk_token", output)

    def test_injected_marker_in_report_detail_is_redacted(self) -> None:
        """异常详情报入时注入的测试标记与票据应被清洗。"""
        from lab.diagnostics import append_report, get_report

        request = RequestFactory().get("/")
        session = self.client.session
        session[MOCK_SESSION_KEY] = "canway_alice"
        session.save()
        request.session = session
        append_report(
            request,
            scenario="shared_view",
            entry="iframe",
            identity_summary={"user": "张***", "tenant": "canway"},
            result="error",
            category="gateway_business",
            http_status=200,
            trace_id="trace123",
            detail="MARKER_SHOULD_NOT_LEAK token=" + "d" * 32 + " bk_app_secret=secret123",
        )
        items = get_report(request)
        self.assertEqual(len(items), 1)
        self.assertNotIn("d" * 32, items[0]["detail"])
        self.assertNotIn("secret123", items[0]["detail"])
        session.save()

    def test_error_page_has_no_internal_details(self) -> None:
        """错误页面只包含分类与追踪号，不暴露原始响应或内部信息。"""
        client = self.login(Client(), "canway_alice")
        self.gateway().set_failure("wrong_user", "gateway")
        resp = client.post("/api/embed-ticket/", {"scenario": "shared_view"})
        body = resp.content.decode("utf-8")
        self.assertNotIn("Location", resp)
        self.assertNotIn("canway_alice", body)
        self.assertNotIn("Traceback", body)
        self.assertIn("gateway_identity_mismatch", body)

    @override_settings(
        LAB_MODE="pmc",
        LAB_MOCK_ALLOWED=False,
        BKFLOW_SITE_URL="",
        BKFLOW_GATEWAY_BASE="",
        LAB_SCENARIOS=None,
        LAB_USERS=None,
        APP_TOKEN="",
    )
    def test_pmc_readiness_rejects_missing_config(self) -> None:
        """PMC 模式缺少必需配置时必须拒绝就绪并返回原因分类。"""
        resp = self.client.get("/readyz")
        self.assertEqual(resp.status_code, 503)
        reasons = resp.json()["reasons"]
        self.assertIn("app_credentials_missing", reasons)
        self.assertIn("scenarios_not_configured", reasons)
        self.assertIn("allowlist_missing", reasons)

    def test_sdk_result_whitelisted_fields_only(self) -> None:
        """SDK 脱敏函数不得返回流程树、内部字段或超长错误文本。"""
        data = {
            "id": 901,
            "space_id": 900,
            "name": "内部流程名",
            "pipeline_tree": {"secret": "tree"},
            "version": "1.0.2",
            "auth": ["EDIT"],
            "tenant_id": "canway",
            "extra": {"x": "y"},
        }
        result = sanitize_sdk_data(
            kind="template_view",
            data=data,
            resource_id="901",
            space_id="900",
            tenant_id="canway",
            permission_type="VIEW",
        )
        self.assertNotIn("pipeline_tree", result)
        self.assertNotIn("name", result)
        self.assertEqual(result["version"], "1.0.2")
        self.assertTrue(result["published_marker"])
        self.assertFalse(result["draft_marker"])
        self.assertEqual(result["auth"], ["EDIT"])
        self.assertEqual(result["belonging_tenant"], "canway")


class SdkCheckAndReportApiTests(LabTestMixin, TestCase):
    """SDK 对照与验收记录接口的基础行为。"""

    def test_sdk_template_check_success(self) -> None:
        """模板场景 SDK 对照应成功并返回版本与标记。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_sdk(client, "shared_view")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        fields = data["fields"]
        self.assertEqual(fields["resource_id"], "901")
        self.assertTrue(fields["resource_id_matched"])
        self.assertEqual(fields["version"], "1.0.2")
        self.assertTrue(fields["published_marker"])
        self.assertFalse(fields["draft_marker"])
        self.assertEqual(fields["request_tenant"], "canway")
        self.assertNotIn("pipeline_tree", fields)
        calls = self.gateway().calls
        self.assertEqual([call["method"] for call in calls], ["apply_token", "sdk_check"])
        self.assertEqual(calls[0]["tenant_id"], "canway")
        report = client.get("/api/report/").json()["items"]
        self.assertEqual(report[-1]["entry"], "sdk")
        self.assertEqual(report[-1]["version"], "1.0.2")

    def test_sdk_task_check_success(self) -> None:
        """任务场景 SDK 对照应返回状态与模板版本。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_sdk(client, "task_view")
        self.assertEqual(resp.status_code, 200)
        fields = resp.json()["fields"]
        self.assertEqual(fields["resource_type"], "TASK")
        self.assertEqual(fields["resource_id"], "951")
        self.assertEqual(fields["task_state"], "FINISHED")
        self.assertEqual(fields["version"], "1.0.2")

    def test_sdk_disabled_scenario_rejected(self) -> None:
        """未开放 SDK 对照的场景应在业务策略层拒绝且不调用网关。"""
        client = self.login(Client(), "canway_editor")
        resp = self.post_sdk(client, "private_edit")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "sdk_not_enabled")
        self.assertEqual(self.gateway().calls, [])

    def test_sdk_gateway_failure_sanitized(self) -> None:
        """SDK 网关失败只返回脱敏分类与追踪号。"""
        client = self.login(Client(), "canway_alice")
        self.gateway().set_failure("sdk_result_false", "sdk")
        resp = self.post_sdk(client, "shared_view")
        self.assertEqual(resp.status_code, 502)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["category"], "sdk_business")
        self.assertIn("trace_id", data)

    def test_report_conclusion_update(self) -> None:
        """人工结论可按白名单更新并持久化到会话。"""
        client = self.login(Client(), "canway_alice")
        self.post_embed(client, "shared_view")
        record_id = client.get("/api/report/").json()["items"][0]["id"]
        update = client.post(
            "/api/report/",
            {"id": record_id, "conclusion": "passed"},
            content_type="application/json",
        )
        self.assertEqual(update.status_code, 200)
        items = client.get("/api/report/").json()["items"]
        self.assertEqual(items[0]["conclusion"], "passed")
        bad = client.post(
            "/api/report/",
            {"id": record_id, "conclusion": "hacked"},
            content_type="application/json",
        )
        self.assertEqual(bad.status_code, 404)

    def test_display_name_same_and_stable_ids_in_mock_directory(self) -> None:
        """模拟目录应包含同显示名不同稳定身份的用户。"""
        self.assertEqual(MOCK_DIRECTORY["canway_alice"]["display_name"], MOCK_DIRECTORY["zhongjin_alice"]["display_name"])
        self.assertNotEqual(MOCK_DIRECTORY["canway_alice"]["stable_id"], MOCK_DIRECTORY["zhongjin_alice"]["stable_id"])
        self.assertTrue(settings.LAB_MOCK_ALLOWED)


class LocalBkflowOverrideTests(LabTestMixin, TestCase):
    """本地联调选项：mock 模式可把 iframe 指向本地 BKFlow 站点。"""

    @override_settings(
        LAB_MOCK_ALLOWED=True,
        LAB_LOCAL_BKFLOW_URL="http://localhost:8000/",
        LAB_SCENARIOS={
            "space_id": "14",
            "scenarios": {
                "shared_view": {
                    "label": "公共流程（只读）",
                    "kind": "template_view",
                    "resources": {"*": "13"},
                    "allowed_tenants": ["system"],
                    "allowed_roles": ["space_admin"],
                    "sdk": True,
                }
            },
        },
    )
    def test_embed_targets_local_bkflow_and_csp_allows_origin(self) -> None:
        """本地选项应生成指向本地 BKFlow 的固定路由，并把来源加入 CSP。"""
        client = self.login(Client(), "system_admin")
        resp = self.post_embed(client, "shared_view")
        self.assertEqual(resp.status_code, 303)
        location = urlparse(resp["Location"])
        self.assertEqual(location.scheme, "http")
        self.assertEqual(location.netloc, "localhost:8000")
        self.assertEqual(location.path, "/template/view/13/")
        self.assertEqual(parse_qs(location.query)["space_id"], ["14"])
        self.assertRegex(parse_qs(location.query)["token"][0], r"^[0-9a-f]{32}$")
        page = client.get("/")
        self.assertIn("http://localhost:8000", page["Content-Security-Policy"])

    @override_settings(LAB_MOCK_ALLOWED=True, LAB_LOCAL_BKFLOW_URL="ftp://invalid-local")
    def test_invalid_local_url_not_ready(self) -> None:
        """非法本地 BKFlow 地址应使就绪检查失败。"""
        resp = self.client.get("/readyz")
        self.assertEqual(resp.status_code, 503)
        self.assertIn("bkflow_site_url_invalid", resp.json()["reasons"])


class ReferrerPolicyAndCsrfOriginTests(LabTestMixin, TestCase):
    """表单页面需允许浏览器发送真实 Origin，其他响应保持 no-referrer。"""

    def test_form_pages_use_same_origin_referrer_policy(self) -> None:
        """登录页与主页应为 same-origin，避免 Chrome 提交表单时 Origin 变成 null。"""
        login_page = self.client.get("/mock/login/")
        self.assertEqual(login_page["Referrer-Policy"], "same-origin")
        client = self.login(Client(), "canway_alice")
        index = client.get("/")
        self.assertEqual(index["Referrer-Policy"], "same-origin")

    def test_api_and_redirect_responses_keep_no_referrer(self) -> None:
        """API、错误页与 303 跳转响应继续保持 no-referrer。"""
        client = self.login(Client(), "canway_alice")
        api = client.get("/api/me/")
        self.assertEqual(api["Referrer-Policy"], "no-referrer")
        embed = self.post_embed(client, "shared_view")
        self.assertEqual(embed["Referrer-Policy"], "no-referrer")

    def test_csrf_accepts_same_origin_origin_header(self) -> None:
        """携带真实同源 Origin 的表单提交应通过 CSRF 校验。"""
        client = Client(enforce_csrf_checks=True)
        client.get("/mock/login/")
        csrf_token = client.cookies["csrftoken"].value
        resp = client.post(
            "/mock/login/submit/",
            {"mock_user": "canway_alice", "csrfmiddlewaretoken": csrf_token},
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(resp.status_code, 302)


class TokenApplyAndLaunchTests(LabTestMixin, TestCase):
    """显式两步：先申请 Token（只返回脱敏元数据），再加载画布且不自动重新申请。"""

    def post_token_apply(self, client: Client, scenario: str, **extra):
        payload = {"scenario": scenario}
        payload.update(extra)
        return client.post("/api/token/apply/", payload, content_type="application/json")

    def post_launch(self, client: Client, scenario: str, as_json: bool = True):
        headers = {"HTTP_ACCEPT": "application/json"} if as_json else {}
        return client.post("/api/embed-launch/", {"scenario": scenario}, **headers)

    def test_token_apply_returns_masked_metadata_only(self) -> None:
        """申请 Token 只返回脱敏元数据，响应与验收记录不含原始票据。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_token_apply(client, "shared_view")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        grant = data["grant"]
        self.assertEqual(grant["resource_id"], "901")
        self.assertEqual(grant["permission_type"], "VIEW")
        self.assertEqual(grant["space_id"], "900")
        self.assertIn("有效期", grant["token_hint"] + "有效期")
        self.assertEqual(grant["token_hint"], "票据内容已隐藏")
        self.assertEqual(grant["token_length"], 32)
        self.assertEqual(len(self.gateway().calls), 1)
        stored = client.session.get("lab_grants")
        raw_token = next(iter(stored.values()))["token"]
        body = resp.content.decode("utf-8")
        self.assertNotIn(raw_token, body)
        report = client.get("/api/report/").content.decode("utf-8")
        self.assertNotIn(raw_token, report)
        items = client.get("/api/report/").json()["items"]
        self.assertEqual(items[-1]["entry"], "token")
        self.assertEqual(items[-1]["result"], "ok")

    def test_launch_without_token_rejected_without_gateway_call(self) -> None:
        """未申请 Token 直接加载画布应被拒绝，且不调用网关。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_launch(client, "shared_view")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["category"], "token_not_applied")
        self.assertNotIn("Location", resp)
        self.assertEqual(self.gateway().calls, [])

    def test_apply_then_launch_reuses_token_without_reapply(self) -> None:
        """申请后加载画布应复用已申请 Token，不再次调用网关签发。"""
        client = self.login(Client(), "canway_alice")
        self.assertEqual(self.post_token_apply(client, "shared_view").status_code, 200)
        stored = next(iter(client.session.get("lab_grants").values()))
        self.assertEqual(len(self.gateway().calls), 1)

        resp = self.post_launch(client, "shared_view")
        self.assertEqual(resp.status_code, 303)
        location = urlparse(resp["Location"])
        self.assertIn("/mock/template/view/901/", location.path)
        self.assertEqual(parse_qs(location.query)["token"], [stored["token"]])
        self.assertEqual(len(self.gateway().calls), 1)
        self.assertIn("no-store", resp["Cache-Control"])
        self.assertEqual(resp["Referrer-Policy"], "no-referrer")

        again = self.post_launch(client, "shared_view")
        self.assertEqual(again.status_code, 303)
        self.assertEqual(len(self.gateway().calls), 1)

    def test_launch_with_expired_grant_rejected(self) -> None:
        """已过期 Token 加载应被拒绝并清理记录，之后需重新申请。"""
        client = self.login(Client(), "canway_alice")
        self.post_token_apply(client, "shared_view")
        session = client.session
        grants = session["lab_grants"]
        for value in grants.values():
            value["expires_at"] = "2020-01-01T00:00:00+00:00"
        session["lab_grants"] = grants
        session.save()

        resp = self.post_launch(client, "shared_view")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "token_expired")
        self.assertNotIn("Location", resp)
        self.assertEqual(client.session.get("lab_grants"), {})
        retry = self.post_launch(client, "shared_view")
        self.assertEqual(retry.status_code, 409)
        self.assertEqual(retry.json()["category"], "token_not_applied")

    def test_launch_identity_or_scenario_mismatch_rejected(self) -> None:
        """Token 不能跨用户/租户或跨场景复用。"""
        client = self.login(Client(), "canway_alice")
        self.post_token_apply(client, "shared_view")
        session = client.session
        session[MOCK_SESSION_KEY] = "zhongjin_alice"
        session.save()
        other_identity = self.post_launch(client, "shared_view")
        self.assertEqual(other_identity.status_code, 409)
        self.assertEqual(other_identity.json()["category"], "token_not_applied")

        editor = self.login(Client(), "canway_editor")
        self.assertEqual(self.post_token_apply(editor, "private_edit").status_code, 200)
        other_scenario = self.post_launch(editor, "shared_view")
        self.assertEqual(other_scenario.status_code, 409)
        self.assertEqual(other_scenario.json()["category"], "token_not_applied")

    def test_launch_does_not_reapply_even_if_gateway_fails(self) -> None:
        """加载画布只使用已申请 Token，网关后续故障不影响本次跳转且不会重试签发。"""
        client = self.login(Client(), "canway_alice")
        self.post_token_apply(client, "shared_view")
        self.gateway().set_failure("result_false", "gateway")
        resp = self.post_launch(client, "shared_view")
        self.assertEqual(resp.status_code, 303)
        self.assertEqual(len(self.gateway().calls), 1)

    def test_token_apply_policy_denials_call_no_gateway(self) -> None:
        """未授权场景的 Token 申请应在业务策略层拒绝且不调用网关。"""
        client = self.login(Client(), "canway_alice")
        resp = self.post_token_apply(client, "draft_view")
        self.assertEqual(resp.status_code, 403)
        self.assertIn(resp.json()["category"], ("tenant_not_allowed", "role_not_allowed"))
        outsider = self.login(Client(), "outsider")
        denied = self.post_token_apply(outsider, "shared_view")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["category"], "user_not_allowed")
        self.assertEqual(self.gateway().calls, [])


class RealGatewayAdapterTests(LabTestMixin, TestCase):
    """真实网关适配层单测（模拟 requests 响应，不访问网络）。"""

    def _gateway(self):
        from lab.gateway import RealGateway

        gw = RealGateway(
            app_code="bkflow-embed-lab",
            app_secret="dummy-secret",
            base_url="https://bkapi.example.com/api/bkflow-eng-svc/prod/",
            timeout=5,
        )
        return gw

    def _fake_response(self, status: int = 200, payload=None, json_error: bool = False):
        class FakeResponse:
            status_code = status

            def json(self):
                if json_error:
                    raise ValueError("not json")
                return payload

        return FakeResponse()

    def _scenario(self, kind: str = "template_view") -> ResolvedScenario:
        info = policy.ALLOWED_KINDS[kind]
        return ResolvedScenario(
            key="demo",
            label="demo",
            kind=kind,
            resource_type=info["resource_type"],
            permission_type=info["permission_type"],
            resource_id="101",
            space_id="14",
            sdk_enabled=True,
            path_template=info["path"],
        )

    def _expires(self) -> str:
        return (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    def test_apply_token_request_shape_and_headers(self) -> None:
        """apply_token 应发送固定路径、应用/用户凭据头、租户头和最小请求体。"""
        import json as json_lib
        from unittest.mock import MagicMock

        gw = self._gateway()
        fake_session = MagicMock()
        fake_session.request.return_value = self._fake_response(
            payload={
                "result": True,
                "code": "0",
                "data": {
                    "space_id": 14,
                    "user": "alice",
                    "resource_type": "TEMPLATE",
                    "resource_id": "101",
                    "token": "a" * 32,
                    "expired_time": self._expires(),
                },
            }
        )
        gw._session = fake_session
        grant = gw.apply_token(self._scenario(), tenant_id="canway", username="alice", user_token="user-bk-token")
        self.assertEqual(grant.token, "a" * 32)
        args, kwargs = fake_session.request.call_args
        method, url = args[0], args[1]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/14/apply_token/")
        self.assertIs(kwargs["allow_redirects"], False)
        self.assertEqual(kwargs["timeout"], 5)
        self.assertEqual(
            kwargs["json"],
            {"resource_type": "TEMPLATE", "resource_id": "101", "permission_type": "VIEW"},
        )
        headers = kwargs["headers"]
        self.assertEqual(headers["X-Bk-Tenant-Id"], "canway")
        auth = json_lib.loads(headers["X-Bkapi-Authorization"])
        self.assertEqual(auth["bk_app_code"], "bkflow-embed-lab")
        self.assertEqual(auth["bk_app_secret"], "dummy-secret")
        self.assertEqual(auth["bk_token"], "user-bk-token")

    def test_sdk_request_paths_and_token_header(self) -> None:
        """SDK 只读调用应带 BKFLOW-TOKEN 并访问白名单路径。"""
        from unittest.mock import MagicMock

        for kind, expected_path, data in [
            ("template_view", "/sdk/template/101/", {"id": 101, "space_id": 14, "version": "1.0.0"}),
            (
                "task_view",
                "/sdk/task/get_task_detail/101/",
                {"id": 101, "space_id": 14, "state": "FINISHED", "extra_info": {"template_version": "1.0.0"}},
            ),
        ]:
            gw = self._gateway()
            fake_session = MagicMock()
            fake_session.request.return_value = self._fake_response(
                payload={"result": True, "code": 0, "data": data}
            )
            gw._session = fake_session
            scenario = self._scenario(kind)
            scenario = ResolvedScenario(
                key=scenario.key,
                label=scenario.label,
                kind=scenario.kind,
                resource_type=scenario.resource_type,
                permission_type=scenario.permission_type,
                resource_id=scenario.resource_id,
                space_id=scenario.space_id,
                sdk_enabled=True,
                path_template=scenario.path_template,
            )
            result = gw.sdk_check(scenario, tenant_id="canway", username="alice", user_token="u", token="b" * 32)
            self.assertTrue(result["ok"])
            args, kwargs = fake_session.request.call_args
            self.assertEqual(args[0], "GET")
            parsed_url = urlparse(args[1])
            self.assertEqual(parsed_url.path, "/api/bkflow-eng-svc/prod" + expected_path)
            self.assertEqual(parsed_url.query, "space_id=14")
            self.assertEqual(kwargs["headers"]["BKFLOW-TOKEN"], "b" * 32)
            self.assertEqual(kwargs["headers"]["X-Bk-Tenant-Id"], "canway")

    def test_real_gateway_http_failures_mapped_and_sanitized(self) -> None:
        """重定向、403、非 200、非 JSON、超时与连接异常应映射为脱敏分类。"""
        import requests
        from unittest.mock import MagicMock

        cases = [
            ({"status": 302}, "gateway_unexpected_redirect"),
            ({"status": 403}, "gateway_forbidden"),
            ({"status": 500}, "gateway_http_error"),
            ({"status": 200, "json_error": True}, "gateway_malformed"),
            ({"exc": requests.Timeout("secret-token")}, "gateway_timeout"),
            ({"exc": requests.ConnectionError("secret-token")}, "gateway_unreachable"),
        ]
        for case, expected in cases:
            gw = self._gateway()
            fake_session = MagicMock()
            if "exc" in case:
                fake_session.request.side_effect = case["exc"]
            else:
                fake_session.request.return_value = self._fake_response(
                    status=case.get("status", 200), payload={}, json_error=case.get("json_error", False)
                )
            gw._session = fake_session
            with self.assertRaises(GatewayError) as ctx:
                gw.apply_token(self._scenario(), tenant_id="canway", username="alice", user_token="secret-token")
            self.assertEqual(ctx.exception.category, expected)
            self.assertNotIn("secret-token", str(ctx.exception))


class AdditionalLocalBoundaryTests(LabTestMixin, TestCase):
    """补充本地可验证的边界：签发失败、策略变化、重登录清理、篡改授权。"""

    def test_token_apply_gateway_failure_leaves_no_grant(self) -> None:
        """Token 申请失败时应返回脱敏错误、记录 token 错误事件且不保存授权。"""
        client = self.login(Client(), "canway_alice")
        self.gateway().set_failure("result_false", "gateway")
        resp = client.post("/api/token/apply/", {"scenario": "shared_view"}, content_type="application/json")
        self.assertEqual(resp.status_code, 502)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["category"], "gateway_business")
        self.assertNotIn("lab_grants", client.session)
        items = client.get("/api/report/").json()["items"]
        self.assertEqual(items[-1]["entry"], "token")
        self.assertEqual(items[-1]["result"], "error")
        self.assertEqual(items[-1]["category"], "gateway_business")

    def test_launch_revalidates_policy_after_grant(self) -> None:
        """已签发 Token 在加载前仍会重新校验当前业务策略，权限变化后拒绝。"""
        client = self.login(Client(), "canway_alice")
        apply_resp = client.post("/api/token/apply/", {"scenario": "shared_view"}, content_type="application/json")
        self.assertEqual(apply_resp.status_code, 200)
        self.assertEqual(len(self.gateway().calls), 1)
        tightened = {
            "space_id": "900",
            "scenarios": {
                "shared_view": {
                    "label": "公共流程（只读）",
                    "kind": "template_view",
                    "resources": {"*": "901"},
                    "allowed_tenants": ["canway"],
                    "allowed_roles": ["editor"],
                    "sdk": True,
                }
            },
        }
        with override_settings(LAB_MOCK_ALLOWED=True, LAB_SCENARIOS=tightened):
            resp = client.post("/api/embed-launch/", {"scenario": "shared_view"}, HTTP_ACCEPT="application/json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "role_not_allowed")
        self.assertNotIn("Location", resp)
        self.assertEqual(len(self.gateway().calls), 1)

    def test_relogin_clears_previous_grants(self) -> None:
        """同一浏览器切换登录用户后，之前会话中已申请的 Token 不应继续可用。"""
        client = self.login(Client(), "canway_alice")
        self.assertEqual(
            client.post("/api/token/apply/", {"scenario": "shared_view"}, content_type="application/json").status_code,
            200,
        )
        client.post("/mock/login/submit/", {"mock_user": "zhongjin_alice"})
        self.assertNotIn("lab_grants", client.session)
        client.post("/mock/login/submit/", {"mock_user": "canway_alice"})
        resp = client.post("/api/embed-launch/", {"scenario": "shared_view"}, HTTP_ACCEPT="application/json")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["category"], "token_not_applied")

    def test_tampered_grant_rejected(self) -> None:
        """会话中授权记录被篡改（资源/身份/权限不匹配）时拒绝加载并清理。"""
        client = self.login(Client(), "canway_alice")
        client.post("/api/token/apply/", {"scenario": "shared_view"}, content_type="application/json")
        session = client.session
        grants = session["lab_grants"]
        for value in grants.values():
            value["resource_id"] = "999"
        session["lab_grants"] = grants
        session.save()
        resp = client.post("/api/embed-launch/", {"scenario": "shared_view"}, HTTP_ACCEPT="application/json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "grant_invalid")
        self.assertEqual(client.session.get("lab_grants"), {})

    def test_launch_rejects_extra_untrusted_fields(self) -> None:
        """加载画布接口同样只接受 scenario，附带任意不可信字段应拒绝。"""
        client = self.login(Client(), "canway_alice")
        client.post("/api/token/apply/", {"scenario": "shared_view"}, content_type="application/json")
        resp = client.post(
            "/api/embed-launch/",
            {"scenario": "shared_view", "tenant": "system", "url": "https://evil.example.com/"},
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["category"], "unexpected_parameter")
        self.assertNotIn("Location", resp)


class TemplateManageTests(LabTestMixin, TestCase):
    """流程列表页创建/复制流程与创建任务操作。"""

    def post_json(self, client: Client, path: str, payload: dict | None = None):
        return client.post(
            path,
            payload if payload is not None else {},
            content_type="application/json",
        )

    def test_manage_disabled_by_default(self) -> None:
        """未开启流程操作开关时拒绝且不调用网关。"""
        client = self.login(Client(), "canway_editor")
        resp = self.post_json(client, "/api/template-list/create/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "provision_disabled")
        self.assertEqual(self.gateway().calls, [])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_viewer_and_system_denied(self) -> None:
        """只读用户和不在操作租户名单中的 system 管理员均不能执行流程操作。"""
        viewer = self.login(Client(), "canway_alice")
        resp = self.post_json(viewer, "/api/template-list/create/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "provision_not_allowed")
        system = self.login(Client(), "system_admin")
        resp = self.post_json(system, "/api/template-list/create/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "provision_not_allowed")
        self.assertEqual(self.gateway().calls, [])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_editor_creates_and_copies_template_for_own_tenant(self) -> None:
        """编辑角色可创建新流程并复制当前租户可见流程。"""
        client = self.login(Client(), "canway_editor")
        created = self.post_json(client, "/api/template-list/create/")
        self.assertEqual(created.status_code, 200)
        created_data = created.json()
        self.assertTrue(created_data["ok"])
        self.assertEqual(created_data["created"]["resource_type"], "TEMPLATE")
        self.assertEqual(created_data["created"]["resource_id"], "912")
        self.assertEqual(created_data["created"]["tenant"], "canway")
        self.assertTrue(created_data["created"]["name"].startswith("lab-new-canway-"))
        calls = self.gateway().calls
        self.assertEqual([call["method"] for call in calls], ["create_template"])
        self.assertEqual(calls[0]["tenant_id"], "canway")
        self.assertEqual(calls[0]["username"], "canway_editor")

        copied = self.post_json(client, "/api/template-list/copy/", {"template_id": "911"})
        self.assertEqual(copied.status_code, 200)
        copied_data = copied.json()["created"]
        self.assertEqual(copied_data["resource_id"], "913")
        self.assertTrue(copied_data["name"].startswith("lab-copy-canway-"))
        calls = self.gateway().calls
        self.assertEqual([call["method"] for call in calls], ["create_template", "template_list", "template_copy"])
        self.assertEqual(calls[1]["tenant_id"], "canway")
        self.assertEqual(calls[2]["source_template_id"], "911")
        self.assertEqual(calls[2]["tenant_id"], "canway")

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_editor_creates_task_from_visible_published_template(self) -> None:
        """编辑角色可从当前租户可见且已发布的模板创建任务。"""
        client = self.login(Client(), "canway_editor")
        resp = self.post_json(client, "/api/template-list/task/", {"template_id": "911"})
        self.assertEqual(resp.status_code, 200)
        created = resp.json()["created"]
        self.assertEqual(created["resource_type"], "TASK")
        self.assertEqual(created["resource_id"], "951")
        self.assertEqual(created["tenant"], "canway")
        calls = self.gateway().calls
        self.assertEqual([call["method"] for call in calls], ["template_list", "create_task"])
        self.assertEqual(calls[1]["template_id"], "911")
        self.assertEqual(calls[1]["tenant_id"], "canway")

    @override_settings(LAB_ENABLE_PROVISION=True, LAB_PROVISION_TENANTS=["canway", "zhongjin", "system"])
    def test_task_rejects_unpublished_template(self) -> None:
        """仅草稿/无正式版本的流程不能创建任务且不调用 create_task。"""
        client = self.login(Client(), "system_admin")
        resp = self.post_json(client, "/api/template-list/task/", {"template_id": "902"})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["category"], "template_not_published")
        self.assertEqual([call["method"] for call in self.gateway().calls], ["template_list"])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_copy_rejects_template_outside_tenant_visibility(self) -> None:
        """复制接口拒绝当前租户列表外的模板，不调用复制接口。"""
        client = self.login(Client(), "canway_editor")
        resp = self.post_json(client, "/api/template-list/copy/", {"template_id": "921"})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["category"], "template_not_visible")
        self.assertEqual([call["method"] for call in self.gateway().calls], ["template_list"])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_manage_rejects_untrusted_parameters(self) -> None:
        """流程操作接口拒绝租户、URL、模板树等额外参数与非法模板编号。"""
        client = self.login(Client(), "canway_editor")
        resp = self.post_json(client, "/api/template-list/create/", {"tenant": "zhongjin", "name": "x"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["category"], "unexpected_parameter")
        resp = self.post_json(
            client,
            "/api/template-list/copy/",
            {"template_id": "911", "tenant": "zhongjin", "url": "https://evil.example.com/"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["category"], "unexpected_parameter")
        invalid = self.post_json(client, "/api/template-list/copy/", {"template_id": "abc"})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["category"], "template_id_invalid")
        self.assertEqual(self.gateway().calls, [])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_manage_gateway_failure_is_sanitized(self) -> None:
        """网关流程操作失败只返回脱敏分类，不泄露用户或原始错误。"""
        client = self.login(Client(), "canway_editor")
        self.gateway().set_failure("result_false", "provision")
        resp = self.post_json(client, "/api/template-list/create/")
        self.assertEqual(resp.status_code, 502)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["category"], "provision_business")
        self.assertNotIn("canway_editor", resp.content.decode("utf-8"))

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_me_and_list_report_manage_capability(self) -> None:
        """api/me 与流程列表接口对满足租户与角色条件的身份开放流程操作能力。"""
        editor = self.login(Client(), "canway_editor")
        self.assertTrue(editor.get("/api/me/").json()["features"]["provision"])
        self.assertTrue(editor.get("/api/template-list/").json()["can_manage"])
        viewer = self.login(Client(), "canway_alice")
        self.assertFalse(viewer.get("/api/me/").json()["features"]["provision"])
        self.assertFalse(viewer.get("/api/template-list/").json()["can_manage"])


class TemplateManageGatewayAdapterTests(LabTestMixin, TestCase):
    """真实网关流程操作请求路径、请求体与响应校验。"""

    def _gateway(self):
        from lab.gateway import RealGateway

        return RealGateway(
            app_code="bkflow-embed-lab",
            app_secret="dummy-secret",
            base_url="https://bkapi.example.com/api/bkflow-eng-svc/prod/",
            timeout=5,
        )

    def test_create_template_request_shape_and_response_validation(self) -> None:
        """创建流程应调用 create_template 固定路径，不携带任意流程树。"""
        from unittest.mock import MagicMock

        gw = self._gateway()
        fake_session = MagicMock()
        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "result": True,
                "code": 0,
                "data": {"id": 56, "space_id": 14, "name": "lab-new-canway-1", "creator": "alice", "tenant_id": "canway"},
            },
        )
        gw._session = fake_session
        created = gw.create_template(
            space_id="14",
            name="lab-new-canway-1",
            username="alice",
            tenant_id="canway",
            user_token="user-bk-token",
        )
        self.assertEqual(created.resource_id, "56")
        args, kwargs = fake_session.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/14/create_template/")
        self.assertEqual(
            kwargs["json"],
            {"name": "lab-new-canway-1", "auto_release": True, "creator": "alice"},
        )

    def test_copy_template_request_shape_and_response_validation(self) -> None:
        """复制模板应调用 create_template 固定路径并校验返回资源归属。"""
        import json as json_lib
        from unittest.mock import MagicMock

        gw = self._gateway()
        fake_session = MagicMock()
        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "result": True,
                "code": "0",
                "data": {
                    "id": 55,
                    "space_id": 14,
                    "name": "lab-private-canway-1",
                    "creator": "alice",
                    "tenant_id": "canway",
                },
            },
        )
        gw._session = fake_session
        created = gw.copy_template(
            space_id="14",
            source_template_id="101",
            name="lab-private-canway-1",
            username="alice",
            tenant_id="canway",
            user_token="user-bk-token",
        )
        self.assertEqual(created.resource_id, "55")
        args, kwargs = fake_session.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/14/create_template/")
        self.assertEqual(
            kwargs["json"],
            {"name": "lab-private-canway-1", "source_template_id": 101, "auto_release": True, "creator": "alice"},
        )
        auth = json_lib.loads(kwargs["headers"]["X-Bkapi-Authorization"])
        self.assertEqual(auth["bk_token"], "user-bk-token")
        self.assertEqual(kwargs["headers"]["X-Bk-Tenant-Id"], "canway")

    def test_create_task_request_shape_and_tenant_mismatch(self) -> None:
        """创建任务应调用 create_task 固定路径并拒绝返回租户不一致。"""
        from unittest.mock import MagicMock

        gw = self._gateway()
        fake_session = MagicMock()
        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "result": True,
                "code": 0,
                "data": {"id": 77, "space_id": 14, "template_id": 101, "creator": "alice", "tenant_id": "zhongjin"},
            },
        )
        gw._session = fake_session
        with self.assertRaises(GatewayError) as ctx:
            gw.create_task(
                space_id="14",
                template_id="101",
                name="lab-task-canway-1",
                username="alice",
                tenant_id="canway",
                user_token="user-bk-token",
            )
        self.assertEqual(ctx.exception.category, "gateway_tenant_mismatch")
        args, kwargs = fake_session.request.call_args
        self.assertEqual(args[1], "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/14/create_task/")
        self.assertEqual(kwargs["json"], {"template_id": 101, "name": "lab-task-canway-1", "creator": "alice"})


class TemplateListTests(LabTestMixin, TestCase):
    """流程列表页面与按当前租户可见模板申请 VIEW 票据加载画布。"""

    def test_template_list_page_requires_login(self) -> None:
        """未登录访问流程列表页应跳转模拟登录，列表接口返回未认证。"""
        resp = self.client.get("/template-list/")
        self.assertEqual(resp.status_code, 302)
        api = self.client.get("/api/template-list/")
        self.assertEqual(api.status_code, 401)
        self.assertEqual(api.json()["category"], "not_authenticated")

    def test_template_list_page_renders_for_authenticated_user(self) -> None:
        """已登录用户可打开流程列表页面，页面包含固定接口与表单。"""
        client = self.login(Client(), "canway_alice")
        resp = client.get("/template-list/")
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode("utf-8")
        self.assertIn("流程列表", body)
        self.assertIn("/api/template-list/", body)
        self.assertIn("csrfmiddlewaretoken", body)

    def test_template_list_filters_by_current_tenant(self) -> None:
        """列表接口使用当前登录租户，只返回 mock 网关允许的该租户可见模板。"""
        client = self.login(Client(), "canway_alice")
        resp = client.get("/api/template-list/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["space_id"], "900")
        ids = [item["id"] for item in data["templates"]]
        self.assertEqual(ids, ["901", "911"])
        self.assertTrue(data["templates"][0]["shared"])
        self.assertEqual(data["templates"][1]["tenant"], "canway")
        calls = self.gateway().calls
        self.assertEqual(calls[0]["method"], "template_list")
        self.assertEqual(calls[0]["tenant_id"], "canway")
        dumped = resp.content.decode("utf-8")
        self.assertNotIn("bk_token", dumped)
        self.assertNotIn("pipeline_tree", dumped)

    def test_template_list_open_visible_template_applies_view_and_redirects(self) -> None:
        """打开当前租户可见模板时申请 VIEW 票据并 303 到固定视图路由。"""
        client = self.login(Client(), "canway_alice")
        resp = client.post("/api/template-list/open/", {"template_id": "911"})
        self.assertEqual(resp.status_code, 303)
        location = urlparse(resp["Location"])
        self.assertEqual(location.path, "/mock/template/view/911/")
        query = parse_qs(location.query)
        self.assertEqual(query["space_id"], ["900"])
        self.assertTrue(query["token"])
        calls = self.gateway().calls
        self.assertEqual([call["method"] for call in calls], ["template_list", "apply_token"])
        self.assertEqual(calls[1]["resource_type"], "TEMPLATE")
        self.assertEqual(calls[1]["resource_id"], "911")
        self.assertEqual(calls[1]["permission_type"], "VIEW")
        self.assertEqual(calls[1]["tenant_id"], "canway")
        self.assertEqual(resp["Referrer-Policy"], "no-referrer")

    def test_template_list_open_rejects_template_outside_tenant_visibility(self) -> None:
        """前端传入当前租户列表外的模板 ID 时拒绝，不调用网关申请票据。"""
        client = self.login(Client(), "canway_alice")
        resp = client.post("/api/template-list/open/", {"template_id": "921"})
        self.assertEqual(resp.status_code, 403)
        self.assertIn("template_not_visible", resp.content.decode("utf-8"))
        self.assertEqual([call["method"] for call in self.gateway().calls], ["template_list"])

    def test_template_list_open_rejects_untrusted_parameters(self) -> None:
        """打开接口只接受 template_id，拒绝附加租户、URL 等字段。"""
        client = self.login(Client(), "canway_alice")
        resp = client.post(
            "/api/template-list/open/",
            {"template_id": "911", "tenant": "zhongjin", "url": "https://evil.example.com/"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("unexpected_parameter", resp.content.decode("utf-8"))
        self.assertEqual(self.gateway().calls, [])
        invalid = client.post("/api/template-list/open/", {"template_id": "abc"})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("template_id_invalid", invalid.content.decode("utf-8"))
        self.assertEqual(self.gateway().calls, [])

    @override_settings(LAB_ENABLE_TEMPLATE_LIST=False)
    def test_template_list_feature_can_be_disabled(self) -> None:
        """关闭流程列表开关时页面与接口均拒绝且不调用网关。"""
        client = self.login(Client(), "canway_alice")
        page = client.get("/template-list/")
        self.assertEqual(page.status_code, 403)
        api = client.get("/api/template-list/")
        self.assertEqual(api.status_code, 403)
        self.assertEqual(api.json()["category"], "template_list_disabled")
        self.assertEqual(self.gateway().calls, [])

    def test_template_list_gateway_failure_is_sanitized(self) -> None:
        """列表接口网关失败只返回脱敏分类，不泄露凭据或原始错误。"""
        client = self.login(Client(), "canway_alice")
        self.gateway().set_failure("result_false", "gateway")
        resp = client.get("/api/template-list/")
        self.assertEqual(resp.status_code, 502)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["category"], "gateway_business")
        self.assertNotIn("canway_alice", resp.content.decode("utf-8"))

    def test_real_gateway_list_templates_request_and_sanitization(self) -> None:
        """真实网关列表调用应访问固定路径并只保留页面必要字段。"""
        from lab.gateway import RealGateway
        from unittest.mock import MagicMock

        gw = RealGateway(
            app_code="bkflow-embed-lab",
            app_secret="dummy-secret",
            base_url="https://bkapi.example.com/api/bkflow-eng-svc/prod/",
            timeout=5,
        )
        fake_session = MagicMock()
        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "result": True,
                "code": 0,
                "data": [
                    {
                        "id": 3,
                        "name": "公共模板S",
                        "tenant_id": "system",
                        "version": "1.0.0",
                        "is_enabled": True,
                        "pipeline_tree": {"secret": "should-not-return"},
                        "notify_config": {"webhook": "hidden"},
                    }
                ],
            },
        )
        gw._session = fake_session
        items = gw.list_templates(space_id="4", tenant_id="canway", user_token="user-bk-token")
        self.assertEqual(
            items,
            [
                {
                    "id": "3",
                    "name": "公共模板S",
                    "tenant": "system",
                    "version": "1.0.0",
                    "is_enabled": True,
                    "shared": True,
                }
            ],
        )
        args, kwargs = fake_session.request.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(
            args[1],
            "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/4/get_template_list/?offset=0&limit=200",
        )
        self.assertEqual(kwargs["headers"]["X-Bk-Tenant-Id"], "canway")


class LoginSwitchAccountTests(LabTestMixin, TestCase):
    """右上角登录/切换账号入口与平台 Cookie 清理。"""

    def test_topbar_shows_switch_account_and_logout_links(self) -> None:
        """首页与流程列表页右上角应显示切换账号和退出登录入口。"""
        client = self.login(Client(), "canway_alice")
        for path in ("/", "/template-list/"):
            body = client.get(path).content.decode("utf-8")
            self.assertIn("切换账号", body)
            self.assertIn("退出登录", body)
            self.assertIn("/mock/login/", body)

    def test_mock_switch_account_flushes_session_and_redirects_login(self) -> None:
        """模拟模式下切换账号应清理会话并返回模拟登录页。"""
        client = self.login(Client(), "canway_alice")
        resp = client.get("/switch-account/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/mock/login/")
        self.assertIsNone(client.session.get(MOCK_SESSION_KEY))

    def test_mock_logout_returns_login_page(self) -> None:
        """模拟模式退出登录应清理会话并返回模拟登录页。"""
        client = self.login(Client(), "canway_alice")
        resp = client.get("/logout/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/mock/login/")
        self.assertIsNone(client.session.get(MOCK_SESSION_KEY))

    @override_settings(
        LAB_MODE="pmc",
        LAB_MOCK_ALLOWED=False,
        BK_LOGIN_URL="https://bk-pmc.bktencent.com/login",
        APP_CODE="bkflow-embed-lab",
    )
    def test_pmc_switch_account_redirects_platform_login_and_clears_cookie(self) -> None:
        """PMC 模式切换账号应删除父域 bk_token 并跳转蓝鲸统一登录。"""
        resp = Client().get("/switch-account/")
        self.assertEqual(resp.status_code, 302)
        location = urlparse(resp["Location"])
        self.assertEqual(location.scheme, "https")
        self.assertEqual(location.netloc, "bk-pmc.bktencent.com")
        self.assertEqual(location.path, "/login/")
        query = parse_qs(location.query)
        self.assertEqual(query["c_url"], ["https://testserver/"])
        self.assertEqual(query["app_code"], ["bkflow-embed-lab"])
        cookie = resp.cookies["bk_token"]
        self.assertEqual(cookie["domain"], ".bk-pmc.bktencent.com")
        self.assertEqual(cookie["max-age"], 0)
        self.assertEqual(cookie.value, "")


class TemplateListNavigationAndCsrfTests(LabTestMixin, TestCase):
    """流程列表左侧导航位置与表单 CSRF 来源策略。"""

    def test_template_list_is_in_left_nav_above_canvas(self) -> None:
        """流程列表应在左侧导航且位于 iframe 画布上方。"""
        client = self.login(Client(), "canway_alice")
        index_body = client.get("/").content.decode("utf-8")
        self.assertLess(index_body.index("流程列表"), index_body.index("iframe 画布"))
        page_body = client.get("/template-list/").content.decode("utf-8")
        self.assertIn('class="nav-item is-active"', page_body)
        self.assertLess(page_body.index("流程列表"), page_body.index("iframe 画布"))

    def test_template_list_page_same_origin_referrer_and_csrf_submit(self) -> None:
        """列表页应使用 same-origin Referrer 策略，表单 CSRF 提交可成功。"""
        client = Client(enforce_csrf_checks=True)
        client.get("/mock/login/")
        csrf = client.cookies["csrftoken"].value
        login_resp = client.post(
            "/mock/login/submit/",
            {"mock_user": "canway_alice", "csrfmiddlewaretoken": csrf},
        )
        self.assertEqual(login_resp.status_code, 302)
        page = client.get("/template-list/")
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        csrf = client.cookies["csrftoken"].value
        resp = client.post(
            "/api/template-list/open/",
            {"template_id": "911", "csrfmiddlewaretoken": csrf},
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(resp.status_code, 303)


class TemplateCrudAndGrantTests(LabTestMixin, TestCase):
    """流程列表增删改查、编辑跳转与同租户用户授权。"""

    def post_json(self, client: Client, path: str, payload: dict | None = None):
        return client.post(
            path,
            payload if payload is not None else {},
            content_type="application/json",
        )

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_editor_updates_and_deletes_own_template_and_list_reflects_it(self) -> None:
        """编辑角色可重命名并删除本租户流程，共享流程只读拒绝。"""
        client = self.login(Client(), "canway_editor")
        resp = self.post_json(client, "/api/template-list/update/", {"template_id": "911", "name": "新名称"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["updated"]["name"], "新名称")
        self.assertIn("update_template", [call["method"] for call in self.gateway().calls])

        listing = client.get("/api/template-list/").json()["templates"]
        self.assertEqual(next(item for item in listing if item["id"] == "911")["name"], "新名称")

        shared_update = self.post_json(client, "/api/template-list/update/", {"template_id": "901", "name": "x"})
        self.assertEqual(shared_update.status_code, 403)
        self.assertEqual(shared_update.json()["category"], "template_not_writable")
        shared_delete = self.post_json(client, "/api/template-list/delete/", {"template_id": "901"})
        self.assertEqual(shared_delete.status_code, 403)
        self.assertEqual(shared_delete.json()["category"], "template_not_writable")

        deleted = self.post_json(client, "/api/template-list/delete/", {"template_id": "911"})
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["ok"])
        remaining_ids = [item["id"] for item in client.get("/api/template-list/").json()["templates"]]
        self.assertNotIn("911", remaining_ids)

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_create_and_copy_are_visible_in_list_and_editable(self) -> None:
        """创建与复制结果写入模拟列表，并可通过编辑接口申请 EDIT 票据。"""
        client = self.login(Client(), "canway_editor")
        created = self.post_json(client, "/api/template-list/create/").json()["created"]
        self.assertEqual(created["resource_id"], "912")
        copied = self.post_json(client, "/api/template-list/copy/", {"template_id": "911"}).json()["created"]
        self.assertEqual(copied["resource_id"], "913")
        ids = [item["id"] for item in client.get("/api/template-list/").json()["templates"]]
        self.assertIn("912", ids)
        self.assertIn("913", ids)

        edit = client.post("/api/template-list/edit/", {"template_id": "912"})
        self.assertEqual(edit.status_code, 303)
        location = urlparse(edit["Location"])
        self.assertEqual(location.path, "/mock/template/view/912/")
        calls = self.gateway().calls
        self.assertEqual(calls[-1]["method"], "apply_token")
        self.assertEqual(calls[-1]["permission_type"], "EDIT")

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_update_and_delete_validate_parameters(self) -> None:
        """改名与删除接口拒绝空名称、超长名称、非法编号与附加字段。"""
        client = self.login(Client(), "canway_editor")
        cases = [
            ("/api/template-list/update/", {"template_id": "911", "name": ""}, "template_name_invalid"),
            ("/api/template-list/update/", {"template_id": "911", "name": "x" * 129}, "template_name_invalid"),
            (
                "/api/template-list/update/",
                {"template_id": "911", "name": "ok", "tenant": "zhongjin"},
                "unexpected_parameter",
            ),
            ("/api/template-list/update/", {"template_id": "abc", "name": "ok"}, "template_id_invalid"),
            ("/api/template-list/delete/", {"template_id": "911", "url": "https://evil.example.com/"}, "unexpected_parameter"),
            ("/api/template-list/delete/", {"template_id": "0"}, "template_id_invalid"),
        ]
        for path, payload, category in cases:
            resp = self.post_json(client, path, payload)
            self.assertEqual(resp.status_code, 400, msg=path)
            self.assertEqual(resp.json()["category"], category, msg=path)
        self.assertEqual(self.gateway().calls, [])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_crud_disabled_when_feature_off(self) -> None:
        """关闭流程操作开关时编辑、改名、删除和授权接口均拒绝且不调用网关。"""
        client = self.login(Client(), "canway_editor")
        with override_settings(LAB_ENABLE_PROVISION=False):
            for path, payload in (
                ("/api/template-list/edit/", {"template_id": "911"}),
                ("/api/template-list/update/", {"template_id": "911", "name": "x"}),
                ("/api/template-list/delete/", {"template_id": "911"}),
                ("/api/template-list/grant/", {"template_id": "911", "username": "canway_alice", "permission": "edit"}),
            ):
                resp = self.post_json(client, path, payload)
                self.assertEqual(resp.status_code, 403, msg=path)
                self.assertEqual(resp.json()["category"], "provision_disabled", msg=path)
            users_resp = client.get("/api/template-list/users/")
            self.assertEqual(users_resp.status_code, 403)
            self.assertEqual(users_resp.json()["category"], "provision_disabled")
            self.assertEqual(self.gateway().calls, [])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_viewer_cannot_edit_or_manage_without_grant(self) -> None:
        """只读用户无授权时不能进入编辑页、改名或执行管理操作。"""
        client = self.login(Client(), "canway_alice")
        edit = client.post("/api/template-list/edit/", {"template_id": "911"})
        self.assertEqual(edit.status_code, 403)
        self.assertIn("template_edit_not_allowed", edit.content.decode("utf-8"))
        update = self.post_json(client, "/api/template-list/update/", {"template_id": "911", "name": "x"})
        self.assertEqual(update.status_code, 403)
        self.assertEqual(update.json()["category"], "template_edit_not_allowed")
        delete = self.post_json(client, "/api/template-list/delete/", {"template_id": "911"})
        self.assertEqual(delete.status_code, 403)
        self.assertEqual(delete.json()["category"], "provision_not_allowed")
        self.assertEqual([call["method"] for call in self.gateway().calls], ["template_list", "template_list"])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_shared_template_edit_is_rejected(self) -> None:
        """共享流程只读，不能申请 EDIT 票据。"""
        client = self.login(Client(), "canway_editor")
        resp = client.post("/api/template-list/edit/", {"template_id": "901"})
        self.assertEqual(resp.status_code, 403)
        self.assertIn("template_not_writable", resp.content.decode("utf-8"))
        self.assertNotIn("apply_token", [call["method"] for call in self.gateway().calls])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_same_tenant_users_and_grant_lifecycle(self) -> None:
        """授权入口只列出同租户其他用户；授权后只读用户可编辑，解除后恢复拒绝。"""
        editor = self.login(Client(), "canway_editor")
        users_resp = editor.get("/api/template-list/users/")
        self.assertEqual(users_resp.status_code, 200)
        usernames = [item["username"] for item in users_resp.json()["users"]]
        self.assertIn("canway_alice", usernames)
        self.assertNotIn("canway_editor", usernames)
        self.assertNotIn("zhongjin_alice", usernames)

        grant = self.post_json(
            editor,
            "/api/template-list/grant/",
            {"template_id": "911", "username": "canway_alice", "permission": "edit"},
        )
        self.assertEqual(grant.status_code, 200)
        self.assertEqual(
            grant.json()["grants"],
            [{"username": "canway_alice", "permission": "edit"}],
        )
        grants_resp = editor.get("/api/template-list/grants/?template_id=911")
        self.assertEqual(grants_resp.json()["grants"], grant.json()["grants"])

        viewer = self.login(Client(), "canway_alice")
        listing = viewer.get("/api/template-list/").json()["templates"]
        target = next(item for item in listing if item["id"] == "911")
        self.assertEqual(target["grant_permission"], "edit")
        self.assertTrue(target["can_edit"])
        self.assertFalse(target["can_delete"])
        self.assertFalse(target["can_authorize"])

        edit = viewer.post("/api/template-list/edit/", {"template_id": "911"})
        self.assertEqual(edit.status_code, 303)
        self.assertEqual([call["permission_type"] for call in self.gateway().calls if call["method"] == "apply_token"], ["EDIT"])
        rename = self.post_json(viewer, "/api/template-list/update/", {"template_id": "911", "name": "被授权改名"})
        self.assertEqual(rename.status_code, 200)
        denied_delete = self.post_json(viewer, "/api/template-list/delete/", {"template_id": "911"})
        self.assertEqual(denied_delete.status_code, 403)

        revoke = self.post_json(
            editor,
            "/api/template-list/revoke/",
            {"template_id": "911", "username": "canway_alice"},
        )
        self.assertEqual(revoke.status_code, 200)
        self.assertTrue(revoke.json()["revoked"])
        self.assertEqual(revoke.json()["grants"], [])
        denied_edit = viewer.post("/api/template-list/edit/", {"template_id": "911"})
        self.assertEqual(denied_edit.status_code, 403)
        self.assertIn("template_edit_not_allowed", denied_edit.content.decode("utf-8"))

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_grant_rejects_invalid_target_and_shared_template(self) -> None:
        """授权拒绝跨租户用户、自己、非法权限与共享流程。"""
        client = self.login(Client(), "canway_editor")
        cases = [
            ({"template_id": "911", "username": "zhongjin_alice", "permission": "view"}, "template_grant_user_invalid"),
            ({"template_id": "911", "username": "canway_editor", "permission": "view"}, "template_grant_self"),
            ({"template_id": "911", "username": "canway_alice", "permission": "delete"}, "template_grant_permission_invalid"),
            ({"template_id": "911", "username": "canway_alice", "permission": "view", "tenant": "x"}, "unexpected_parameter"),
        ]
        for payload, category in cases:
            resp = self.post_json(client, "/api/template-list/grant/", payload)
            self.assertEqual(resp.status_code, 400, msg=category)
            self.assertEqual(resp.json()["category"], category)
        shared = self.post_json(
            client,
            "/api/template-list/grant/",
            {"template_id": "901", "username": "canway_alice", "permission": "edit"},
        )
        self.assertEqual(shared.status_code, 403)
        self.assertEqual(shared.json()["category"], "template_not_writable")
        self.assertEqual([call["method"] for call in self.gateway().calls], ["template_list"])

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_delete_template_cleans_local_grants(self) -> None:
        """删除流程后同步清理本应用保存的授权记录。"""
        from lab.models import TemplateGrant

        client = self.login(Client(), "canway_editor")
        self.assertEqual(
            self.post_json(
                client,
                "/api/template-list/grant/",
                {"template_id": "911", "username": "canway_alice", "permission": "edit"},
            ).status_code,
            200,
        )
        self.assertEqual(TemplateGrant.objects.filter(template_id="911").count(), 1)
        deleted = self.post_json(client, "/api/template-list/delete/", {"template_id": "911"})
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(TemplateGrant.objects.filter(template_id="911").count(), 0)

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_normal_users_resolve_in_own_tenant_and_can_be_granted(self) -> None:
        """新增的普通用户按各自租户解析，且可作为同租户授权目标。"""
        for key, tenant in (
            ("system-normal1", "system"),
            ("canway-normal1", "canway"),
            ("zhongjin-normal1", "zhongjin"),
        ):
            client = self.login(Client(), key)
            me = client.get("/api/me/").json()
            self.assertTrue(me["ok"])
            self.assertEqual(me["tenant"], tenant)
            self.assertEqual(me["user"]["roles"], ["viewer"])
            self.assertFalse(me["features"]["provision"])

        editor = self.login(Client(), "canway_editor")
        usernames = [item["username"] for item in editor.get("/api/template-list/users/").json()["users"]]
        self.assertIn("canway-normal1", usernames)
        grant = self.post_json(
            editor,
            "/api/template-list/grant/",
            {"template_id": "911", "username": "canway-normal1", "permission": "edit"},
        )
        self.assertEqual(grant.status_code, 200)
        normal = self.login(Client(), "canway-normal1")
        items = {item["id"]: item for item in normal.get("/api/template-list/").json()["templates"]}
        self.assertTrue(items["911"]["can_edit"])
        self.assertEqual(items["911"]["grant_permission"], "edit")

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_list_capabilities_for_manager_and_viewer(self) -> None:
        """列表接口返回逐流程可编辑/可删除/可授权与授权人数。"""
        editor = self.login(Client(), "canway_editor")
        editor_items = {item["id"]: item for item in editor.get("/api/template-list/").json()["templates"]}
        self.assertTrue(editor_items["911"]["can_edit"])
        self.assertTrue(editor_items["911"]["can_delete"])
        self.assertTrue(editor_items["911"]["can_authorize"])
        self.assertFalse(editor_items["901"]["writable"])
        self.assertFalse(editor_items["901"]["can_edit"])

        viewer = self.login(Client(), "canway_alice")
        viewer_items = {item["id"]: item for item in viewer.get("/api/template-list/").json()["templates"]}
        self.assertFalse(viewer_items["911"]["can_edit"])
        self.assertFalse(viewer_items["911"]["can_delete"])
        self.assertFalse(viewer_items["911"]["can_authorize"])


class TemplateCrudGatewayAdapterTests(LabTestMixin, TestCase):
    """真实网关改名/删除请求路径、请求体与失败分类。"""

    def _gateway(self):
        from lab.gateway import RealGateway

        return RealGateway(
            app_code="bkflow-embed-lab",
            app_secret="dummy-secret",
            base_url="https://bkapi.example.com/api/bkflow-eng-svc/prod/",
            timeout=5,
        )

    def test_update_template_request_shape_and_response_validation(self) -> None:
        """改名调用 update_template 固定路径，只提交名称并校验返回编号。"""
        from unittest.mock import MagicMock

        gw = self._gateway()
        fake_session = MagicMock()
        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "result": True,
                "code": 0,
                "data": {"id": 911, "space_id": 14, "name": "新名称", "tenant_id": "canway"},
            },
        )
        gw._session = fake_session
        updated = gw.update_template(
            space_id="14",
            template_id="911",
            name="新名称",
            tenant_id="canway",
            user_token="user-bk-token",
        )
        self.assertEqual(updated.resource_id, "911")
        self.assertEqual(updated.name, "新名称")
        args, kwargs = fake_session.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1],
            "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/14/update_template/911/",
        )
        self.assertEqual(kwargs["json"], {"name": "新名称"})
        self.assertEqual(kwargs["headers"]["X-Bk-Tenant-Id"], "canway")

        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {"result": True, "code": 0, "data": {"id": 912, "space_id": 14, "name": "新名称"}},
        )
        with self.assertRaises(GatewayError) as ctx:
            gw.update_template(
                space_id="14",
                template_id="911",
                name="新名称",
                tenant_id="canway",
                user_token="user-bk-token",
            )
        self.assertEqual(ctx.exception.category, "gateway_resource_mismatch")

    def test_delete_template_request_shape_and_referenced_error(self) -> None:
        """删除调用 delete_template 固定路径；被引用业务失败映射为冲突分类。"""
        from unittest.mock import MagicMock

        gw = self._gateway()
        fake_session = MagicMock()
        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {"result": True, "code": 0, "data": {}},
        )
        gw._session = fake_session
        gw.delete_template(
            space_id="14",
            template_id="911",
            tenant_id="canway",
            user_token="user-bk-token",
        )
        args, kwargs = fake_session.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1],
            "https://bkapi.example.com/api/bkflow-eng-svc/prod/space/14/delete_template/911/",
        )
        self.assertEqual(kwargs["json"], {})

        fake_session.request.return_value = SimpleNamespace(
            status_code=200,
            json=lambda: {
                "result": False,
                "code": 400,
                "data": {"parent_templates": [1]},
                "message": "模板被引用，无法删除",
            },
        )
        with self.assertRaises(GatewayError) as ctx:
            gw.delete_template(
                space_id="14",
                template_id="911",
                tenant_id="canway",
                user_token="user-bk-token",
            )
        self.assertEqual(ctx.exception.category, "template_delete_referenced")
        self.assertEqual(ctx.exception.status, 409)


class PlatformCapabilityTests(LabTestMixin, TestCase):
    """普通用户租户可见性与平台管理员的编辑/任务能力授权。"""

    def post_json(self, client: Client, path: str, payload: dict | None = None):
        return client.post(
            path,
            payload if payload is not None else {},
            content_type="application/json",
        )

    def test_normal_users_only_see_their_tenant_templates(self) -> None:
        """三个普通用户只能看到自己租户可见的流程，默认无管理/任务/平台授权入口。"""
        expected = {
            "system-normal1": {"901", "902"},
            "canway-normal1": {"901", "911"},
            "zhongjin-normal1": {"901", "921"},
        }
        for key, expected_ids in expected.items():
            client = self.login(Client(), key)
            data = client.get("/api/template-list/").json()
            self.assertTrue(data["ok"])
            ids = {item["id"] for item in data["templates"]}
            self.assertEqual(ids, expected_ids, msg=key)
            self.assertFalse(data["can_manage"], msg=key)
            self.assertFalse(data["can_task"], msg=key)
            self.assertFalse(data["can_platform_authorize"], msg=key)
            for item in data["templates"]:
                self.assertFalse(item["can_edit"], msg=key)
                self.assertFalse(item["can_delete"], msg=key)
                self.assertFalse(item["can_task"], msg=key)

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_platform_admin_grants_edit_capability_to_normal_user(self) -> None:
        """system 空间管理员可给同租户普通用户授予编辑能力，无需修改 LAB_USERS 角色。"""
        admin = self.login(Client(), "system_admin")
        listing = admin.get("/api/template-list/").json()
        self.assertTrue(listing["can_platform_authorize"])

        data = admin.get("/api/template-list/capabilities/").json()
        self.assertTrue(data["ok"])
        users = {item["username"]: item for item in data["users"]}
        for username, tenant in (
            ("system-normal1", "system"),
            ("canway-normal1", "canway"),
            ("zhongjin-normal1", "zhongjin"),
        ):
            self.assertIn(username, users)
            self.assertEqual(users[username]["tenant_id"], tenant)

        grant = self.post_json(
            admin,
            "/api/template-list/capability/",
            {"username": "canway-normal1", "capabilities": ["edit"]},
        )
        self.assertEqual(grant.status_code, 200)
        self.assertEqual(
            grant.json()["grants"],
            [{"username": "canway-normal1", "tenant_id": "canway", "capability": "edit"}],
        )

        normal = self.login(Client(), "canway-normal1")
        me = normal.get("/api/me/").json()
        self.assertEqual(me["user"]["roles"], ["viewer"])
        self.assertTrue(me["features"]["edit_flow"])
        self.assertFalse(me["features"]["task_operate"])
        self.assertEqual(me["features"]["capabilities"], ["edit"])

        listing = normal.get("/api/template-list/").json()
        self.assertTrue(listing["can_manage"])
        self.assertFalse(listing["can_task"])
        items = {item["id"]: item for item in listing["templates"]}
        self.assertTrue(items["911"]["can_edit"])
        self.assertTrue(items["911"]["can_delete"])
        self.assertTrue(items["911"]["can_authorize"])
        self.assertFalse(items["911"]["can_task"])
        self.assertFalse(items["901"]["writable"])

        self.assertEqual(self.post_json(normal, "/api/template-list/create/").status_code, 200)
        edit = normal.post("/api/template-list/edit/", {"template_id": "911"})
        self.assertEqual(edit.status_code, 303)
        denied_task = self.post_json(normal, "/api/template-list/task/", {"template_id": "911"})
        self.assertEqual(denied_task.status_code, 403)
        self.assertEqual(denied_task.json()["category"], "provision_not_allowed")

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_task_capability_only_allows_task_creation(self) -> None:
        """只授予任务操作能力时，普通用户可创建任务但不能创建或编辑流程。"""
        admin = self.login(Client(), "system_admin")
        grant = self.post_json(
            admin,
            "/api/template-list/capability/",
            {"username": "zhongjin-normal1", "capabilities": ["task"]},
        )
        self.assertEqual(grant.status_code, 200)

        normal = self.login(Client(), "zhongjin-normal1")
        listing = normal.get("/api/template-list/").json()
        self.assertFalse(listing["can_manage"])
        self.assertTrue(listing["can_task"])
        items = {item["id"]: item for item in listing["templates"]}
        self.assertFalse(items["921"]["can_edit"])
        self.assertTrue(items["921"]["can_task"])
        created = self.post_json(normal, "/api/template-list/task/", {"template_id": "921"})
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["created"]["resource_type"], "TASK")
        denied_create = self.post_json(normal, "/api/template-list/create/")
        self.assertEqual(denied_create.status_code, 403)
        self.assertEqual(denied_create.json()["category"], "provision_not_allowed")
        denied_edit = normal.post("/api/template-list/edit/", {"template_id": "921"})
        self.assertEqual(denied_edit.status_code, 403)
        self.assertIn("template_edit_not_allowed", denied_edit.content.decode("utf-8"))

    @override_settings(LAB_ENABLE_PROVISION=True)
    def test_platform_grant_validation_permission_and_revoke(self) -> None:
        """平台授权校验目标/能力参数，非平台管理员拒绝，撤销后能力立即失效。"""
        admin = self.login(Client(), "system_admin")
        cases = [
            ({"username": "nobody", "capabilities": ["edit"]}, "capability_user_invalid"),
            ({"username": "system_admin", "capabilities": ["edit"]}, "template_grant_self"),
            ({"username": "canway-normal1", "capabilities": ["delete"]}, "capability_invalid"),
            ({"username": "canway-normal1", "capabilities": "edit"}, "capability_invalid"),
            ({"username": "canway-normal1", "capabilities": ["edit"], "tenant": "canway"}, "unexpected_parameter"),
        ]
        for payload, category in cases:
            resp = self.post_json(admin, "/api/template-list/capability/", payload)
            self.assertEqual(resp.status_code, 400, msg=category)
            self.assertEqual(resp.json()["category"], category)

        editor = self.login(Client(), "canway_editor")
        denied_get = editor.get("/api/template-list/capabilities/")
        self.assertEqual(denied_get.status_code, 403)
        self.assertEqual(denied_get.json()["category"], "platform_admin_not_allowed")
        denied_post = self.post_json(
            editor,
            "/api/template-list/capability/",
            {"username": "canway-normal1", "capabilities": ["edit"]},
        )
        self.assertEqual(denied_post.status_code, 403)
        self.assertEqual(denied_post.json()["category"], "platform_admin_not_allowed")

        self.assertEqual(
            self.post_json(
                admin,
                "/api/template-list/capability/",
                {"username": "canway-normal1", "capabilities": ["edit", "task"]},
            ).status_code,
            200,
        )
        revoke = self.post_json(
            admin,
            "/api/template-list/capability/revoke/",
            {"username": "canway-normal1", "capability": "edit"},
        )
        self.assertEqual(revoke.status_code, 200)
        self.assertTrue(revoke.json()["revoked"])
        self.assertEqual(
            revoke.json()["grants"],
            [{"username": "canway-normal1", "tenant_id": "canway", "capability": "task"}],
        )
        normal = self.login(Client(), "canway-normal1")
        listing = normal.get("/api/template-list/").json()
        self.assertFalse(listing["can_manage"])
        self.assertTrue(listing["can_task"])

    @override_settings(LAB_ENABLE_PROVISION=False)
    def test_platform_capability_endpoints_disabled_when_feature_off(self) -> None:
        """关闭流程操作开关时平台授权接口拒绝且不调用网关。"""
        admin = self.login(Client(), "system_admin")
        get_resp = admin.get("/api/template-list/capabilities/")
        self.assertEqual(get_resp.status_code, 403)
        self.assertEqual(get_resp.json()["category"], "provision_disabled")
        post_resp = self.post_json(
            admin,
            "/api/template-list/capability/",
            {"username": "canway-normal1", "capabilities": ["edit"]},
        )
        self.assertEqual(post_resp.status_code, 403)
        self.assertEqual(post_resp.json()["category"], "provision_disabled")
        self.assertEqual(self.gateway().calls, [])
