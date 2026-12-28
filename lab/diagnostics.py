"""错误归类、敏感信息脱敏与验收记录。"""

import re
import uuid
from datetime import datetime, timezone
from typing import Any

from django.conf import settings
from django.http import HttpRequest

REPORT_SESSION_KEY = "lab_report"
HEX_TOKEN_RE = re.compile(r"\b[0-9a-fA-F]{32}\b")
SENSITIVE_PAIR_RE = re.compile(
    r"(?i)(bk_token|bk_app_secret|app_secret|access_token|token|password|secret)"
    r"([\"']?\s*[:=]\s*[\"']?)([^\"'&\s,}]+)"
)
QUERY_TOKEN_RE = re.compile(r"(?i)([?&](?:token|bk_token)=)([^&\s]+)")
MAX_DETAIL_LENGTH = 240

ALLOWED_CONCLUSIONS = frozenset({"pending", "passed", "failed", "blocked", "skipped"})


def new_trace_id() -> str:
    """生成不含用户信息的本地追踪号。"""
    return uuid.uuid4().hex[:16]


def mask_token(value: str) -> str:
    """票据只保留长度信息，不保留任何前缀。"""
    if not value:
        return ""
    return f"***({len(value)})"


def redact_text(value: Any, extra_secrets: tuple[str, ...] = ()) -> str:
    """清除文本中的票据、凭据键值和 URL 参数，限制长度。"""
    text = str(value or "")
    for secret in extra_secrets:
        if secret:
            text = text.replace(secret, "***")
    text = QUERY_TOKEN_RE.sub(r"\1***", text)
    text = SENSITIVE_PAIR_RE.sub(r"\1\2***", text)
    text = HEX_TOKEN_RE.sub("***", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_DETAIL_LENGTH]


def safe_code(value: Any) -> Any:
    """仅保留短小的业务码，避免把整段异常文本带入响应。"""
    if isinstance(value, (int, str)) and len(str(value)) <= 16:
        return value
    return None


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get_report_list(request: HttpRequest) -> list[dict]:
    items = request.session.get(REPORT_SESSION_KEY)
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def append_report(
    request: HttpRequest,
    *,
    scenario: str,
    entry: str,
    identity_summary: dict,
    result: str,
    category: str = "",
    http_status: int | None = None,
    version: str = "",
    trace_id: str = "",
    detail: str = "",
) -> dict:
    """追加一条仅含脱敏字段的验收记录到当前会话。"""
    items = _get_report_list(request)
    normalized_entry = entry if entry in ("iframe", "sdk", "token", "provision") else "iframe"
    record = {
        "id": uuid.uuid4().hex[:12],
        "time": now_iso(),
        "scenario": redact_text(scenario, ()) or "unknown",
        "entry": normalized_entry,
        "user": redact_text(identity_summary.get("user", ""), ()),
        "tenant": redact_text(identity_summary.get("tenant", ""), ()),
        "result": result if result in ("ok", "denied", "error") else "error",
        "category": redact_text(category, ()),
        "http_status": http_status,
        "version": redact_text(version, ()),
        "trace_id": redact_text(trace_id, ()),
        "detail": redact_text(detail, ()),
        "conclusion": "pending",
    }
    items.append(record)
    max_items = max(1, int(getattr(settings, "LAB_REPORT_MAX_ITEMS", 100)))
    request.session[REPORT_SESSION_KEY] = items[-max_items:]
    request.session.modified = True
    # Django 对 5xx 响应不会自动保存会话；失败事件必须在返回错误页前显式落盘
    request.session.save()
    return record


def get_report(request: HttpRequest) -> list[dict]:
    """返回当前会话的脱敏记录。"""
    return _get_report_list(request)


def clear_report(request: HttpRequest) -> None:
    request.session[REPORT_SESSION_KEY] = []
    request.session.modified = True


def update_conclusion(request: HttpRequest, record_id: str, conclusion: str) -> bool:
    """更新单条记录的人工确认结论。"""
    if conclusion not in ALLOWED_CONCLUSIONS or not isinstance(record_id, str):
        return False
    items = _get_report_list(request)
    for item in items:
        if item.get("id") == record_id:
            item["conclusion"] = conclusion
            request.session[REPORT_SESSION_KEY] = items
            request.session.modified = True
            return True
    return False
