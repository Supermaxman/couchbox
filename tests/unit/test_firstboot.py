import importlib.machinery
import importlib.util
import json
import tomllib
from pathlib import Path

import pytest

from couchbox import paths, secrets, settings

REPO = Path(__file__).resolve().parents[2]


def load():
    loader = importlib.machinery.SourceFileLoader("firstboot", str(REPO / "bin/couchbox-firstboot"))
    spec = importlib.util.spec_from_loader("firstboot", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


PRESEED = """
hostname = "livingroom"
timezone = "Europe/Berlin"
[wifi]
ssid = "Home Net"
password = "test-fake-wifi-pw"
country = "DE"
[location]
name = "Berlin"
[updates]
mode = "manual"
[media]
jellyfin_url = "http://192.168.1.20:8096"
[voice]
mode = "dictation"
stt_url = "http://192.168.1.20:8000/v1"
llm_api_key = "test-fake-llm-key"
[ssh]
keys = ["ssh-mldsa44-ed25519 AAAAE3NzaC1tbGRzYTQ0 me@laptop"]
[tailscale]
auth_key = "test-fake-ts-key"
[skip]
wizard = true
"""


def test_apply_preseed(box, runner, monkeypatch):
    from couchbox.daemon import api

    monkeypatch.setattr(api, "_authorized_keys", lambda: box / "home/admin/.ssh/authorized_keys")
    fb = load()
    pending = fb.apply_preseed(tomllib.loads(PRESEED))
    s = settings.load()
    assert s["network.hostname"] == "livingroom" and s["time.timezone"] == "Europe/Berlin"
    assert s["updates.mode"] == "manual" and s["media.jellyfin.url"] == "http://192.168.1.20:8096"
    assert s["voice.mode"] == "dictation" and s["voice.stt.url"] == "http://192.168.1.20:8000/v1"
    assert s["ssh.enabled"] and s["tailscale.enabled"] and s["network.wifi_country"] == "DE"
    assert secrets.get("voice.llm.api_key") == "test-fake-llm-key"
    assert secrets.get("tailscale.auth_key") == "test-fake-ts-key"
    kf = box / "etc/NetworkManager/system-connections/couchbox-Home_Net.nmconnection"
    assert "ssid=Home Net" in kf.read_text() and "psk=test-fake-wifi-pw" in kf.read_text()
    assert {j["job"] for j in pending} == {"geocode", "tailscale_up"}
    assert json.loads((paths.state() / "state/setup.json").read_text())["done"] is True
    # the host name, time zone and Wi-Fi country take effect at once (nothing else applies them)
    assert runner.ran("hostnamectl", "set-hostname", "livingroom")
    assert runner.ran("timedatectl", "set-timezone", "Europe/Berlin")
    assert runner.ran("iw", "reg", "set", "DE")


def test_bad_values_dont_lose_the_rest(box, runner):
    fb = load()
    fb.apply_preseed({"hostname": "Not Valid!", "timezone": "Asia/Tokyo"})
    assert settings.get("time.timezone") == "Asia/Tokyo" and settings.get("network.hostname") == "couchbox"
    assert runner.ran("timedatectl", "set-timezone", "Asia/Tokyo") and not runner.ran("hostnamectl")


def test_scrub_erases_only_secrets():
    fb = load()
    out = fb.scrub(PRESEED)
    assert "test-fake" not in out
    assert 'ssid = "Home Net"' in out and 'hostname = "livingroom"' in out
    assert tomllib.loads(out)["wifi"]["password"] == ""


def test_main_runs_once(box, runner):
    fb = load()
    boot = box / "boot/firmware"
    boot.mkdir(parents=True)
    (boot / "couchbox.toml").write_text(PRESEED)
    assert fb.main() == 0
    assert (paths.state() / "state/firstboot.done").exists()
    assert "test-fake-wifi-pw" not in (boot / "couchbox.toml").read_text()


def test_preseed_ssh_keys_are_post_quantum_only(box, runner, monkeypatch):
    """GitHub can't hold post-quantum keys: a github_user or an Ed25519 key leaves SSH off."""
    from couchbox.daemon import api

    ak = box / "home/admin/.ssh/authorized_keys"
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    fb = load()
    fb.apply_preseed(tomllib.loads('[ssh]\ngithub_user = "someone"\nkeys = ["ssh-ed25519 AAAAC3Nz old@laptop"]\n'))
    assert not settings.load()["ssh.enabled"] and not ak.exists()
    fb.apply_preseed(tomllib.loads('[ssh]\nkeys = "ssh-mldsa44-ed25519 AAAAE3Nz new@laptop"\n'))
    assert settings.load()["ssh.enabled"] and ak.read_text() == "ssh-mldsa44-ed25519 AAAAE3Nz new@laptop\n"
    with pytest.raises(api.UserError, match="post-quantum"):
        api.add_ssh_keys(["ssh-rsa AAAAB3Nz old"])
    assert api.add_ssh_keys(["ssh-mldsa44-ed25519 AAAAE3Nz new@laptop"]) == 0  # already there


def test_adding_a_post_quantum_key_says_older_keys_stopped(box, runner, monkeypatch):
    """The box moves to post-quantum only when its first post-quantum key arrives: the TV says so,
    and the Keys row counts only keys that still work."""
    from couchbox.daemon import api

    ak = box / "home/admin/.ssh/authorized_keys"
    ak.parent.mkdir(parents=True)
    ak.write_text("ssh-ed25519 AAAAC3Nz old@laptop\n")
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    conf = box / api.SSHD_CONF.lstrip("/")
    conf.parent.mkdir(parents=True)
    conf.write_text("KexAlgorithms mlkem768x25519-sha256\n")
    add = api.add_ssh_keys

    def add_and_move_over(keys):  # what couchbox-sshd-config does on a box
        n = add(keys)
        conf.write_text("PubkeyAcceptedAlgorithms ssh-mldsa44-ed25519\n")
        return n

    monkeypatch.setattr(api, "add_ssh_keys", add_and_move_over)
    assert api.ssh_status()["older_off"] == 0
    r = api.ssh_add_key("ssh-mldsa44-ed25519 AAAAE3Nz new@laptop")
    assert r["older_off"] == 1 and "Older keys no longer work" in r["note"]
    r = api.ssh_add_key("ssh-mldsa44-ed25519 AAAAE3Nzb other@phone")
    assert r["note"] == "Key added."
