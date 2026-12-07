"""Pure issue dependency-graph shaping, cycle detection, and Mermaid source."""

from __future__ import annotations

import re
from typing import Any, Iterable

from ._models import Blocker, DependencyEdge, DependencyNode, IssueDependencyGraph

_ISSUE_URL = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/]+)/([^/]+)/issues/(\d+)(?:[/?#].*)?$", re.I
)
_API_REPO_URL = re.compile(r"^https?://api\.github\.com/repos/([^/]+)/([^/]+)/?$", re.I)


def issue_key(repo: str, number: int) -> str:
    return f"{repo.casefold()}#{number}"


def issue_url(repo: str, number: int) -> str:
    return f"https://github.com/{repo}/issues/{number}"


def repository_from_url(url: str) -> str | None:
    """Resolve a repository from a GitHub issue or API repository URL."""
    match = _ISSUE_URL.match(url or "")
    if match:
        return f"{match.group(1)}/{match.group(2)}"
    match = _API_REPO_URL.match(url or "")
    return f"{match.group(1)}/{match.group(2)}" if match else None


def build_issue_graph(
    repo: str,
    rows: Iterable[dict[str, Any]],
    blockers_by_number: dict[int, list[Blocker]],
    refreshed_at: str,
) -> IssueDependencyGraph:
    """Build one repository's graph from open issues and their native blockers."""
    rows = [row for row in rows if isinstance(row.get("number"), int)]
    nodes: dict[str, DependencyNode] = {}
    for row in rows:
        number = row["number"]
        key = issue_key(repo, number)
        labels = [
            str(item.get("name", ""))
            for item in row.get("labels", [])
            if isinstance(item, dict)
        ]
        nodes[key] = DependencyNode(
            key=key,
            repo=repo,
            number=number,
            title=str(row.get("title") or ""),
            url=issue_url(repo, number),
            state=str(row.get("state") or "open"),
            ready="ready-for-agent" in labels,
        )

    edges: dict[tuple[str, str], DependencyEdge] = {}
    for row in rows:
        dependent_key = issue_key(repo, row["number"])
        for blocker in blockers_by_number.get(row["number"], []):
            blocker_repo = blocker.repo or repo
            blocker_key = issue_key(blocker_repo, blocker.number)
            if blocker_key not in nodes:
                nodes[blocker_key] = DependencyNode(
                    key=blocker_key,
                    repo=blocker_repo,
                    number=blocker.number,
                    title=blocker.title or f"Issue #{blocker.number}",
                    url=blocker.url or issue_url(blocker_repo, blocker.number),
                    state=blocker.state or "unknown",
                    context=True,
                )
            edges.setdefault(
                (blocker_key, dependent_key),
                DependencyEdge(blocker=blocker_key, dependent=dependent_key),
            )

    for edge in edges.values():
        blocker = nodes.get(edge.blocker)
        dependent = nodes.get(edge.dependent)
        if blocker is None or dependent is None or dependent.context:
            continue
        if blocker.state.casefold() != "closed":
            dependent.blocked = True

    ordered = sorted(
        nodes.values(),
        key=lambda node: (node.context, node.number, node.repo.casefold()),
    )
    ordered_edges = sorted(
        edges.values(), key=lambda edge: (edge.blocker, edge.dependent)
    )
    cycles = _cycles(nodes, ordered_edges)
    return IssueDependencyGraph(
        repo=repo,
        nodes=ordered,
        edges=ordered_edges,
        cycles=cycles,
        mermaid=_mermaid(repo, ordered, ordered_edges),
        open_issues=len(rows),
        refreshed_at=refreshed_at,
    )


def _cycles(
    nodes: dict[str, DependencyNode], edges: list[DependencyEdge]
) -> list[list[str]]:
    """Tarjan's strongly connected components, marking cyclic nodes and edges."""
    adjacency: dict[str, list[str]] = {key: [] for key in nodes}
    for edge in edges:
        adjacency.setdefault(edge.blocker, []).append(edge.dependent)
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0

    for root in nodes:
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, position = work[-1]
            if node not in index:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            if position < len(adjacency.get(node, [])):
                following = adjacency[node][position]
                work[-1] = (node, position + 1)
                if following not in index:
                    work.append((following, 0))
                elif following in on_stack:
                    low[node] = min(low[node], index[following])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] != index[node]:
                continue
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            components.append(component)

    cyclic: list[list[str]] = []
    for component in components:
        members = set(component)
        self_loop = any(
            edge.blocker == edge.dependent and edge.blocker in members for edge in edges
        )
        if len(component) == 1 and not self_loop:
            continue
        for key in component:
            if key in nodes:
                nodes[key].in_cycle = True
        for edge in edges:
            if edge.blocker in members and edge.dependent in members:
                edge.in_cycle = True
        cyclic.append(sorted(component))
    return sorted(cyclic, key=lambda keys: keys[0])


def _mermaid(
    repo: str, nodes: list[DependencyNode], edges: list[DependencyEdge]
) -> str:
    ids = {node.key: f"n{position}" for position, node in enumerate(nodes)}
    lines = ["flowchart LR"]
    for node in nodes:
        lines.append(f'  {ids[node.key]}["{_label(repo, node)}"]')
    for edge in edges:
        if edge.blocker in ids and edge.dependent in ids:
            lines.append(f"  {ids[edge.blocker]} --> {ids[edge.dependent]}")
    context = [ids[node.key] for node in nodes if node.context]
    cyclic = [ids[node.key] for node in nodes if node.in_cycle]
    if context:
        lines.append(
            "  classDef context stroke-dasharray: 5 5,fill:#f8fafc,stroke:#94a3b8,color:#475569;"
        )
        lines.append(f"  class {','.join(context)} context")
    if cyclic:
        lines.append(
            "  classDef cycle fill:#fffbeb,stroke:#d97706,stroke-width:3px,color:#92400e;"
        )
        lines.append(f"  class {','.join(cyclic)} cycle")
    for node in nodes:
        if node.url.startswith("https://github.com/"):
            lines.append(
                f'  click {ids[node.key]} "{node.url}" "Open Issue #{node.number}"'
            )
    for position, edge in enumerate(edges):
        if edge.in_cycle:
            lines.append(f"  linkStyle {position} stroke:#d97706,stroke-width:2.5px")
    return "\n".join(lines)


def _label(repo: str, node: DependencyNode) -> str:
    title = " ".join(node.title.split())[:80]
    for character, replacement in (
        ("&", "&amp;"),
        ('"', "'"),
        ("<", ""),
        (">", ""),
        ("[", "("),
        ("]", ")"),
        ("{", "("),
        ("}", ")"),
    ):
        title = title.replace(character, replacement)
    if node.context:
        closed = node.state.casefold() == "closed"
        if node.repo.casefold() == repo.casefold():
            detail = "context - closed" if closed else f"context - {node.repo}"
        else:
            detail = f"context - {node.repo}" + (" - closed" if closed else "")
    else:
        readiness = "ready-for-agent" if node.ready else "not ready-for-agent"
        dependency = "blocked" if node.blocked else "no open blockers"
        detail = f"{readiness} - {dependency}"
    return f"#{node.number} {title}<br/><small>{detail}</small>"
