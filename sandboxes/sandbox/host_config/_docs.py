"""The Host Configuration key table of the environment reference, rendered from ``REGISTRY`` (ADR 0148, decision 4).

Only names, labels and where a key is seeded, launched, exported and shown are written here. A registry row holds no
value, and this table never reads one.
"""

from ._registry import REGISTRY, Key

_SECTIONS = {
    "general": "Host Defaults", "connections": "Connections", "providers": "Providers (Advanced)", "workspace": "Workspace",
}
_HEADER = "| Key | Label | Kind | Seeded from | Launched as | Exportable | Dashboard section |"
_RULE = "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"


def _row(key: Key) -> str:
    kind = "credential" if key.secret else "setting"
    seeded = ", ".join(f"`{name}`" for name in key.seed_env) or "none"
    launched = f"`{key.launch_env}`" if key.launch_env else "none"
    exportable = "yes" if key.exportable else "no"
    return f"| `{key.name}` | {key.label} | {kind} | {seeded} | {launched} | {exportable} | {_SECTIONS[key.section]} |"


def render_host_config_keys() -> str:
    """The Markdown table of every registered key in registry order: the body of the ``host-config-keys`` block."""
    return "\n".join([_HEADER, _RULE, *(_row(key) for key in REGISTRY.keys)]) + "\n"
