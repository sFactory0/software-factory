"""Characterize the Writing Model catalog space after retiring ``t3.models``.

The Writing Model catalog is its own space: its harness provider and thought
levels differ from T3's thread defaults, so it stays on its own contract.
"""

from __future__ import annotations

from sandbox.apps import FactoryStateStore
from sandbox.writing_model._catalog import writing_model_options


def test_writing_model_is_selected_by_writing_catalog_id_and_provider(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    options = {
        option.id: option
        for option in writing_model_options({}, store, selected="claude-haiku")
    }

    assert options["claude-haiku"].provider == "claudeAgent"
    assert options["claude-haiku"].default_thought_level == "medium"
    assert [level.id for level in options["claude-haiku"].thought_levels] == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
        "ultrathink",
    ]
    document = store.get_agent_config()[0]
    assert "driver_order" not in document["t3"] and "models" not in document["t3"]
    # ``claudeAgent`` stays the Writing Model catalog's harness provider.
    writing = {entry["id"]: entry for entry in document["models"]["writing"]}
    assert (writing["claude-haiku"]["provider"], writing["claude-haiku"]["model"]) == (
        "claudeAgent", "claude-haiku-5-5",
    )
