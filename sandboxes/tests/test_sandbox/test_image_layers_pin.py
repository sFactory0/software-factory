"""Pins every combination of the remaining optional layers (ADR 0150 decision 5, ADR 0148 decision 7).

Modal caches an image layer by its command text and the order of the layers before it, so the optional layers must
keep their text AND their order for each combination of modal_tooling, react_native and xfce. T3 and browser
layers are unconditional and therefore appear in every recording.
`fixtures/sandbox_image/layers.json` was recorded from `build_sandbox_image` as it was before the layers were
declared in the Launch Option registry. The recorder stands in for the base image and logs every call made on it. A pin bump changes that text, so the fixture
is re-recorded with it (the Node 24.24.0, Chrome 159.0.8154.112-1 and Android CMake/NDK pin bumps are the latest)."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from unittest.mock import patch

import pytest

SANDBOXES = Path(__file__).resolve().parents[2]
FIXTURE = SANDBOXES / "tests" / "fixtures" / "sandbox_image" / "layers.json"
FLAGS = ("modal_tooling", "react_native", "xfce")


class _Recorder:
    """Stands in for a Modal Image: every method records its call and returns the recorder."""

    def __init__(self):
        self.log: list[list] = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.log.append([name, [_plain(arg) for arg in args], {k: _plain(v) for k, v in kwargs.items()}])
            return self

        return record


def _plain(value):
    if isinstance(value, Path):
        try:
            return value.relative_to(SANDBOXES).as_posix()
        except ValueError:
            return value.as_posix()
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def combination_name(**flags: bool) -> str:
    return "+".join(name for name in FLAGS if flags.get(name)) or "none"


def record_calls(**flags: bool) -> list[list]:
    """The calls `build_sandbox_image(**flags)` makes on the base image, in order."""
    from shared.image import _sandbox as sandbox_mod

    recorder = _Recorder()
    with patch.object(sandbox_mod, "environment_image", lambda **kwargs: recorder):
        sandbox_mod.build_sandbox_image(
            environment_ref="ghcr.io/example/environment@sha256:" + "a" * 64, **flags
        )
    return recorder.log


COMBINATIONS = [
    dict(zip(FLAGS, values, strict=True)) for values in itertools.product((False, True), repeat=len(FLAGS))
]


@pytest.fixture(scope="module")
def golden() -> dict[str, list]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_covers_every_combination(golden):
    assert sorted(golden) == sorted(combination_name(**flags) for flags in COMBINATIONS)
    assert len(golden) == 8


@pytest.mark.parametrize("flags", COMBINATIONS, ids=[combination_name(**flags) for flags in COMBINATIONS])
def test_layers_are_unchanged(flags, golden):
    actual, expected = record_calls(**flags), golden[combination_name(**flags)]
    assert actual == expected
    # Equality ignores the key order of an `env` mapping; the serialized text does not.
    assert json.dumps(actual, ensure_ascii=False) == json.dumps(expected, ensure_ascii=False)
