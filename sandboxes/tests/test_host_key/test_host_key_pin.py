"""`modal-sandbox host pin`: fingerprints first, nothing written until the operator confirms."""

import os
import shutil
import stat
import subprocess
from types import SimpleNamespace

import pytest

from host_key_support import DEFAULT_KEYS, FakeStore, HOST, known_hosts_line, make_key, unreachable_store
from sandbox.config_store import ConfigStoreError
from sandbox.host_key import _pin_cli, _store
from sandbox.host_key._known_hosts import fingerprint, known_hosts_path
from sandbox.host_key._scan import ScanError, parse_scan, scan_host_keys

pytestmark = pytest.mark.slow_sandbox

CONFIG = SimpleNamespace(host=HOST, port=2222, user="root")
ED, ECDSA, RSA = DEFAULT_KEYS


def pin(argv, *, store=None, keys=DEFAULT_KEYS, tty=False, answer="yes", scan=None):
    store = store if store is not None else FakeStore()
    calls = {"scan": 0, "prompts": []}

    def fake_scan(host, port, timeout):
        calls["scan"] += 1
        assert (host, port) == (HOST, 2222)
        if isinstance(keys, Exception):
            raise keys
        return keys

    def fake_prompt(text):
        calls["prompts"].append(text)
        return answer

    code = _pin_cli.main(
        ["pin", *argv], resolve_config=lambda: CONFIG, scan=scan or fake_scan, open_store=lambda: store,
        interactive=lambda: tty, prompt=fake_prompt,
    )
    return code, store, calls


def test_prints_type_fingerprint_host_and_port_and_writes_nothing_without_a_terminal(capsys):
    code, store, _ = pin([])
    out, err = capsys.readouterr()
    assert code != 0
    assert f"{HOST}:2222" in out
    for key in DEFAULT_KEYS:
        assert key.key_type in out and key.fingerprint in out and key.fingerprint.startswith("SHA256:")
    assert store.writes == [] and not known_hosts_path().exists()
    assert f"modal-sandbox host pin --confirm {ED.fingerprint}" in err  # the exact next command, ed25519 preferred
    assert "Nothing was written" in err


def test_interactive_yes_stores_the_public_key_lines_and_materializes_the_local_file(capsys):
    code, store, calls = pin([], tty=True, answer="yes")
    assert code == 0 and len(calls["prompts"]) == 1
    (path, text, message), = store.writes
    assert path == "factory-host/known_hosts"
    assert text.splitlines() == [f"[{HOST}]:2222 {key.key_type} {key.key}" for key in DEFAULT_KEYS]
    assert all(len(line.split()) == 3 for line in text.splitlines())  # a host, a type and a public key: nothing else
    assert HOST in message and "pin" in message
    local = known_hosts_path()
    assert local.read_text() == text
    assert stat.S_IMODE(os.stat(local).st_mode) == 0o600 and stat.S_IMODE(os.stat(local.parent).st_mode) == 0o700


@pytest.mark.parametrize("answer", ["", "y", "no", "YES please", "Yes"])
def test_anything_but_yes_writes_nothing(answer):
    code, store, _ = pin([], tty=True, answer=answer)
    assert code != 0 and store.writes == [] and not known_hosts_path().exists()


def test_closed_stdin_writes_nothing():
    def eof(_):
        raise EOFError

    store = FakeStore()
    code = _pin_cli.main(["pin"], resolve_config=lambda: CONFIG, scan=lambda *a: DEFAULT_KEYS,
                         open_store=lambda: store, interactive=lambda: True, prompt=eof)
    assert code != 0 and store.writes == []


def test_confirm_with_a_fetched_fingerprint_pins_only_that_key():
    code, store, calls = pin(["--confirm", ECDSA.fingerprint])
    assert code == 0 and calls["prompts"] == []
    assert store.writes[0][1] == f"[{HOST}]:2222 {ECDSA.key_type} {ECDSA.key}\n"


def test_confirm_accepts_the_fingerprint_without_its_prefix():
    code, store, _ = pin(["--confirm", ED.fingerprint.removeprefix("SHA256:")])
    assert code == 0 and ED.key in store.writes[0][1]


def test_confirm_can_be_repeated():
    code, store, _ = pin(["--confirm", ED.fingerprint, "--confirm", RSA.fingerprint])
    assert code == 0 and [line.split()[1] for line in store.writes[0][1].splitlines()] == [ED.key_type, RSA.key_type]


@pytest.mark.parametrize("bad", [
    fingerprint(make_key("ssh-ed25519", 99)),  # a well-formed fingerprint of a key that was NOT fetched
    "SHA256:notafingerprint", "", "yes",
])
def test_confirm_is_refused_for_a_fingerprint_that_was_not_fetched(bad, capsys):
    code, store, _ = pin(["--confirm", bad])
    assert code != 0 and store.writes == [] and not known_hosts_path().exists()
    assert "does not equal any fingerprint" in capsys.readouterr().err


def test_one_unmatched_confirm_refuses_the_whole_command():
    code, store, _ = pin(["--confirm", ED.fingerprint, "--confirm", fingerprint(make_key("ssh-rsa", 50))])
    assert code != 0 and store.writes == []


def test_an_unreachable_store_still_pins_this_machine_and_writes_nothing_to_the_store(capsys):
    # The local file is written first, so a fresh Factory Host can be pinned before its backend exists (ADR 0211).
    code, store, calls = pin(["--confirm", ED.fingerprint], store=unreachable_store())
    assert code == 0 and calls["scan"] == 1 and store.writes == []
    assert known_hosts_path().read_text().splitlines() == [f"[{HOST}]:2222 {ED.key_type} {ED.key}"]
    err = capsys.readouterr().err
    assert "not reachable" in err and "on this machine only" in err and "host pin --confirm" in err


def test_a_store_that_is_not_configured_still_pins_this_machine(capsys):
    def not_configured():
        raise _store.StoreNotConfigured("the Factory Config Store needs WEB_UI_USERNAME and WEB_UI_PASSWORD")

    code = _pin_cli.main(["pin", "--confirm", ED.fingerprint], resolve_config=lambda: CONFIG, open_store=not_configured,
                         scan=lambda *a: DEFAULT_KEYS)
    assert code == 0 and known_hosts_path().exists()
    assert "needs WEB_UI_USERNAME" in capsys.readouterr().err


def test_a_failed_scan_writes_nothing(capsys):
    code, store, _ = pin([], keys=ScanError("no answer"), tty=True)
    assert code != 0 and store.writes == [] and "no answer" in capsys.readouterr().err


def test_a_store_that_refuses_the_write_keeps_the_local_pin_and_says_so(capsys):
    code, store, _ = pin(["--confirm", ED.fingerprint], store=FakeStore(fail_write=ConfigStoreError("conflict")))
    assert code == 0 and store.writes == [] and known_hosts_path().exists()
    assert "did not accept it" in capsys.readouterr().err


def test_repinning_shows_the_current_pin_and_keeps_other_hosts():
    other = known_hosts_line("other.test", "ssh-ed25519", 8)
    old = known_hosts_line(HOST, "ssh-ed25519", 77, 2222)
    code, store, _ = pin(["--confirm", ED.fingerprint], store=FakeStore(f"{other}\n{old}\n"))
    assert code == 0
    assert store.writes[0][1].splitlines() == [other, f"[{HOST}]:2222 {ED.key_type} {ED.key}"]


def test_the_current_pin_is_shown_next_to_the_fetched_keys(capsys):
    old = known_hosts_line(HOST, "ssh-ed25519", 77, 2222)
    pin([], store=FakeStore(old + "\n"))
    out = capsys.readouterr().out
    assert "Currently pinned" in out and fingerprint(make_key("ssh-ed25519", 77)) in out


def test_pinning_again_with_the_same_keys_is_a_no_op_in_the_store_but_refreshes_the_local_file(capsys):
    text = "".join(f"[{HOST}]:2222 {key.key_type} {key.key}\n" for key in DEFAULT_KEYS)
    code, store, _ = pin([], store=FakeStore(text), tty=True)
    assert code == 0 and store.writes == []
    assert known_hosts_path().read_text() == text
    assert "already has this pin" in capsys.readouterr().out


def test_scan_output_that_is_not_a_public_key_is_dropped():
    good = make_key("ssh-ed25519", 1)
    out = "\n".join([
        "# host:22 SSH-2.0-OpenSSH_9", f"h ssh-ed25519 {good}", f"h ssh-ed25519 {good}",
        "h ssh-ed25519 not-base64!!", f"h ssh-dss {good}", f"h ssh-rsa {good}", "too short",
        "h ecdsa-sha2-nistp256 AAAA",
    ])
    assert [k.key_type for k in parse_scan(out)] == ["ssh-ed25519"]


def test_scan_command_uses_the_port_and_key_types_and_rejects_option_like_hosts():
    seen = {}

    def run(cmd, **kwargs):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=f"h ssh-ed25519 {make_key()}\n", stderr="")

    assert len(scan_host_keys("h.test", 2222, 5, run=run)) == 1
    assert seen["cmd"][:3] == ["ssh-keyscan", "-p", "2222"] and "ed25519,ecdsa,rsa" in seen["cmd"] and seen["cmd"][-1] == "h.test"
    with pytest.raises(ScanError):
        scan_host_keys("-oProxyCommand=x", 22, 5, run=run)
    with pytest.raises(ScanError, match="no SSH host keys"):
        scan_host_keys("h.test", 22, 5, run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="err"))
    with pytest.raises(ScanError, match="not installed"):
        scan_host_keys("h.test", 22, 5, run=lambda cmd, **kw: (_ for _ in ()).throw(FileNotFoundError()))


@pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="ssh-keygen is not installed")
def test_fingerprint_equals_what_ssh_keygen_prints(tmp_path):
    private = tmp_path / "id"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(private)], check=True)
    pub = (tmp_path / "id.pub").read_text().split()
    printed = subprocess.run(["ssh-keygen", "-lf", str(tmp_path / "id.pub")], capture_output=True, text=True, check=True).stdout
    assert fingerprint(pub[1]) == printed.split()[1]
