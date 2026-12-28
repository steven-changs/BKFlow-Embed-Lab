"""平台级用户能力授权的数据访问封装。

授权按空间与用户所属租户隔离，只保存能力标识，不保存票据或用户资料。
"""

from django.db import transaction

from lab.models import UserCapabilityGrant

VALID_CAPABILITIES = (
    UserCapabilityGrant.CAPABILITY_EDIT,
    UserCapabilityGrant.CAPABILITY_TASK,
)


def user_capabilities(space_id: str, tenant_id: str, username: str) -> set[str]:
    """返回某用户在指定空间租户下的能力集合。"""
    rows = UserCapabilityGrant.objects.filter(
        space_id=str(space_id),
        tenant_id=tenant_id,
        username=username,
    ).values_list("capability", flat=True)
    return {cap for cap in rows if cap in VALID_CAPABILITIES}


def list_capabilities(space_id: str) -> list[dict]:
    """返回空间内全部平台能力授权（按租户、用户名排序）。"""
    rows = UserCapabilityGrant.objects.filter(space_id=str(space_id)).order_by(
        "tenant_id",
        "username",
        "capability",
    )
    return [
        {
            "username": row.username,
            "tenant_id": row.tenant_id,
            "capability": row.capability,
        }
        for row in rows
    ]


@transaction.atomic
def set_user_capabilities(
    *,
    space_id: str,
    tenant_id: str,
    username: str,
    capabilities: set[str],
    granted_by: str,
) -> None:
    """用本次提交的能力集合覆盖某用户既有平台授权。"""
    valid = {cap for cap in capabilities if cap in VALID_CAPABILITIES}
    queryset = UserCapabilityGrant.objects.filter(
        space_id=str(space_id),
        tenant_id=tenant_id,
        username=username,
    )
    queryset.delete()
    if valid:
        UserCapabilityGrant.objects.bulk_create(
            [
                UserCapabilityGrant(
                    space_id=str(space_id),
                    tenant_id=tenant_id,
                    username=username,
                    capability=cap,
                    granted_by=granted_by,
                )
                for cap in sorted(valid)
            ]
        )


def revoke_capability_by_username(*, space_id: str, username: str, capability: str) -> int:
    """按用户名与能力撤销平台授权，返回删除条数。"""
    deleted, _ = UserCapabilityGrant.objects.filter(
        space_id=str(space_id),
        username=username,
        capability=capability,
    ).delete()
    return deleted
