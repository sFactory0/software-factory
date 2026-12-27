"""The Factory Backend's feature routers, kept in one composition helper beside `web.py`."""

from __future__ import annotations


def include_routers(router) -> None:
    """Include every feature router in the authenticated parent router."""
    from sandbox.agent_sessions import router as agent_sessions_router
    from sandbox.agent_config import router as agent_config_router
    from sandbox.agent_feedback import agent_feedback_router
    from sandbox.apps import apps_router
    from sandbox.billing import billing_router
    from sandbox.commit_status import create_router as create_commit_status_router
    from sandbox.context7_login import router as context7_login_router
    from sandbox.costs import costs_router
    from sandbox.credentials_transfer import router as credentials_transfer_router
    from sandbox.deployments._api import router as dashboard_deploy_router
    from sandbox.device_signins import create_router as create_device_signins_router
    from sandbox.docker._api import router as docker_launches_router
    from sandbox.docker._login_routes import router as docker_login_router
    from sandbox.docker._usage import DockerUsageService
    from sandbox.docker._usage_routes import create_router as create_docker_usage_router
    from sandbox.docs_deploy import docs_deploy_router
    from sandbox.deployment_stack import create_router as create_deployment_stack_router
    from sandbox.host_config import modal_profiles_router
    from sandbox.github_app._routes import management_router as github_app_router
    from sandbox.host_config import router as host_config_router
    from sandbox.host_config._credential_health_routes import router as credential_health_router
    from sandbox.host_config import factory_host_router
    from sandbox.host_config import factory_test_user_router
    from sandbox.host_api import create_router as create_host_api_router
    from sandbox.sign_ins import create_router as create_sign_ins_router
    from sandbox.sign_in_volumes import create_router as create_sign_in_volumes_router
    from sandbox.sign_in_volumes import reconcile_on_read
    from sandbox.issues import issue_router
    from sandbox.launch_options import launch_options_router
    from sandbox.factory_database import factory_database_router
    from sandbox.factory_records import config_records_router
    from sandbox.modal_launches._api import router as modal_launches_router
    from sandbox.modal_apps import create_router as create_modal_apps_router
    from sandbox.openshell._api import router as openshell_launches_router
    from sandbox.projects._comparison_routes import router as project_comparison_router
    from sandbox.projects._method_routes import router as project_method_router
    from sandbox.projects._record_routes import router as project_records_router
    from sandbox.projects._routes import router as projects_router
    from sandbox.providers import router as providers_router
    from sandbox.quotas import quota_router
    from sandbox.sandbox_credentials import router as sandbox_credentials_router
    from sandbox.scratchpad import scratchpad_router
    from sandbox.settings_transfer import router as settings_transfer_router
    from sandbox.t3_connect import create_router as create_t3_connect_router
    from sandbox.t3_pairing import host_t3_router, t3_pairing_router
    from sandbox.workstation._installed_context import installed_context_router
    from sandbox.trusted_devices import management_router as trusted_devices_router
    from sandbox.vercel import create_router as create_vercel_router
    from sandbox.vercel import VercelDashboardsService, VercelHostingStore, VercelService, VercelStore, VercelUsageService
    from sandbox.vercel._source_store import SourceArchiveStore
    from sandbox.provider_snapshots import ProviderSnapshotStore
    from sandbox.writing_model import settings_router

    def vercel_store():
        from sandbox.apps._store import get_default_store

        return VercelStore(get_default_store().database)

    def vercel_hosting():
        from sandbox.projects._record_store import default_project_record_store

        return VercelHostingStore(default_project_record_store())

    def vercel_token():
        return VercelService(vercel_store(), vercel_hosting()).access_token()

    def vercel_usage():
        from sandbox.apps._store import get_default_store

        return VercelUsageService(
            ProviderSnapshotStore(get_default_store().database),
            lambda: vercel_store().connection(),
            vercel_token,
        )

    def vercel_dashboards():
        from sandbox.apps._store import get_default_store

        return VercelDashboardsService(
            ProviderSnapshotStore(get_default_store().database),
            lambda: vercel_store().connection(),
            vercel_token,
            sources=SourceArchiveStore(),
        )

    def vercel_previews():
        from sandbox.vercel._credentials import VercelCredentials
        from sandbox.vercel._preview_release import PreviewReleaseService

        return PreviewReleaseService(VercelCredentials(vercel_store()), sources=SourceArchiveStore())

    def docker_usage():
        from sandbox.apps._store import get_default_store
        from sandbox.docker import _auth

        return DockerUsageService(
            ProviderSnapshotStore(get_default_store().database),
            _auth.load_connection,
            _auth.token_source(),
        )

    for feature in (
        agent_sessions_router,
        agent_config_router,
        apps_router,
        costs_router,
        billing_router,
        quota_router,
        providers_router,
        launch_options_router,
        agent_feedback_router,
        project_records_router,
        config_records_router,
        factory_database_router,
        project_method_router,
        project_comparison_router,
        projects_router,
        sandbox_credentials_router,
        settings_router,
        openshell_launches_router,
        docker_launches_router,
        modal_launches_router,
        create_modal_apps_router(),
        docker_login_router,
        create_docker_usage_router(docker_usage),
        context7_login_router,
        modal_profiles_router,
        host_config_router,
        credential_health_router,
        github_app_router,
        factory_host_router,
        factory_test_user_router,
        create_host_api_router(),
        settings_transfer_router,
        credentials_transfer_router,
        scratchpad_router,
        issue_router,
        t3_pairing_router,
        host_t3_router,
        installed_context_router,
        trusted_devices_router,
        create_t3_connect_router(),
        create_device_signins_router(),
        dashboard_deploy_router,
        docs_deploy_router,
        create_sign_ins_router(before_read=reconcile_on_read),
        create_sign_in_volumes_router(),
        create_vercel_router(
            vercel_store, vercel_hosting, usage=vercel_usage, dashboards=vercel_dashboards, previews=vercel_previews,
            sources=SourceArchiveStore(),
        ),
        create_deployment_stack_router(vercel_dashboards_getter=vercel_dashboards),
        create_commit_status_router(),
    ):
        router.include_router(feature)
