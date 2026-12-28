"""验收台本地业务数据模型。

只保存当前租户内的流程授权记录，不保存票据、登录凭据或流程树。
"""

from django.db import models


class TemplateGrant(models.Model):
    """同租户用户对某个流程的显式授权。"""

    PERMISSION_VIEW = "view"
    PERMISSION_EDIT = "edit"
    PERMISSION_CHOICES = (
        (PERMISSION_VIEW, "查看"),
        (PERMISSION_EDIT, "编辑"),
    )

    space_id = models.CharField(max_length=16)
    tenant_id = models.CharField(max_length=64)
    template_id = models.CharField(max_length=16)
    grantee_username = models.CharField(max_length=128)
    permission = models.CharField(max_length=8, choices=PERMISSION_CHOICES, default=PERMISSION_VIEW)
    granted_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "流程授权"
        verbose_name_plural = "流程授权"
        constraints = [
            models.UniqueConstraint(
                fields=["space_id", "tenant_id", "template_id", "grantee_username"],
                name="uniq_lab_template_grant",
            )
        ]
        indexes = [
            models.Index(fields=["space_id", "tenant_id", "template_id"], name="lab_tpl_grant_tpl_idx"),
            models.Index(fields=["space_id", "tenant_id", "grantee_username"], name="lab_tpl_grant_user_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.space_id}:{self.tenant_id}:{self.template_id}:{self.grantee_username}"


class UserCapabilityGrant(models.Model):
    """平台管理员授予某租户用户的额外能力（编辑流程/任务操作）。"""

    CAPABILITY_EDIT = "edit"
    CAPABILITY_TASK = "task"
    CAPABILITY_CHOICES = (
        (CAPABILITY_EDIT, "编辑流程"),
        (CAPABILITY_TASK, "任务操作"),
    )

    space_id = models.CharField(max_length=16)
    tenant_id = models.CharField(max_length=64)
    username = models.CharField(max_length=128)
    capability = models.CharField(max_length=16, choices=CAPABILITY_CHOICES)
    granted_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "用户能力授权"
        verbose_name_plural = "用户能力授权"
        constraints = [
            models.UniqueConstraint(
                fields=["space_id", "tenant_id", "username", "capability"],
                name="uniq_lab_user_capability",
            )
        ]
        indexes = [
            models.Index(fields=["space_id", "tenant_id", "username"], name="lab_user_cap_user_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.space_id}:{self.tenant_id}:{self.username}:{self.capability}"
