"""Proof that the optional blocks in `shared/startup.d/` match their monolithic startup baseline
(ADR 0150 decision 5, ADR 0148 decision 7).

`fixtures/startup/startup_monolithic.sh.txt` is the monolithic startup baseline from before the split, with the S6
Staging Key addition applied to its SOPS block. Historical Filesystem Snapshots still run a script like it. The split
is mechanical: every moved block sits verbatim in exactly one stage file, and the main script is the baseline minus
those blocks, plus the dispatch header and one `run_startup_phase` line per phase."""

from pathlib import Path

from startup_support import DISPATCH_LINE, HEADER_BEGIN, HEADER_END, inline_stages, inlined_startup_text

from sandbox.launch_options import STARTUP_PHASES, startup_stage_files, startup_stages

SANDBOXES = Path(__file__).resolve().parents[2]
OLD = (SANDBOXES / "tests" / "fixtures" / "startup" / "startup_monolithic.sh.txt").read_text(encoding="utf-8")
MAIN = (SANDBOXES / "shared" / "startup.sh").read_text(encoding="utf-8")


def test_inlining_the_stage_files_reproduces_the_monolithic_script():
    assert inlined_startup_text() == OLD


def test_every_moved_block_is_verbatim_in_exactly_one_stage_file():
    for path in startup_stage_files():
        block = path.read_text(encoding="utf-8")
        assert block and OLD.count(block) == 1, path.name
        assert MAIN.count(block) == 0, f"{path.name} is also still in startup.sh"


def test_the_main_script_is_the_old_script_minus_the_blocks_plus_the_dispatch():
    remaining = OLD
    for path in startup_stage_files():
        remaining = remaining.replace(path.read_text(encoding="utf-8"), "", 1)
    lines = MAIN.splitlines(keepends=True)
    begin, end = lines.index(HEADER_BEGIN), lines.index(HEADER_END)
    without_header = [*lines[:begin], *lines[end + 2:]]
    without_dispatch = [line for line in without_header if not DISPATCH_LINE.fullmatch(line)]
    assert "".join(without_dispatch) == remaining


def test_the_main_script_runs_every_phase_once_in_declared_order():
    phases = [match["phase"] for line in MAIN.splitlines(keepends=True) if (match := DISPATCH_LINE.fullmatch(line))]
    assert phases == [phase.name for phase in STARTUP_PHASES]
    assert inline_stages(MAIN) == OLD


def test_the_registry_order_is_the_order_the_blocks_had_in_the_old_script():
    positions = [OLD.index(path.read_text(encoding="utf-8")) for path in startup_stage_files()]
    assert positions == sorted(positions)
    assert len(startup_stages()) == len(positions) == 12


def test_only_cross_cutting_enable_checks_stay_in_the_main_script():
    """Credentials setup and the Python requirements install read several options at once, so they stay in main."""
    kept = [line.strip() for line in MAIN.splitlines() if "ENABLE_" in line and not line.startswith("#")]
    assert kept == [
        'if [ "${ENABLE_MODAL:-}" = "1" ] || [ "${ENABLE_SOPS:-}" = "1" ] || [ "${ENABLE_T3:-}" = "1" ]; then',
        'if [ "${ENABLE_MODAL:-}" = "1" ]; then',
        'if [ "${ENABLE_T3:-}" = "1" ]; then',
        'if [ "${ENABLE_MODAL:-}" = "1" ] && [ -f "requirements.txt" ]; then',
        'if [ "${ENABLE_T3_PERSISTENCE:-0}" = "1" ] && [ -x "/usr/local/bin/t3-usage-sync" ] && [ -d "/root/.t3-storage" ]; then',
    ]


def test_the_script_still_ends_by_replacing_itself_with_sleep_infinity():
    assert MAIN.rstrip("\n").splitlines()[-1] == "exec sleep infinity"
    assert "trap cleanup_t3 EXIT SIGTERM" in MAIN
