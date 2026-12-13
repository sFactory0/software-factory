"""The Factory Dashboard, the Deployment Dashboard and the App Template web base each keep one `globals.css`.

The Factory Dashboard's file is the reference. Every other copy must match it byte for byte, and each app's
root layout must import the copy beside it. The apps cannot import one shared file: each Docker build context
stops at its own directory (`dashboard/` and `dashboard-deployer/`), the host syncs `dashboard-deployer/` alone
(ADR 0099), and the dashboard stays buildable from its directory (ADR 0096). The copies are therefore held equal
by agreement (ADR 0148 decision 2). The Resources Dashboard has its own design system and is not in this set.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WEB_BASE_APP = REPO / "app-template" / "apps" / "web" / "base" / "app"
REFERENCE = REPO / "dashboard" / "apps" / "web" / "app" / "globals.css"
COPIES = {
    "Deployment Dashboard": REPO / "dashboard-deployer" / "app" / "globals.css",
    "App Template web base": WEB_BASE_APP / "globals.css",
}
ROOT_LAYOUTS = {
    "Factory Dashboard": REPO / "dashboard" / "apps" / "web" / "app" / "layout.tsx",
    "Deployment Dashboard": REPO / "dashboard-deployer" / "app" / "layout.tsx",
    "App Template web base": WEB_BASE_APP / "layout.tsx",
}
IMPORTS_STYLESHEET_BESIDE_IT = re.compile(r"""^import\s+["']\./globals\.css["'];""", re.MULTILINE)


def test_reference_declares_the_tailwind_theme():
    """Keeps the agreement check from passing vacuously over an empty or unrelated file."""
    css = REFERENCE.read_text(encoding="utf-8")
    assert '@import "tailwindcss";' in css
    assert "@theme {" in css


@pytest.mark.parametrize("app", sorted(COPIES))
def test_copy_is_byte_identical_to_the_factory_dashboard_stylesheet(app):
    copy = COPIES[app]
    assert copy.read_bytes() == REFERENCE.read_bytes(), (
        f"{copy.relative_to(REPO)} differs from {REFERENCE.relative_to(REPO)}; "
        "change every copy in the same commit"
    )


@pytest.mark.parametrize("app", sorted(ROOT_LAYOUTS))
def test_root_layout_imports_the_stylesheet_beside_it(app):
    layout = ROOT_LAYOUTS[app]
    assert IMPORTS_STYLESHEET_BESIDE_IT.search(layout.read_text(encoding="utf-8")), (
        f"{layout.relative_to(REPO)} must import ./globals.css, the copy beside it"
    )
