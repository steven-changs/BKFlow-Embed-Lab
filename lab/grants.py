"""流程授权的数据访问封装。

授权数据只按空间、租户、流程与用户检索，不跨租户复用。
"""

from collections import defaultdict
from typing import Iterable

from lab.models import TemplateGrant

VALID_PERMISSIONS = (
    TemplateGrant.PERMISSION_VIEW,
    TemplateGrant.PERMISSION_EDIT,
)
_PERMISSION_RANK = {
    TemplateGrant.PERMISSION_VIEW: 1,
    TemplateGrant.PERMISSION_EDIT: 2,
}


def _base_queryset(space_id: str, tenant_id: str):
    return TemplateGrant.objects.filter(space_id=str(space_id), tenant_id=tenant_id)


def list_grants(space_id: str, tenant_id: str, template_id: str) -> list[dict]:
    """返回指定流程的授权列表（按用户名排序）。"""
    rows = _base_queryset(space_id, tenant_id).filter(template_id=str(template_id)).order_by("grantee_username")
    return [{"username": row.grantee_username, "permission": row.permission} for row in rows]


def user_grant_map(space_id: str, tenant_id: str, username: str) -> dict[str, str]:
    """返回某用户在当前租户内各流程的最高授权级别。"""
    grants: dict[str, str] = {}
    rows = _base_queryset(space_id, tenant_id).filter(grantee_username=username)
    for row in rows:
        current = grants.get(row.template_id, "")
        if _PERMISSION_RANK.get(row.permission, 0) > _PERMISSION_RANK.get(current, 0):
            grants[row.template_id] = row.permission
    return grants


def grant_counts(space_id: str, tenant_id: str, template_ids: Iterable[str]) -> dict[str, int]:
    """统计指定流程的授权人数，供管理端展示。"""
    ids = [str(value) for value in template_ids]
    if not ids:
        return {}
    counts: dict[str, int] = defaultdict(int)
    rows = _base_queryset(space_id, tenant_id).filter(template_id__in=ids).values_list("template_id", flat=True)
    for template_id in rows:
        counts[template_id] += 1
    return dict(counts)


def save_grant(
    *,
    space_id: str,
    tenant_id: str,
    template_id: str,
    username: str,
    permission: str,
    granted_by: str,
) -> tuple[TemplateGrant, bool]:
    """新增或更新授权；重复授权时覆盖权限级别。"""
    return TemplateGrant.objects.update_or_create(
        space_id=str(space_id),
        tenant_id=tenant_id,
        template_id=str(template_id),
        grantee_username=username,
        defaults={"permission": permission, "granted_by": granted_by},
    )


def revoke_grant(*, space_id: str, tenant_id: str, template_id: str, username: str) -> int:
    """撤销指定用户对流程的授权，返回删除条数。"""
    deleted, _ = _base_queryset(space_id, tenant_id).filter(
        template_id=str(template_id),
        grantee_username=username,
    ).delete()
    return deleted


def delete_grants_for_template(*, space_id: str, tenant_id: str, template_id: str) -> int:
    """流程删除后清理关联的本地授权记录。"""
    deleted, _ = _base_queryset(space_id, tenant_id).filter(template_id=str(template_id)).delete()
    return deleted
