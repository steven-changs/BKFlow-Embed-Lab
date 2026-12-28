"""项目 URL 路由。"""

from django.conf import settings
from django.urls import include, path

from lab import views

urlpatterns = [
    path("healthz", views.healthz, name="lab_healthz"),
    path("healthz/", views.healthz),
    path("readyz", views.readyz, name="lab_readyz"),
    path("readyz/", views.readyz),
    path("", views.index, name="lab_index"),
    path("template-list/", views.template_list_page, name="lab_template_list_page"),
    path("logout/", views.logout_view, name="lab_logout"),
    path("switch-account/", views.switch_account_view, name="lab_switch_account"),
    path("api/me/", views.api_me, name="lab_api_me"),
    path("api/scenarios/", views.api_scenarios, name="lab_api_scenarios"),
    path("api/template-list/", views.api_template_list, name="lab_api_template_list"),
    path("api/template-list/open/", views.api_template_list_open, name="lab_api_template_list_open"),
    path("api/template-list/edit/", views.api_template_list_edit, name="lab_api_template_list_edit"),
    path("api/template-list/create/", views.api_template_list_create, name="lab_api_template_list_create"),
    path("api/template-list/copy/", views.api_template_list_copy, name="lab_api_template_list_copy"),
    path("api/template-list/task/", views.api_template_list_task, name="lab_api_template_list_task"),
    path("api/template-list/update/", views.api_template_list_update, name="lab_api_template_list_update"),
    path("api/template-list/delete/", views.api_template_list_delete, name="lab_api_template_list_delete"),
    path("api/template-list/users/", views.api_template_list_users, name="lab_api_template_list_users"),
    path("api/template-list/grants/", views.api_template_list_grants, name="lab_api_template_list_grants"),
    path("api/template-list/grant/", views.api_template_list_grant, name="lab_api_template_list_grant"),
    path("api/template-list/revoke/", views.api_template_list_revoke, name="lab_api_template_list_revoke"),
    path("api/template-list/capabilities/", views.api_template_list_capabilities, name="lab_api_template_list_capabilities"),
    path("api/template-list/capability/", views.api_template_list_capability, name="lab_api_template_list_capability"),
    path(
        "api/template-list/capability/revoke/",
        views.api_template_list_capability_revoke,
        name="lab_api_template_list_capability_revoke",
    ),
    path("api/embed-ticket/", views.api_embed_ticket, name="lab_api_embed_ticket"),
    path("api/token/apply/", views.api_token_apply, name="lab_api_token_apply"),
    path("api/embed-launch/", views.api_embed_launch, name="lab_api_embed_launch"),
    path("api/sdk-check/", views.api_sdk_check, name="lab_api_sdk_check"),
    path("api/report/", views.api_report, name="lab_api_report"),
]

if settings.LAB_MOCK_ALLOWED:
    urlpatterns += [
        path("mock/login/", views.mock_login_page, name="lab_mock_login_page"),
        path("mock/login/submit/", views.mock_login_submit, name="lab_mock_login_submit"),
        path("mock/logout/", views.logout_view, name="lab_mock_logout"),
        path(
            "mock/template/view/<int:resource_id>/",
            views.mock_canvas,
            {"kind": "template"},
            name="lab_mock_template_view",
        ),
        path(
            "mock/template/edit/<int:resource_id>/",
            views.mock_canvas,
            {"kind": "template_edit"},
            name="lab_mock_template_edit",
        ),
        path(
            "mock/taskflow/execute/<int:space_id>/",
            views.mock_task_canvas,
            name="lab_mock_task_view",
        ),
    ]

if settings.LAB_MODE == "pmc":
    urlpatterns += [
        path("account/", include("blueapps.account.urls")),
    ]
