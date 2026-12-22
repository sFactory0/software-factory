"""The Workstation Context sends agents to the T3 Code browser first and names the Playwright image (ADR 0231)."""

from __future__ import annotations

from sandbox.workstation import WorkstationContext, detect

REFERENCE = "docker.io/youngmahesh/software-factory-playwright:playwright-" + "ab" * 32


def _context(*capabilities: str, reference: str | None = REFERENCE) -> WorkstationContext:
    return WorkstationContext(
        kind="modal-vm-sandbox",
        backend="modal",
        isolation="vm",
        sandbox_id="box-1",
        manifest_version=1,
        manifest_digest="abcdef",
        capabilities=tuple(capabilities),
        playwright_image=reference,
    )


def test_the_context_tells_an_agent_to_test_with_the_t3_browser_before_playwright():
    text = _context("browser", "docker", "t3").markdown()
    assert "use the T3 Code browser (`preview_*` tools) first" in text
    assert "Pull the Playwright image only when the T3 Code browser cannot meet a testing requirement" in text
    assert f"- Playwright image: `{REFERENCE}`" in text
    assert "docker run --rm --ipc=host --network host" in text
    assert "Docker here: available." in text


def test_a_workstation_without_docker_says_the_image_cannot_run_there():
    text = _context("browser", "t3").markdown()
    assert "Docker here: unavailable" in text
    assert "cannot run in this workstation" in text
    assert f"`{REFERENCE}`" in text


def test_no_browser_testing_block_without_a_reference():
    text = _context("browser", "t3", reference=None).markdown()
    assert "Browser testing" not in text
    assert "Playwright" not in text


def test_the_reference_is_an_environment_variable_and_a_document_field():
    context = _context("browser", "docker")
    assert context.environment()["WORKSTATION_PLAYWRIGHT_IMAGE"] == REFERENCE
    assert context.document()["playwright_image"] == REFERENCE
    assert "WORKSTATION_PLAYWRIGHT_IMAGE" not in _context("browser", reference=None).environment()


def test_the_reference_survives_the_environment_round_trip(tmp_path):
    recovered = detect(_context("browser", "docker").environment(), home=tmp_path)
    assert recovered.playwright_image == REFERENCE
    assert "docker" in recovered.capabilities
