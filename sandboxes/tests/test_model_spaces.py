"""Characterize the model spaces that deliberately do not share ``t3.models``.

The Writing Model catalog is its own space: its harness provider and thought
levels differ from the T3 catalog, so it stays on its own contract.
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
    # ``claudeAgent`` is the Writing Model catalog's harness provider; the
    # Automation catalog's Provider literal and provider/model pairs differ.
    t3_pairs = {
        (row["provider"], row["model"])
        for row in store.get_agent_config()[0]["t3"]["models"]
    }
    assert ("claudeAgent", "claude-haiku-5-5") not in t3_pairs
