"""Coverage rules: every command, compose file, workflow, Next.js app, MCP server and component folder has an entry."""

from pathlib import PurePosixPath
import fnmatch
import tomllib

from .repository import path_problem, string_list, walk

MCP_SERVER = "resource-plane/apps/web/mcp/server.ts"
COMPONENT_ROOTS = ("dashboard", "dashboard-deployer", "resource-plane")


def coverage_problems(root, items):
    """Return (rule, message) for each source the map leaves uncovered. `items` holds (section, entry) pairs."""
    return [
        *_command_problems(root, items),
        *_exact_problems(root, items),
        *_next_app_problems(root, items),
        *_mcp_problems(root, items),
        *_component_problems(root, items),
    ]


def _codes(items, *, kind=None, section=None):
    """Well-formed `code` paths of the entries with this kind or section. Existence is checked elsewhere."""
    paths = []
    for entry_section, entry in items:
        if kind is not None and entry.get("kind") != kind:
            continue
        if section is not None and entry_section != section:
            continue
        for value in string_list(entry.get("code")):
            if path_problem(value) is None:
                paths.append(PurePosixPath(value))
    return paths


def _covers(code, target):
    """A code path covers the target it names exactly, or any target beneath it."""
    return target == code or code in target.parents


def _relative(root, path):
    return PurePosixPath(path.relative_to(root).as_posix())


def _command_problems(root, items):
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return [("source-missing", "pyproject.toml does not exist, so its [project.scripts] cannot be covered")]
    try:
        scripts = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {}).get("scripts", {})
    except tomllib.TOMLDecodeError as error:
        return [("source-missing", f"pyproject.toml is not valid TOML: {error}")]
    listed = {
        name
        for entry_section, entry in items
        if entry.get("kind") == "cli"
        for name in string_list(entry.get("commands"))
    }
    return [
        ("coverage-command", f"[project.scripts] command {name!r} is in no cli entry's commands")
        for name in sorted(scripts)
        if name not in listed
    ]


def _exact_problems(root, items):
    """Compose files and workflows must be named exactly; a folder that contains them does not count."""
    problems = []
    stacks = set(_codes(items, kind="compose-stack"))
    for directory, _subdirectories, files in walk(root):
        for name in files:
            if fnmatch.fnmatchcase(name, "docker-compose*.yml") or name == "compose.yml":
                path = _relative(root, directory / name)
                if path not in stacks:
                    problems.append(("coverage-compose", f"{path} is not the exact code of any compose-stack entry"))
    workflows = set(_codes(items, kind="ci-workflow"))
    for path in sorted((root / ".github/workflows").glob("*.yml")):
        relative = _relative(root, path)
        if relative not in workflows:
            problems.append(("coverage-workflow", f"{relative} is not the exact code of any ci-workflow entry"))
    return problems


def _next_app_problems(root, items):
    apps = _codes(items, kind="web-app")
    problems = []
    for directory, _subdirectories, files in walk(root):
        if any(fnmatch.fnmatchcase(name, "next.config.*") for name in files):
            relative = _relative(root, directory)
            if not any(_covers(app, relative) for app in apps):
                problems.append(("coverage-web-app", f"{relative} has a next.config but no web-app entry covers it"))
    return problems


def _mcp_problems(root, items):
    if not (root / MCP_SERVER).is_file():
        return [("source-missing", f"{MCP_SERVER} does not exist, so its MCP coverage cannot be checked")]
    server = PurePosixPath(MCP_SERVER)
    if not any(_covers(code, server) for code in _codes(items, kind="mcp")):
        return [("coverage-mcp", f"{MCP_SERVER} is not covered by any mcp entry's code")]
    return []


def _component_problems(root, items):
    """Only ui entries count: a web-app entry that covers a components folder does not map its UI."""
    ui = _codes(items, section="ui")
    problems = []
    for name in COMPONENT_ROOTS:
        for directory, _subdirectories, _files in walk(root / name):
            if directory.name == "components":
                relative = _relative(root, directory)
                if not any(_covers(code, relative) for code in ui):
                    problems.append(("coverage-ui", f"{relative} is not covered by any ui entry's code"))
    return problems
