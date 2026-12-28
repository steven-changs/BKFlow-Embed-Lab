(function () {
  "use strict";

  var root = document.getElementById("lab-app");
  if (!root) {
    return;
  }

  var cfg = {
    mode: root.dataset.mode || "",
    mock: root.dataset.mock === "true",
    meUrl: root.dataset.meUrl,
    scenariosUrl: root.dataset.scenariosUrl,
    tokenApplyUrl: root.dataset.tokenApplyUrl,
    launchUrl: root.dataset.launchUrl,
    embedUrl: root.dataset.embedUrl,
    sdkUrl: root.dataset.sdkUrl,
    provisionCopyUrl: root.dataset.provisionCopyUrl,
    provisionTaskUrl: root.dataset.provisionTaskUrl,
    reportUrl: root.dataset.reportUrl,
    logoutUrl: root.dataset.logoutUrl,
  };

  var state = {
    me: null,
    scenarios: [],
    report: [],
    currentScenario: null,
    grant: null,
    canvasLoaded: false,
    canvasLoading: false,
    iframeSeq: 0,
    uiSeq: 0,
    activeView: "overview",
  };

  var embedForm = document.getElementById("embed-form");
  var embedScenarioInput = document.getElementById("embed-scenario");
  var csrfInput = embedForm ? embedForm.querySelector('input[name="csrfmiddlewaretoken"]') : null;
  var csrfToken = csrfInput ? csrfInput.value : "";

  var CONCLUSION_LABELS = {
    pending: "待确认",
    passed: "通过",
    failed: "未通过",
    blocked: "阻塞",
    skipped: "未执行",
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function make(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function emptyState(text) {
    return make("div", "empty-state", text);
  }

  function setText(id, text) {
    var node = byId(id);
    if (node) {
      node.textContent = text;
    }
  }

  async function apiJson(url, options) {
    var opts = options || {};
    var response;
    try {
      response = await fetch(url, {
        method: opts.method || "GET",
        headers: opts.headers || {},
        body: opts.body,
        credentials: "same-origin",
        cache: "no-store",
      });
    } catch (err) {
      return { status: 0, data: { ok: false, category: "network_error", message: "网络请求失败" } };
    }
    var data = null;
    try {
      data = await response.json();
    } catch (err) {
      data = { ok: false, category: "response_invalid", message: "响应格式异常" };
    }
    return { status: response.status, data: data || {} };
  }

  /* ---------- 视图切换 ---------- */
  function switchView(view) {
    state.activeView = view;
    var navItems = document.querySelectorAll(".nav-item");
    navItems.forEach(function (item) {
      item.classList.toggle("is-active", item.dataset.view === view);
    });
    var panels = document.querySelectorAll(".panel");
    panels.forEach(function (panel) {
      panel.classList.toggle("is-active", panel.dataset.panel === view);
    });
    if (view === "report") {
      loadReport();
    }
  }

  /* ---------- 身份与概览 ---------- */
  function renderMe(me) {
    state.me = me;
    setText("env-chip", "环境：" + (me.mock ? "本地模拟" : "PMC 实测"));
    setText("tenant-chip", "租户：" + me.tenant);
    setText("user-chip", "用户：" + me.user.display + "（" + me.user.roles.join("/") + "）");
    var mockChip = byId("mock-chip");
    if (mockChip) {
      mockChip.hidden = !me.mock;
    }
    var canProvision = !!(me.features && me.features.provision);
    var provisionNav = byId("nav-provision");
    var provisionPanel = byId("view-provision");
    if (provisionNav) {
      provisionNav.hidden = !canProvision;
    }
    if (provisionPanel) {
      provisionPanel.hidden = !canProvision;
      if (!canProvision && provisionPanel.classList.contains("is-active")) {
        switchView("overview");
      }
    }
    renderOverview();
    renderPolicy();
  }

  function renderOverview() {
    var host = byId("overview-cards");
    if (!host) {
      return;
    }
    host.replaceChildren();
    var me = state.me;
    if (!me) {
      host.appendChild(emptyState("身份加载中"));
      return;
    }
    var cards = [
      {
        label: "当前租户（可信登录态）",
        value: me.tenant,
        sub: "不可由前端选择或伪造",
      },
      {
        label: "当前用户（脱敏）",
        value: me.user.display,
        sub: "稳定标识 " + me.user.id + " · 角色 " + me.user.roles.join("、"),
      },
      {
        label: "运行环境",
        value: me.mock ? "本地模拟（mock）" : "PMC 实测（pmc）",
        sub: me.environment.ready ? "配置就绪" : "配置未就绪，请检查 readyz",
      },
      {
        label: "功能开关",
        value: "编辑：" + (me.features.edit ? "开" : "关"),
        sub: "任务：" + (me.features.task ? "开" : "关") + " · 操作：" + (me.features.operate ? "开" : "关") +
          " · 资源准备：" + (me.features.provision ? "开" : "关"),
      },
      {
        label: "已授权场景",
        value: String(state.scenarios.length) + " 个",
        sub: "未授权入口由后端独立拒绝",
      },
    ];
    cards.forEach(function (item) {
      var card = make("div", "info-card");
      card.appendChild(make("div", "label", item.label));
      card.appendChild(make("div", "value", item.value));
      card.appendChild(make("div", "sub", item.sub));
      host.appendChild(card);
    });
  }

  function renderPolicy() {
    var identityHost = byId("policy-identity");
    var scenarioHost = byId("policy-scenarios");
    if (!identityHost || !scenarioHost) {
      return;
    }
    identityHost.replaceChildren();
    scenarioHost.replaceChildren();
    if (state.me) {
      var dl = make("dl", "kv");
      var rows = [
        ["租户", state.me.tenant],
        ["脱敏用户", state.me.user.display],
        ["稳定标识（脱敏）", state.me.user.id],
        ["业务角色", state.me.user.roles.join("、")],
        ["运行模式", state.me.mock ? "本地模拟" : "PMC 实测"],
      ];
      rows.forEach(function (row) {
        dl.appendChild(make("dt", "", row[0]));
        dl.appendChild(make("dd", "", row[1]));
      });
      identityHost.appendChild(dl);
    }
    if (!state.scenarios.length) {
      scenarioHost.appendChild(emptyState("当前身份暂无已授权场景"));
      return;
    }
    var table = make("table", "data-table");
    var thead = make("thead");
    var headRow = make("tr");
    ["场景", "说明", "资源类型", "资源编号", "权限", "iframe", "SDK 对照"].forEach(function (title) {
      headRow.appendChild(make("th", "", title));
    });
    thead.appendChild(headRow);
    table.appendChild(thead);
    var tbody = make("tbody");
    state.scenarios.forEach(function (item) {
      var row = make("tr");
      [item.scenario, item.label, item.resource_type, item.resource_id, item.permission_type,
        item.embed ? "允许" : "禁止", item.sdk ? "允许" : "未开放"].forEach(function (value) {
        row.appendChild(make("td", "", value));
      });
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    scenarioHost.appendChild(table);
  }

  /* ---------- iframe 画布 ---------- */
  function setCanvasStatus(text) {
    setText("canvas-status", text);
  }

  function setActiveScenarioButton(key) {
    var select = byId("canvas-select");
    if (select) {
      select.value = key || "";
    }
  }

  function teardownCanvas() {
    var host = byId("canvas-host");
    if (!host) {
      return Promise.resolve();
    }
    var frames = Array.prototype.slice.call(host.querySelectorAll("iframe"));
    if (!frames.length) {
      host.replaceChildren();
      return Promise.resolve();
    }
    return new Promise(function (resolve) {
      var settled = false;
      var left = frames.length;
      var timer = null;
      var finish = function () {
        if (settled) {
          return;
        }
        settled = true;
        if (timer) {
          window.clearTimeout(timer);
        }
        host.replaceChildren();
        resolve();
      };
      timer = window.setTimeout(finish, 400);
      frames.forEach(function (frame) {
        frame.addEventListener(
          "load",
          function () {
            left -= 1;
            if (left <= 0) {
              finish();
            }
          },
          { once: true }
        );
        try {
          // 先导航到 about:blank 触发 BKFlow 页面的 unload 清理多标签页计数，再移除 iframe
          frame.src = "about:blank";
        } catch (err) {
          left -= 1;
          if (left <= 0) {
            finish();
          }
        }
      });
    });
  }

  function syncCanvasButtons() {
    var tokenApply = byId("token-apply");
    var canvasLoad = byId("canvas-load");
    var canvasClose = byId("canvas-close");
    if (tokenApply) {
      tokenApply.disabled = !state.currentScenario || state.canvasLoading;
    }
    if (canvasLoad) {
      canvasLoad.disabled = !(state.currentScenario && state.grant) || state.canvasLoading;
    }
    if (canvasClose) {
      canvasClose.disabled = !state.canvasLoaded || state.canvasLoading;
    }
  }

  function setTokenState(text, kind) {
    var node = byId("token-state");
    if (!node) {
      return;
    }
    node.textContent = text;
    node.classList.toggle("is-ok", kind === "ok");
    node.classList.toggle("is-error", kind === "error");
  }

  function renderGrantState() {
    var grant = state.grant;
    if (!grant) {
      setTokenState(
        state.currentScenario ? "尚未申请 Token，请点击“申请 Token”。" : "请选择流程后点击“申请 Token”。",
        ""
      );
      return;
    }
    setTokenState(
      "Token 已签发：" + grant.label + "（资源 " + grant.resource_id + " · " + grant.permission_type + "），" +
        "有效期至 " + grant.expires_at + "（UTC），" + grant.token_hint + "（" + grant.token_length + " 位），追踪号 " +
        (grant.trace_id || "-"),
      "ok"
    );
  }

  async function resetFlowSelection(message) {
    var seq = ++state.uiSeq;
    state.iframeSeq += 1;
    state.currentScenario = null;
    state.grant = null;
    state.canvasLoaded = false;
    state.canvasLoading = false;
    setActiveScenarioButton(null);
    syncCanvasButtons();
    await teardownCanvas();
    if (seq !== state.uiSeq) {
      return;
    }
    var host = byId("canvas-host");
    if (host) {
      host.appendChild(emptyState(message || "尚未选择流程"));
    }
    setCanvasStatus("请先选择流程并申请 Token，再加载画布。");
    setTokenState("请选择流程后点击“申请 Token”。", "");
    syncCanvasButtons();
  }

  async function selectFlow(scenario) {
    var seq = ++state.uiSeq;
    state.iframeSeq += 1;
    state.currentScenario = scenario;
    state.grant = null;
    state.canvasLoaded = false;
    state.canvasLoading = false;
    setActiveScenarioButton(scenario.scenario);
    syncCanvasButtons();
    await teardownCanvas();
    if (seq !== state.uiSeq || state.currentScenario !== scenario) {
      return;
    }
    var host = byId("canvas-host");
    if (host) {
      host.appendChild(emptyState("已选择流程「" + scenario.label + "」，请点击“申请 Token”"));
    }
    setCanvasStatus("已选择流程「" + scenario.label + "」，请先点击“申请 Token”，再加载画布。");
    renderGrantState();
    syncCanvasButtons();
  }

  async function closeCanvas() {
    var seq = ++state.uiSeq;
    state.iframeSeq += 1;
    state.currentScenario = null;
    state.grant = null;
    state.canvasLoaded = false;
    state.canvasLoading = false;
    setActiveScenarioButton(null);
    syncCanvasButtons();
    await teardownCanvas();
    if (seq !== state.uiSeq) {
      return;
    }
    var host = byId("canvas-host");
    if (host) {
      host.appendChild(emptyState("画布已关闭"));
    }
    setCanvasStatus("画布已关闭，旧 iframe 已销毁；重新加载需重新选择流程并申请 Token。");
    setTokenState("画布已关闭，请选择流程后重新申请 Token。", "");
    syncCanvasButtons();
  }

  async function applyToken() {
    var scenario = state.currentScenario;
    if (!scenario) {
      return;
    }
    var tokenApply = byId("token-apply");
    if (tokenApply) {
      tokenApply.disabled = true;
    }
    setTokenState("正在申请 Token…", "");
    var result = await apiJson(cfg.tokenApplyUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ scenario: scenario.scenario }),
    });
    if (state.currentScenario !== scenario) {
      return;
    }
    if (result.status === 200 && result.data && result.data.ok === true) {
      state.grant = result.data.grant;
      renderGrantState();
      setCanvasStatus("Token 已申请，请点击“加载画布”。");
    } else {
      state.grant = null;
      setTokenState(
        "Token 申请失败：" + ((result.data && result.data.category) || result.status) + " · 追踪号 " +
          ((result.data && result.data.trace_id) || "-"),
        "error"
      );
      setCanvasStatus("Token 申请未完成，请查看脱敏诊断记录。");
    }
    syncCanvasButtons();
    loadReport();
  }

  async function loadCanvas() {
    var scenario = state.currentScenario;
    var host = byId("canvas-host");
    if (!host || !embedForm || !scenario) {
      return;
    }
    if (!state.grant) {
      setCanvasStatus("请先点击“申请 Token”。");
      return;
    }
    if (state.canvasLoading) {
      return;
    }
    var uiSeq = ++state.uiSeq;
    var iframeSeq = ++state.iframeSeq;
    state.canvasLoading = true;
    state.canvasLoaded = false;
    syncCanvasButtons();
    setCanvasStatus("正在关闭旧画布并准备新画布…");
    await teardownCanvas();
    if (state.uiSeq !== uiSeq || state.currentScenario !== scenario || !state.grant) {
      state.canvasLoading = false;
      syncCanvasButtons();
      return;
    }
    var frameName = "canvas-frame-" + iframeSeq;
    var iframe = document.createElement("iframe");
    iframe.className = "canvas-frame";
    iframe.name = frameName;
    iframe.title = "BKFlow 画布 - " + scenario.label;
    iframe.setAttribute("referrerpolicy", "no-referrer");
    iframe.dataset.seq = String(iframeSeq);
    iframe.addEventListener("load", function () {
      if (state.iframeSeq !== iframeSeq) {
        return;
      }
      state.canvasLoading = false;
      state.canvasLoaded = true;
      syncCanvasButtons();
      setCanvasStatus("已导航：load 事件仅表示导航完成，请人工核对画布版本与节点。");
      loadReport();
    });
    host.appendChild(iframe);
    state.canvasLoaded = true;
    syncCanvasButtons();

    embedForm.action = cfg.launchUrl;
    embedForm.target = frameName;
    embedScenarioInput.value = scenario.scenario;
    setCanvasStatus("正在使用已申请 Token 加载画布（不会重新申请）…");
    embedForm.submit();
    window.setTimeout(loadReport, 900);
    window.setTimeout(function () {
      if (state.iframeSeq !== iframeSeq) {
        return;
      }
      if (state.canvasLoading) {
        state.canvasLoading = false;
        state.canvasLoaded = true;
        syncCanvasButtons();
      }
    }, 5000);
  }

  function renderCanvasScenarios() {
    var select = byId("canvas-select");
    if (!select) {
      return;
    }
    select.replaceChildren();
    if (!state.scenarios.length) {
      var emptyOption = make("option", "", "当前身份暂无已授权流程");
      emptyOption.value = "";
      select.appendChild(emptyOption);
      select.disabled = true;
      syncCanvasButtons();
      return;
    }
    var placeholder = make("option", "", "请选择流程（已授权 " + state.scenarios.length + " 个）");
    placeholder.value = "";
    select.appendChild(placeholder);
    state.scenarios.forEach(function (item) {
      var option = make(
        "option",
        "",
        item.label + "（资源 " + item.resource_id + " · " + item.permission_type + "）"
      );
      option.value = item.scenario;
      select.appendChild(option);
    });
    select.disabled = false;
    select.value = state.currentScenario ? state.currentScenario.scenario : "";
    syncCanvasButtons();
  }

  /* ---------- SDK 对照 ---------- */
  function renderSdkOptions() {
    var select = byId("sdk-scenario");
    if (!select) {
      return;
    }
    select.replaceChildren();
    var sdkScenarios = state.scenarios.filter(function (item) {
      return item.sdk;
    });
    if (!sdkScenarios.length) {
      var option = make("option", "", "当前身份暂无 SDK 可对照场景");
      option.value = "";
      select.appendChild(option);
      byId("sdk-run").disabled = true;
      return;
    }
    sdkScenarios.forEach(function (item) {
      var option = make("option", "", item.label + "（" + item.scenario + "）");
      option.value = item.scenario;
      select.appendChild(option);
    });
    byId("sdk-run").disabled = false;
  }

  function renderSdkResult(status, data) {
    var host = byId("sdk-result");
    if (!host) {
      return;
    }
    host.replaceChildren();
    if (!data || data.ok !== true) {
      var title = make("h2", "", "SDK 对照未完成");
      host.appendChild(title);
      var dl = make("dl", "kv");
      var rows = [
        ["HTTP 状态", String(status)],
        ["错误分类", (data && data.category) || "unknown"],
        ["追踪号", (data && data.trace_id) || "-"],
        ["说明", (data && data.message) || "请查看脱敏诊断记录"],
      ];
      rows.forEach(function (row) {
        dl.appendChild(make("dt", "", row[0]));
        dl.appendChild(make("dd", "", row[1]));
      });
      host.appendChild(dl);
      return;
    }
    var fields = data.fields || {};
    host.appendChild(make("h2", "", "SDK 只读核对结果"));
    var resultDl = make("dl", "kv");
    var resultRows = [
      ["调用结果", "成功"],
      ["场景", data.scenario],
      ["资源类型", fields.resource_type],
      ["资源 ID", fields.resource_id + (fields.resource_id_matched ? "（匹配）" : "（不匹配）")],
      ["返回空间匹配", fields.space_matched === null ? "响应未返回" : (fields.space_matched ? "匹配" : "不匹配")],
      ["版本", fields.version || "（空，可能为草稿）"],
      ["正式版本标记", fields.published_marker ? "存在" : "不存在"],
      ["草稿标记", fields.draft_marker ? "是" : "否"],
      ["当前授权范围", fields.scope + (fields.auth && fields.auth.length ? "（响应 auth: " + fields.auth.join(",") + "）" : "")],
      ["任务状态", fields.task_state || "-"],
      ["所属模板 ID", fields.template_id || "-"],
      ["资源归属租户", fields.belonging_tenant || "响应未返回（请求租户：" + fields.request_tenant + "）"],
      ["请求租户（可信身份）", fields.request_tenant],
      ["追踪号", data.trace_id],
    ];
    resultRows.forEach(function (row) {
      resultDl.appendChild(make("dt", "", row[0]));
      resultDl.appendChild(make("dd", "", row[1]));
    });
    host.appendChild(resultDl);
  }

  async function runSdkCheck() {
    var select = byId("sdk-scenario");
    var scenario = select ? select.value : "";
    if (!scenario) {
      return;
    }
    var host = byId("sdk-result");
    if (host) {
      host.replaceChildren(emptyState("正在执行 SDK 对照…"));
    }
    var result = await apiJson(cfg.sdkUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ scenario: scenario }),
    });
    renderSdkResult(result.status, result.data);
    loadReport();
  }

  /* ---------- 验收记录与诊断 ---------- */
  function resultTag(result) {
    var map = { ok: "tag-ok", denied: "tag-warn", error: "tag-error" };
    return make("span", "tag " + (map[result] || ""), result || "-");
  }

  function renderReport() {
    var body = byId("report-body");
    if (!body) {
      return;
    }
    body.replaceChildren();
    if (!state.report.length) {
      var row = make("tr");
      var cell = make("td", "", "暂无记录");
      cell.colSpan = 11;
      row.appendChild(cell);
      body.appendChild(row);
      return;
    }
    state.report.slice().reverse().forEach(function (item) {
      var tr = make("tr");
      tr.appendChild(make("td", "", item.time));
      tr.appendChild(make("td", "", item.entry));
      tr.appendChild(make("td", "", item.scenario));
      tr.appendChild(make("td", "", item.tenant));
      tr.appendChild(make("td", "", item.user));
      var resultCell = make("td");
      resultCell.appendChild(resultTag(item.result));
      tr.appendChild(resultCell);
      tr.appendChild(make("td", "", item.category || "-"));
      tr.appendChild(make("td", "", item.http_status === null || item.http_status === undefined ? "-" : item.http_status));
      tr.appendChild(make("td", "", item.version || "-"));
      tr.appendChild(make("td", "", item.trace_id || "-"));

      var conclusionCell = make("td");
      var select = document.createElement("select");
      Object.keys(CONCLUSION_LABELS).forEach(function (key) {
        var option = document.createElement("option");
        option.value = key;
        option.textContent = CONCLUSION_LABELS[key];
        option.selected = (item.conclusion || "pending") === key;
        select.appendChild(option);
      });
      select.addEventListener("change", function () {
        updateConclusion(item.id, select.value);
      });
      conclusionCell.appendChild(select);
      tr.appendChild(conclusionCell);
      body.appendChild(tr);
    });
  }

  function renderDrawer() {
    var body = byId("drawer-body");
    if (!body) {
      return;
    }
    body.replaceChildren();
    if (!state.report.length) {
      body.appendChild(emptyState("暂无诊断记录"));
      return;
    }
    state.report.slice(-10).reverse().forEach(function (item) {
      var box = make("div", "diag-item");
      box.appendChild(make("div", "diag-title", item.entry + " · " + item.scenario + " · " + item.result));
      var lines = [
        "租户：" + item.tenant + " · 用户：" + item.user,
        "分类：" + (item.category || "-") + " · HTTP：" + (item.http_status === null || item.http_status === undefined ? "-" : item.http_status),
        "版本：" + (item.version || "-") + " · 追踪：" + (item.trace_id || "-"),
        "时间：" + item.time,
      ];
      if (item.detail) {
        lines.push("说明：" + item.detail);
      }
      lines.forEach(function (line) {
        box.appendChild(make("div", "", line));
      });
      body.appendChild(box);
    });
  }

  async function loadReport() {
    var result = await apiJson(cfg.reportUrl, { headers: { "Accept": "application/json" } });
    if (result.status === 200 && result.data.ok) {
      state.report = result.data.items || [];
      renderReport();
      renderDrawer();
    }
  }

  async function updateConclusion(id, conclusion) {
    var result = await apiJson(cfg.reportUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ id: id, conclusion: conclusion }),
    });
    if (result.status === 200) {
      loadReport();
    }
  }

  function exportReport() {
    var payload = {
      generated_at: new Date().toISOString(),
      mode: cfg.mode,
      note: "仅包含脱敏验收字段，不含票据、凭据、原始响应或完整地址",
      items: state.report,
    };
    var blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = "bkflow-embed-lab-report-" + Date.now() + ".json";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  /* ---------- 初始化 ---------- */
  async function loadIdentityAndScenarios() {
    var meResult = await apiJson(cfg.meUrl, { headers: { "Accept": "application/json" } });
    if (meResult.status === 401 && cfg.mock) {
      window.location.href = "/mock/login/";
      return false;
    }
    if (meResult.status !== 200 || meResult.data.ok !== true) {
      var host = byId("overview-cards");
      if (host) {
        host.replaceChildren(emptyState("身份加载失败：" + (meResult.data.category || meResult.status)));
      }
      return false;
    }
    renderMe(meResult.data);

    var scenarioResult = await apiJson(cfg.scenariosUrl, { headers: { "Accept": "application/json" } });
    if (scenarioResult.status === 200 && scenarioResult.data.ok) {
      state.scenarios = scenarioResult.data.scenarios || [];
    } else {
      state.scenarios = [];
    }
    renderOverview();
    renderPolicy();
    renderCanvasScenarios();
    renderSdkOptions();
    resetFlowSelection("尚未选择流程");
    return true;
  }

  /* ---------- 资源准备 ---------- */
  function setProvisionButtonsDisabled(disabled) {
    ["provision-copy", "provision-task"].forEach(function (id) {
      var button = byId(id);
      if (button) {
        button.disabled = disabled;
      }
    });
  }

  function renderProvisionResult(created, action) {
    var host = byId("provision-result");
    if (!host) {
      return;
    }
    host.replaceChildren();
    if (!created) {
      host.appendChild(emptyState("尚未执行资源准备"));
      return;
    }
    var dl = make("dl", "kv");
    [
      ["资源类型", created.resource_type],
      ["资源编号", created.resource_id],
      ["所属空间", created.space_id],
      ["名称", created.name || "-"],
      ["租户", created.tenant],
    ].forEach(function (row) {
      dl.appendChild(make("dt", "", row[0]));
      dl.appendChild(make("dd", "", row[1]));
    });
    host.appendChild(dl);
    var hint = action === "template_copy"
      ? "请将资源编号填入 LAB_SCENARIOS 的 private_view / private_edit 对应租户 resources 后重启应用。"
      : "请将资源编号填入 LAB_SCENARIOS 的 task_view 对应租户 resources，并确认 LAB_ENABLE_TASK 已开启。";
    host.appendChild(make("p", "notice notice-warn", hint));
  }

  async function runProvision(action) {
    var url = action === "template_copy" ? cfg.provisionCopyUrl : cfg.provisionTaskUrl;
    var host = byId("provision-result");
    if (!url) {
      return;
    }
    setProvisionButtonsDisabled(true);
    if (host) {
      host.replaceChildren(emptyState("正在调用 BKFlow 网关…"));
    }
    var result = await apiJson(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: "{}",
    });
    setProvisionButtonsDisabled(false);
    if (result.status === 200 && result.data && result.data.ok === true) {
      renderProvisionResult(result.data.created, action);
    } else if (host) {
      host.replaceChildren(
        emptyState(
          "资源准备失败：" + ((result.data && result.data.category) || result.status) +
          " · 追踪号 " + ((result.data && result.data.trace_id) || "-")
        )
      );
    }
    loadReport();
  }

  function bindEvents() {
    document.querySelectorAll(".nav-item").forEach(function (item) {
      item.addEventListener("click", function () {
        switchView(item.dataset.view);
      });
    });

    byId("token-apply").addEventListener("click", applyToken);
    byId("canvas-load").addEventListener("click", loadCanvas);
    var canvasSelect = byId("canvas-select");
    if (canvasSelect) {
      canvasSelect.addEventListener("change", function () {
        var key = canvasSelect.value;
        if (!key) {
          resetFlowSelection("尚未选择流程");
          return;
        }
        var scenario = state.scenarios.find(function (item) {
          return item.scenario === key;
        });
        if (scenario) {
          selectFlow(scenario);
        }
      });
    }
    byId("canvas-close").addEventListener("click", closeCanvas);
    byId("sdk-run").addEventListener("click", runSdkCheck);
    byId("report-refresh").addEventListener("click", loadReport);
    byId("report-export").addEventListener("click", exportReport);
    var provisionCopy = byId("provision-copy");
    if (provisionCopy) {
      provisionCopy.addEventListener("click", function () {
        runProvision("template_copy");
      });
    }
    var provisionTask = byId("provision-task");
    if (provisionTask) {
      provisionTask.addEventListener("click", function () {
        runProvision("task");
      });
    }

    var drawer = byId("drawer");
    byId("drawer-toggle").addEventListener("click", function () {
      drawer.classList.toggle("is-collapsed");
    });
    byId("drawer-collapse").addEventListener("click", function () {
      drawer.classList.add("is-collapsed");
    });
  }

  async function init() {
    bindEvents();
    var ok = await loadIdentityAndScenarios();
    if (ok) {
      var params = new URLSearchParams(window.location.search);
      var initialView = params.get("view");
      if (initialView && byId("view-" + initialView)) {
        switchView(initialView);
      }
      await loadReport();
    }
  }

  init();
})();
