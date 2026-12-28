"""Selected accounts of an exclusive Provider take one slot each in account order, all or nothing; shared accounts ride along.

A launch that stops for an account leaves no lease, no working-copy row and no staged blob behind.
"""

import modal
import pytest

from sandbox import sign_ins
from sandbox.sign_in_volumes import _claim
from sandbox.sign_ins import SelectedAccountUnavailable
from sign_in_volumes_support import synthetic_files

pytestmark = pytest.mark.slow_sandbox


def _codex(h, name: str, identity: str) -> str:
    """A Codex account with one ready Sign-in. Returns the account id a launch selects."""
    return h.account_of(h.sign_in("codex", identity, name=name))


def test_two_selected_accounts_take_slots_a_then_c_in_account_order_with_the_primary_on_a(h, launching):
    work = _codex(h, "Work", "work@example.test")
    personal = _codex(h, "Personal", "personal@example.test")
    with launching("sb-1", sign_ins={"codex": [personal, work]}) as launch:  # request order does not set the primary
        rows = [row for row in launch.copies.report() if row["provider"] == "codex"]
        assert [(row["account_name"], row["primary"], row["instance_id"]) for row in rows] == [
            ("Work", True, "codex"), ("Personal", False, "codex-personal")]
        assert launch.copies.label("codex") == "A"
        assert launch.env["CODEX_PROFILE"] == "A"
    assert h.modal.volumes[("main", "factory-codex-a")].files  # the primary's copy is staged on slot A
    assert h.modal.volumes[("main", "factory-codex-c")].files  # the second account's copy is staged on slot C
    assert h.lease_rows() == 2


def test_a_third_selected_account_stops_the_launch_and_leaves_no_row_no_lease_and_no_blob(h, launching):
    accounts = [_codex(h, name, f"{name.lower()}@example.test") for name in ("Work", "Personal", "Third")]
    with pytest.raises(SelectedAccountUnavailable) as stopped:
        with launching("sb-1", sign_ins={"codex": accounts}):
            pass
    assert (stopped.value.provider, stopped.value.account_name, stopped.value.reason) == (
        "codex", "Third", "all_slots_in_use")
    assert h.service.status() == []  # no working-copy row
    assert h.lease_rows() == 0  # the two leases taken before the refusal rolled back with the transaction
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True, True, True]
    assert all(not volume.files for volume in h.modal.volumes.values())  # nothing was staged


def test_a_shared_account_and_an_exclusive_account_share_one_launch(h, launching, monkeypatch):
    codex = _codex(h, "Work", "work@example.test")
    google = h.signs.create_account("antigravity", "Google")
    h.signs.set_credentials(google["sign_ins"][0]["id"], synthetic_files("antigravity"), identity="subject-1")
    secrets = []
    monkeypatch.setattr(modal.Secret, "from_dict", staticmethod(lambda values, **kwargs: secrets.append(values) or object()))
    with launching("sb-1", sign_ins={"codex": [codex], "antigravity": [google["id"]]}) as launch:
        assert launch.env["CODEX_PROFILE"] == "A"
        assert set(launch.volumes) == {"/root/.codex-profile"}  # the shared account mounts nothing
        assert "ANTIGRAVITY_TOKENS" in secrets[0]
        rows = {row["provider"]: row for row in launch.copies.report()}
        assert (rows["codex"]["primary"], rows["codex"]["account_name"]) == (True, "Work")
        assert (rows["antigravity"]["primary"], rows["antigravity"]["account_name"]) == (True, "Google")
        assert rows["antigravity"]["instance_id"] == "antigravity"
    assert h.lease_rows() == 2


def test_an_account_whose_only_sign_in_is_in_use_stops_with_that_reason(h, launching):
    work = _codex(h, "Work", "work@example.test")
    with launching("sb-1"):  # an automatic launch takes the only Sign-in of Work
        with pytest.raises(SelectedAccountUnavailable) as stopped:
            with launching("sb-2", sign_ins={"codex": [work]}):
                pass
    assert (stopped.value.account_name, stopped.value.reason) == ("Work", "all_in_use")
    assert [row["sandbox"] for row in h.service.status()] == ["sb-1"]  # only the first launch's copy remains
    assert h.lease_rows() == 1


def test_an_unknown_account_stops_the_launch_as_not_found(h, launching):
    _codex(h, "Work", "work@example.test")
    with pytest.raises(SelectedAccountUnavailable) as stopped:
        with launching("sb-1", sign_ins={"codex": ["no-such-account"]}):
            pass
    assert (stopped.value.account_id, stopped.value.reason) == ("no-such-account", "not_found")
    assert h.lease_rows() == 0


def test_an_explicit_account_without_a_slot_prefix_stops_as_volume_prefix_unset(h, launching):
    work = _codex(h, "Work", "work@example.test")
    with pytest.raises(SelectedAccountUnavailable) as stopped:
        with launching("sb-1", sign_ins={"codex": [work]}, config={}):
            pass
    assert stopped.value.reason == "volume_prefix_unset"
    assert h.lease_rows() == 0


def test_a_named_sign_in_still_leases_that_sign_in_alone(h, launching):
    h.sign_in("codex", "a@example.test", name="Work")
    second = h.sign_in("codex", "b@example.test", name="Personal")
    with launching("sb-1", sign_ins={"codex": second}) as launch:
        rows = [row for row in launch.copies.report() if row["provider"] == "codex"]
    assert [(row["sign_in_id"], row["primary"], row["instance_id"]) for row in rows] == [(second, True, "codex")]
    assert h.lease_rows() == 1


def test_a_failure_before_bind_gives_back_every_selected_account(h, launching):
    work = _codex(h, "Work", "work@example.test")
    personal = _codex(h, "Personal", "personal@example.test")
    with pytest.raises(RuntimeError, match="create failed"):
        with launching("sb-1", sign_ins={"codex": [work, personal]}):
            raise RuntimeError("create failed")
    assert h.service.status() == []
    assert h.lease_rows() == 0
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True, True]
    assert all(not volume.files for volume in h.modal.volumes.values())


def test_the_claim_module_still_names_validate_selections():
    assert _claim.validate_selections is sign_ins.validate_selections
    assert _claim.validate_selections({"codex": ["acc-1", "acc-2"]}) == {"codex": ("acc-1", "acc-2")}
