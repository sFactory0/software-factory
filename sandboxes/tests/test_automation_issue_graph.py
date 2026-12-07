from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.automations import (
    AutomationService,
    AutomationStore,
    Blocker,
    create_router,
)
from sandbox.automations._github import AutomationGitHub
from sandbox.automations._graph import build_issue_graph, issue_key


class FakeFactoryStore:
    def get_repo_catalog(self):
        return SimpleNamespace(
            org="acme",
            repos=[SimpleNamespace(full_name="acme/widgets", default_branch="main")],
        )


class FakeGitHub:
    def __init__(self, graph=None, error=None):
        self.graph = graph
        self.error = error
        self.reads = 0
        self.tasks = []

    def issue_dependency_graph(self, task):
        self.reads += 1
        self.tasks.append(task)
        if self.error:
            raise self.error
        return self.graph


def row(
    number: int,
    title: str = "Issue",
    *,
    labels: list[str] | None = None,
    state: str = "open",
):
    return {
        "number": number,
        "title": title,
        "state": state,
        "html_url": f"https://github.com/acme/widgets/issues/{number}",
        "labels": [{"name": name} for name in (labels or [])],
    }


def blocker(number: int, *, repo: str = "acme/widgets", state: str = "open"):
    return Blocker(
        number=number,
        title=f"Blocker {number}",
        url=f"https://github.com/{repo}/issues/{number}",
        state=state,
        repo=repo,
    )


def graph_for(rows, blockers, refreshed_at="2026-12-07T00:00:00Z"):
    return build_issue_graph("acme/widgets", rows, blockers, refreshed_at)


def setup_service(tmp_path, graph=None, error=None):
    store = AutomationStore(tmp_path / "factory.db")
    catalog = SimpleNamespace(
        org="acme",
        repos=[SimpleNamespace(full_name="acme/widgets", default_branch="main")],
    )
    github = FakeGitHub(graph, error)
    service = AutomationService(
        store, repo_catalog=catalog, allowed_org="acme", github=github
    )
    return store, service, github


def test_graph_shapes_open_context_ready_and_blocked_nodes():
    graph = graph_for(
        [
            row(10, "Root", labels=["ready-for-agent"]),
            row(20, "Dependent"),
            row(30, "Also dependent"),
        ],
        {
            20: [blocker(10)],
            30: [blocker(5, state="closed"), blocker(7, repo="acme/other")],
        },
    )

    assert graph.open_issues == 3
    nodes = {node.key: node for node in graph.nodes}
    assert [node.number for node in graph.nodes] == [10, 20, 30, 5, 7]
    assert nodes[issue_key("acme/widgets", 10)].ready is True
    assert nodes[issue_key("acme/widgets", 20)].blocked is True
    assert nodes[issue_key("acme/widgets", 30)].blocked is True
    assert nodes[issue_key("acme/widgets", 5)].context is True
    assert nodes[issue_key("acme/widgets", 5)].state == "closed"
    assert nodes[issue_key("acme/other", 7)].repo == "acme/other"
    assert "context - acme/other" in graph.mermaid
    assert [(edge.blocker, edge.dependent) for edge in graph.edges] == sorted(
        [
            (issue_key("acme/widgets", 10), issue_key("acme/widgets", 20)),
            (issue_key("acme/widgets", 5), issue_key("acme/widgets", 30)),
            (issue_key("acme/other", 7), issue_key("acme/widgets", 30)),
        ]
    )


def test_mermaid_source_uses_blocker_to_dependent_arrows_links_and_context():
    graph = graph_for(
        [row(10, "Root"), row(20, "Dependent")],
        {20: [blocker(10), blocker(5, state="closed")]},
    )

    assert graph.mermaid.startswith("flowchart LR\n")
    assert (
        '  n0["#10 Root<br/><small>not ready-for-agent - no open blockers</small>"]'
        in graph.mermaid
    )
    assert "  n0 --> n1" in graph.mermaid
    assert "  n2 --> n1" in graph.mermaid
    assert (
        'click n0 "https://github.com/acme/widgets/issues/10" "Open Issue #10"'
        in graph.mermaid
    )
    assert "class n2 context" in graph.mermaid
    assert "classDef context stroke-dasharray: 5 5" in graph.mermaid
    assert "context - closed" in graph.mermaid
    assert "cycle" not in graph.mermaid


def test_cycles_are_preserved_and_highlighted():
    graph = graph_for(
        [row(1, "First"), row(2, "Second")], {1: [blocker(2)], 2: [blocker(1)]}
    )

    assert graph.cycles == [
        [issue_key("acme/widgets", 1), issue_key("acme/widgets", 2)]
    ]
    assert all(node.in_cycle for node in graph.nodes)
    assert all(edge.in_cycle for edge in graph.edges)
    assert "classDef cycle fill:#fffbeb" in graph.mermaid
    assert "class n0,n1 cycle" in graph.mermaid
    assert "linkStyle 0 stroke:#d97706" in graph.mermaid
    assert "linkStyle 1 stroke:#d97706" in graph.mermaid


def test_mermaid_labels_escape_titles_and_keep_one_line():
    graph = graph_for([row(1, 'Add "quoted" [label] <script>\nnext line')], {})
    line = next(line for line in graph.mermaid.splitlines() if line.startswith("  n0["))

    assert '"quoted"' not in line
    assert "'quoted'" in line
    assert "(label)" in line
    assert "<script>" not in line
    assert "\n" not in line


def test_github_fetches_every_open_issue_page_and_external_blocker_context(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    seen: list[str] = []

    def handler(request):
        path = request.url.path
        seen.append(path)
        if path.endswith("/dependencies/blocked_by"):
            number = int(path.split("/issues/")[-1].split("/")[0])
            if number == 1:
                return httpx.Response(200, json=[])
            if number == 2:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "number": 1,
                            "title": "Root",
                            "state": "open",
                            "html_url": "https://github.com/acme/widgets/issues/1",
                        }
                    ],
                )
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 9,
                        "title": "Other repo blocker",
                        "state": "closed",
                        "html_url": "https://github.com/acme/other/issues/9",
                    }
                ],
            )
        if path.endswith("/issues"):
            page = int(request.url.params["page"])
            return httpx.Response(
                200,
                json=[
                    row(1, "Root"),
                    row(2, "Second"),
                    row(3, "Third"),
                    {"number": 4, "title": "Pull request", "pull_request": {}},
                ]
                if page == 1
                else [],
            )
        return httpx.Response(404)

    api = AutomationGitHub(
        FakeFactoryStore(),
        store,
        token_resolver=lambda: "token",
        http_transport=httpx.MockTransport(handler),
    )
    task = SimpleNamespace(repo="acme/widgets", branch="main")
    graph = api.issue_dependency_graph(task)

    assert graph.open_issues == 3
    assert "/repos/acme/widgets/issues/4/dependencies/blocked_by" not in seen
    external = next(node for node in graph.nodes if node.repo == "acme/other")
    assert external.context is True and external.number == 9


def test_github_refuses_to_publish_a_partial_graph(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")

    def handler(request):
        if (
            request.url.path.endswith("/issues")
            and request.url.params.get("page") == "1"
        ):
            return httpx.Response(200, json=[row(number) for number in range(1, 101)])
        return httpx.Response(500, json={"message": "failure"})

    api = AutomationGitHub(
        FakeFactoryStore(),
        store,
        token_resolver=lambda: "token",
        http_transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RuntimeError):
        api.issue_dependency_graph(SimpleNamespace(repo="acme/widgets", branch="main"))
    assert store.get_issue_graph("acme/widgets") is None


def test_refresh_replaces_only_after_success_and_reads_stay_offline(tmp_path):
    previous = graph_for([row(1, "Old")], {}, refreshed_at="2026-12-01T00:00:00Z")
    current = graph_for([row(2, "New")], {}, refreshed_at="2026-12-07T00:00:00Z")
    store, service, github = setup_service(tmp_path, current)
    store.save_issue_graph(previous)

    assert (
        service.issue_dependency_graph("widgets")["graph"].refreshed_at
        == previous.refreshed_at
    )
    assert github.reads == 0

    refreshed = service.refresh_issue_dependency_graph("widgets")
    assert refreshed["graph"].refreshed_at == current.refreshed_at
    assert (
        service.issue_dependency_graph("acme/widgets")["graph"].refreshed_at
        == current.refreshed_at
    )
    assert github.tasks[0].id == "graph-read"


def test_failed_refresh_keeps_the_previous_graph_and_timestamp(tmp_path):
    previous = graph_for([row(1, "Old")], {}, refreshed_at="2026-12-01T00:00:00Z")
    store, service, github = setup_service(
        tmp_path, error=RuntimeError("GitHub request failed")
    )
    store.save_issue_graph(previous)

    with pytest.raises(RuntimeError):
        service.refresh_issue_dependency_graph("widgets")

    saved = service.issue_dependency_graph("widgets")["graph"]
    assert saved.refreshed_at == previous.refreshed_at
    assert [node.number for node in saved.nodes] == [1]


def test_graph_routes_require_catalog_repository_and_dashboard_auth(tmp_path):
    graph = graph_for([row(1, "Issue")], {})
    store, service, github = setup_service(tmp_path, graph)
    app = FastAPI()
    app.include_router(
        create_router(lambda: service, management_permission=lambda request: True)
    )
    client = TestClient(app)

    assert (
        client.get("/api/automation-issue-graph", params={"repo": "widgets"}).json()[
            "graph"
        ]
        is None
    )
    refreshed = client.post(
        "/api/automation-issue-graph/refresh", json={"repo": "widgets"}
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["graph"]["open_issues"] == 1
    assert (
        client.get("/api/automation-issue-graph", params={"repo": "widgets"}).json()[
            "graph"
        ]["open_issues"]
        == 1
    )
    assert (
        client.get(
            "/api/automation-issue-graph", params={"repo": "outside/repo"}
        ).status_code
        == 400
    )

    denied_app = FastAPI()
    denied_app.include_router(
        create_router(lambda: service, management_permission=lambda request: False)
    )
    denied = TestClient(denied_app, raise_server_exceptions=False)
    assert (
        denied.get(
            "/api/automation-issue-graph", params={"repo": "widgets"}
        ).status_code
        == 403
    )
    assert (
        denied.post(
            "/api/automation-issue-graph/refresh", json={"repo": "widgets"}
        ).status_code
        == 403
    )
