"""The dashboard-login gate before a Credentials Transfer: throttling, lockout expiry, and clearing on success."""

import pytest

from sandbox.credentials_transfer._relogin import LockedOut, LoginGate, NotConfigured, WrongPassword


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _gate(clock, expected="dashboard-password", *, max_failures=5, window=600):
    return LoginGate(expected=lambda: expected, clock=clock, max_failures=max_failures, window=window)


def test_wrong_answers_count_and_a_correct_answer_clears_them():
    clock = _Clock()
    gate = _gate(clock)

    for _ in range(4):
        with pytest.raises(WrongPassword):
            gate.check("wrong")
    gate.check("dashboard-password")
    for _ in range(4):
        with pytest.raises(WrongPassword):
            gate.check("wrong")
    gate.check("dashboard-password")


def test_too_many_wrong_answers_lock_even_the_right_one_until_the_window_passes():
    clock = _Clock()
    gate = _gate(clock)
    for _ in range(5):
        with pytest.raises(WrongPassword):
            gate.check("wrong")

    with pytest.raises(LockedOut) as locked:
        gate.check("dashboard-password")
    assert locked.value.retry_after > 0
    with pytest.raises(LockedOut):
        gate.check("wrong")

    clock.now += 600
    gate.check("dashboard-password")


def test_a_password_that_is_not_text_is_wrong_and_a_missing_configuration_refuses():
    clock = _Clock()
    gate = _gate(clock)
    for value in (None, 12345, ["dashboard-password"]):
        with pytest.raises(WrongPassword):
            gate.check(value)

    with pytest.raises(NotConfigured):
        _gate(clock, expected=None).check("anything")


def test_reset_clears_a_lockout_and_counts_nothing_for_a_missing_configuration():
    clock = _Clock()
    gate = _gate(clock, max_failures=2)
    for _ in range(2):
        with pytest.raises(WrongPassword):
            gate.check("wrong")
    gate.reset()
    gate.check("dashboard-password")

    unconfigured = _gate(clock, expected=None, max_failures=1)
    for _ in range(3):
        with pytest.raises(NotConfigured):
            unconfigured.check("anything")
