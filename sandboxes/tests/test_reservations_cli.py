"""`modal-sandbox reservation`: the operator's commands for holding, renewing, releasing and taking over (ADR 0188)."""

import json

import pytest

from sandbox.factory_reservations import ReservationLedger
from sandbox.factory_reservations._cli import main

pytestmark = pytest.mark.slow_sandbox


class Clock:
    def __init__(self, now: float = 2_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def _json(captured) -> dict:
    return json.loads(captured.out)


def test_acquire_prints_the_token_once_and_status_never_shows_it(factory_reservation_ledger, capsys):
    status = main(["acquire", "--scope", "staging", "--purpose", "verify staging", "--owner", "agent-a"],
                  ledger=factory_reservation_ledger)
    acquired = _json(capsys.readouterr())

    assert status == 0
    assert acquired["token"] and acquired["state"] == "active"
    assert main(["status"], ledger=factory_reservation_ledger) == 0
    listed = _json(capsys.readouterr())
    assert listed["reservations"][0]["owner"] == "agent-a"
    assert "token" not in listed["reservations"][0]


def test_acquire_tells_the_operator_how_to_run_commands_under_the_reservation(factory_reservation_ledger, capsys):
    main(["acquire", "--scope", "live", "--purpose", "verify live"], ledger=factory_reservation_ledger)

    hint = capsys.readouterr().err
    assert "FACTORY_RESERVATION_ID=" in hint and "FACTORY_RESERVATION_TOKEN" in hint


def test_a_second_acquire_is_refused_with_exit_status_three_and_the_holder_named(factory_reservation_ledger, capsys):
    main(["acquire", "--scope", "live", "--purpose", "verify live", "--owner", "agent-a"],
         ledger=factory_reservation_ledger)
    capsys.readouterr()

    status = main(["acquire", "--scope", "host", "--purpose", "upgrade", "--owner", "agent-b"],
                  ledger=factory_reservation_ledger)

    assert status == 3
    assert "agent-a" in capsys.readouterr().err


def test_renew_and_release_use_the_session_reservation_from_the_environment(factory_reservation_ledger, monkeypatch, capsys):
    main(["acquire", "--scope", "live", "--purpose", "verify"], ledger=factory_reservation_ledger)
    held = _json(capsys.readouterr())
    monkeypatch.setenv("FACTORY_RESERVATION_ID", held["id"])
    monkeypatch.setenv("FACTORY_RESERVATION_TOKEN", held["token"])

    assert main(["renew", "--ttl-minutes", "45"], ledger=factory_reservation_ledger) == 0
    assert _json(capsys.readouterr())["state"] == "active"
    assert main(["release"], ledger=factory_reservation_ledger) == 0
    assert _json(capsys.readouterr())["state"] == "released"
    assert factory_reservation_ledger.status() == []


def test_renew_without_the_token_is_a_usage_error(factory_reservation_ledger, monkeypatch, capsys):
    monkeypatch.setenv("FACTORY_RESERVATION_ID", "abc")
    monkeypatch.delenv("FACTORY_RESERVATION_TOKEN", raising=False)

    assert main(["renew"], ledger=factory_reservation_ledger) == 2
    assert "FACTORY_RESERVATION_TOKEN" in capsys.readouterr().err


def test_release_without_any_reservation_id_is_a_usage_error(factory_reservation_ledger, monkeypatch, capsys):
    monkeypatch.delenv("FACTORY_RESERVATION_ID", raising=False)

    assert main(["release"], ledger=factory_reservation_ledger) == 2
    assert "reservation id" in capsys.readouterr().err


def test_takeover_of_a_stale_reservation_needs_the_confirmation_flag(tmp_path, capsys):
    clock = Clock()
    ledger = ReservationLedger(tmp_path / "factory-reservations.sqlite3", clock=clock)
    stale = ledger.acquire(scope="staging", owner="agent-a", purpose="verify", ttl_seconds=600)
    clock.now += 601

    refused = main(["takeover", stale["id"], "--purpose", "recover staging"], ledger=ledger)
    confirmed = main(
        ["takeover", stale["id"], "--purpose", "recover staging", "--confirm-previous-work-stopped"], ledger=ledger,
    )

    captured = capsys.readouterr()
    assert refused == 3
    assert "confirm-previous-work-stopped" in captured.err
    assert confirmed == 0
    successor = json.loads(captured.out)
    assert successor["taken_over"] == stale["id"]
    assert successor["token"]


@pytest.mark.parametrize("argv", [["acquire", "--scope", "production", "--purpose", "x"], ["acquire", "--scope", "live"]])
def test_acquire_rejects_unknown_scopes_and_a_missing_purpose(argv):
    with pytest.raises(SystemExit) as usage:
        main(argv, ledger=None)

    assert usage.value.code == 2


def test_an_unreachable_ledger_is_reported_and_is_not_treated_as_a_free_scope(factory_reservation_ledger, monkeypatch, capsys):
    from sandbox.factory_reservations import ReservationUnavailable

    class Down:
        def status(self, **_kwargs):
            raise ReservationUnavailable("The Factory Host reservation ledger did not answer.")

    assert main(["status"], ledger=Down()) == 1
    assert "did not answer" in capsys.readouterr().err
