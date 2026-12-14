"""Factory App domain models, persistent store, Launch Coordinator, and FastAPI router."""

from __future__ import annotations

from ._coordinator import (
    AppNotFoundError,
    AppNotReadyError,
    AppSandboxStoppedError,
    LaunchCoordinator,
)
from ._github_repos import (
    CachedGitHubRepo,
    RepositoryCatalogCache,
    fetch_github_org_repos,
    normalize_repo_spec,
)
from ._models import (
    DEFAULT_APP_BASE_PORT,
    CreateAppPayload,
    FactoryAppRecord,
    FactoryAppView,
    LaunchRequestRecord,
    LaunchStatus,
    LaunchStatusResponse,
    LaunchStep,
    ModelChoice,
    ModelOption,
    OpenAppResponse,
    build_direct_chat_url,
    build_initial_thread_prompt,
    derive_app_slug,
    derive_app_title,
    derive_worktree_branch,
    resolve_default_thought_level,
)
from ._routes import (
    apps_router,
    get_coordinator,
    set_coordinator_factory,
    set_launch_dispatcher,
)
from ._store import (
    FactoryStateStore,
    get_default_store,
    set_default_store,
)

__all__ = [
    "AppNotFoundError",
    "AppNotReadyError",
    "AppSandboxStoppedError",
    "CachedGitHubRepo",
    "CreateAppPayload",
    "DEFAULT_APP_BASE_PORT",
    "FactoryAppRecord",
    "FactoryAppView",
    "FactoryStateStore",
    "LaunchCoordinator",
    "LaunchRequestRecord",
    "LaunchStatus",
    "LaunchStatusResponse",
    "LaunchStep",
    "ModelChoice",
    "ModelOption",
    "OpenAppResponse",
    "RepositoryCatalogCache",
    "apps_router",
    "build_direct_chat_url",
    "build_initial_thread_prompt",
    "derive_app_slug",
    "derive_app_title",
    "derive_worktree_branch",
    "fetch_github_org_repos",
    "get_coordinator",
    "get_default_store",
    "normalize_repo_spec",
    "resolve_default_thought_level",
    "set_coordinator_factory",
    "set_default_store",
    "set_launch_dispatcher",
]
