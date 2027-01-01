"""Current docs, skills and the System Map stay free of the removed Factory Test User (ADR 0259)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STALE_NAMES = (
    "Factory Test User", "local-dev-login", "local_dev_login", "RUN_ORG_APP_LOGIN_", "/api/factory-test-user",
)
ACTIVE_FILES = (
    "readme.md",
    "GLOSSARY.md",
    "dashboard/README.md",
    "docs/guides/control-plane.md",
    "docs/reference/credentials.md",
    "docs/reference/environment.md",
    "docs/architecture/overview.md",
    "docs/guides/cli.md",
    "app-template/README.md",
    "app-template/packages/auth/README.md",
    "sandboxes/shared/skills/run-project/SKILL.md",
    "sandboxes/shared/skills/run-project/signal-ownership.md",
    "system-map/ui.yaml",
    "system-map/auth.yaml",
)
RETIRED_PATHS = (
    "sandboxes/sandbox/host_config/_factory_test_user_routes.py",
    "sandboxes/scripts/local_dev_login.py",
    "sandboxes/tests/test_local_dev_login.py",
    "sandboxes/shared/skills/run-project/local-login.md",
    "app-template/packages/auth/src/factory-test-user.ts",
    "app-template/packages/auth/tests/factory-test-user.test.ts",
    "dashboard/apps/web/components/settings/factory-test-user-section.tsx",
    "dashboard/apps/web/components/settings/factory-test-user-model.ts",
    "dashboard/apps/web/tests/factory-test-user-ui.test.ts",
    "sandboxes/tests/test_host_config/test_hc_factory_test_user.py",
)


def test_current_docs_skills_and_system_map_name_no_removed_factory_test_user():
    stale = []
    for relative in ACTIVE_FILES:
        text = (ROOT / relative).read_text(encoding="utf-8")
        for name in STALE_NAMES:
            if name in text:
                stale.append(f"{relative}: {name}")
    assert not stale, "Current docs still name the removed Factory Test User: " + ", ".join(stale)


def test_the_removed_factory_test_user_files_are_absent():
    survivors = [relative for relative in RETIRED_PATHS if (ROOT / relative).exists()]
    assert not survivors, f"Retired Factory Test User files still exist: {survivors}"
