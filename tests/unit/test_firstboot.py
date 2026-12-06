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
    """Older keys leave SSH off; post-quantum keys turn it on; github_user queues a gist lookup."""
    from couchbox.daemon import api

    ak = box / "home/admin/.ssh/authorized_keys"
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    fb = load()
    pending = fb.apply_preseed(tomllib.loads('[ssh]\ngithub_user = "@octocat"\nkeys = ["ssh-ed25519 AAAAC3Nz old@laptop"]\n'))
    assert not settings.load()["ssh.enabled"] and not ak.exists()
    assert pending == [{"job": "ssh_github", "user": "octocat"}]
    fb.apply_preseed(tomllib.loads('[ssh]\nkeys = "ssh-mldsa44-ed25519 AAAAE3Nz new@laptop"\n'))
    assert settings.load()["ssh.enabled"] and ak.read_text() == "ssh-mldsa44-ed25519 AAAAE3Nz new@laptop\n"
    assert runner.ran("systemctl", "enable", "ssh.service")
    assert runner.ran("systemctl", "start", "--no-block", "ssh.service")
    with pytest.raises(api.UserError, match="post-quantum"):
        api.add_ssh_keys(["ssh-rsa AAAAB3Nz old"])
    assert api.add_ssh_keys(["ssh-mldsa44-ed25519 AAAAE3Nz new@laptop"]) == 0  # already there
    assert api.add_ssh_keys(["ssh-mldsa44-ed25519 AAAAE3Nz renamed@laptop"]) == 0  # same blob


def test_imager_userdata_imports_only_post_quantum_keys(box, runner, monkeypatch):
    """cloud-init drops ssh-mldsa44-ed25519 from Imager's user-data, so firstboot reads it directly."""
    from couchbox.daemon import api

    ak = box / "home/admin/.ssh/authorized_keys"
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    boot = box / "boot/firmware"
    boot.mkdir(parents=True)
    (boot / "user-data").write_text(
        "#cloud-config\n"
        "ssh_authorized_keys:\n"
        '  - "ssh-mldsa44-ed25519 AAAAE3NzaC10b3A= top@desktop"\n'
        "users:\n"
        "  - default\n"
        "  - name: pi\n"
        "    ssh_authorized_keys:\n"
        '      - "ssh-ed25519 AAAAC3NzaC1vbGQ= old@laptop"\n'
        '      - "ssh-mldsa44-ed25519 AAAAE3NzaC11c2Vy sam@laptop"\n'
        '      - "ssh-mldsa44-ed25519 AAAAE3NzaC10b3A= top@desktop"\n'
    )
    fb = load()
    assert fb.main() == 0  # works even with no couchbox.toml
    assert settings.load()["ssh.enabled"] is True
    assert runner.ran("systemctl", "enable", "ssh.service")
    assert ak.read_text().splitlines() == [
        "ssh-mldsa44-ed25519 AAAAE3NzaC10b3A= top@desktop",
        "ssh-mldsa44-ed25519 AAAAE3NzaC11c2Vy sam@laptop",
    ]


def test_imager_userdata_ignores_missing_comments_and_non_dict(box, runner, monkeypatch):
    from couchbox.daemon import api

    ak = box / "home/admin/.ssh/authorized_keys"
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    boot = box / "boot/firmware"
    boot.mkdir(parents=True)
    fb = load()
    # plain shell script instead of #cloud-config
    (boot / "user-data").write_text("#!/bin/sh\necho ssh-mldsa44-ed25519 AAAAE3Nz\n")
    assert fb.apply_imager_ssh() == 0 and not settings.load()["ssh.enabled"]
    # only an older key
    (boot / "user-data").write_text('#cloud-config\nusers:\n  - name: pi\n    ssh_authorized_keys:\n      - "ssh-ed25519 AAAAC3Nz old"\n')
    assert fb.apply_imager_ssh() == 0 and not ak.exists() and not settings.load()["ssh.enabled"]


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


def test_github_gist_import(box, runner, monkeypatch):
    from couchbox.daemon import api

    ak = box / "home/admin/.ssh/authorized_keys"
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    raw = "https://gist.githubusercontent.com/sam/123/raw/couchbox.keys"
    responses = {
        f"{api.GITHUB_API}/users/sam/gists?per_page=100&page=1": json.dumps(
            [{"files": {"notes.txt": {"raw_url": "https://gist.githubusercontent.com/sam/1/raw/notes.txt"}}}] * 100
        ).encode(),
        f"{api.GITHUB_API}/users/sam/gists?per_page=100&page=2": json.dumps([{"files": {"couchbox.keys": {"raw_url": raw}}}]).encode(),
        raw: (
            b"# my tv keys\n"
            b"ssh-ed25519 AAAAC3NzaC1vbGQ= old@laptop\n"
            b"ssh-mldsa44-ed25519 AAAAE3NzaC1vbmU= sam@laptop\n"
            b"ssh-mldsa44-ed25519 AAAAE3NzaC10d28= sam@desktop\n"
        ),
    }

    def fake_get(url, max_bytes=1024 * 1024):
        if url not in responses:
            raise FileNotFoundError(url)
        return responses[url]

    monkeypatch.setattr(api, "_github_get", fake_get)
    r = api.ssh_import_github("@sam")
    assert r["added"] == 2 and r["skipped"] == 1
    assert "2 keys added." in r["note"] and "1 older skipped." in r["note"]
    assert settings.get("ssh.github_user") == "sam"
    # importing again reports already present
    r2 = api.ssh_import_github("sam")
    assert r2["added"] == 0 and "already there" in r2["note"]
    # unknown user
    with pytest.raises(api.UserError, match="wasn't found"):
        api.ssh_import_github("nobody")
    # user with no couchbox.keys gist
    responses[f"{api.GITHUB_API}/users/nogist/gists?per_page=100&page=1"] = b"[]"
    with pytest.raises(api.UserError, match="couchbox.keys"):
        api.ssh_import_github("nogist")
    # user whose gist has only older keys
    old_raw = "https://gist.githubusercontent.com/olduser/1/raw/couchbox.keys"
    responses[f"{api.GITHUB_API}/users/olduser/gists?per_page=100&page=1"] = json.dumps(
        [{"files": {"couchbox.keys": {"raw_url": old_raw}}}]
    ).encode()
    responses[old_raw] = b"ssh-ed25519 AAAAC3NzaC1vbGQ= old@laptop\n"
    with pytest.raises(api.UserError, match="no post-quantum keys"):
        api.ssh_import_github("olduser")
    # rejects unexpected raw_url host
    responses[f"{api.GITHUB_API}/users/evil/gists?per_page=100&page=1"] = json.dumps(
        [{"files": {"couchbox.keys": {"raw_url": "https://evil.example/couchbox.keys"}}}]
    ).encode()
    with pytest.raises(api.UserError, match="unexpected gist address"):
        api.ssh_import_github("evil")


def test_ssh_receive_flow_and_errors(box, runner, monkeypatch):
    import base64
    import hashlib

    from couchbox.daemon import api, events

    ak = box / "home/admin/.ssh/authorized_keys"
    monkeypatch.setattr(api, "_authorized_keys", lambda: ak)
    seen = []
    monkeypatch.setattr(events, "publish", lambda topic, data=None: seen.append((topic, data)))
    api.ssh_receive_stop()

    blob = base64.b64encode(b"\x00\x00\x00\x13ssh-mldsa44-ed25519demo-key-bytes").decode()
    want_fp = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(blob)).digest()).rstrip(b"=").decode()
    pq_line = f"ssh-mldsa44-ed25519 {blob} sam@laptop"

    # closed by default
    assert api.ssh_receive_offer(pq_line)["code"] == 403
    assert api.ssh_receive_status()["open"] is False

    # requires phone.enabled
    settings.update({"phone.enabled": False})
    with pytest.raises(api.UserError, match="Phone remote"):
        api.ssh_receive_start()
    settings.update({"phone.enabled": True, "network.hostname": "livingroom"})

    st = api.ssh_receive_start()
    assert st["url"] == "http://livingroom.local:8791/key"
    assert "@$HOME/.ssh/id_mldsa44_ed25519.pub" in st["command"]

    # older key notifies both sender and TV, keeps window open
    bad = api.ssh_receive_offer("ssh-ed25519 AAAAC3NzaC1vbGQ= old@laptop")
    assert bad["code"] == 400 and "post-quantum" in bad["message"]
    assert seen[-1][0] == "ssh.key_error" and "post-quantum" in seen[-1][1]["message"]
    assert api.ssh_receive_status()["open"] is True

    # private key warning
    priv = api.ssh_receive_offer("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n")
    assert priv["code"] == 400 and "private key" in priv["message"]

    # multiple keys refused
    multi = api.ssh_receive_offer(f"{pq_line}\n{pq_line}\n")
    assert multi["code"] == 400 and "one public key" in multi["message"]

    # invalid base64 refused
    assert api.ssh_receive_offer("ssh-mldsa44-ed25519 not!base64")["code"] == 400

    # valid offer emits event and waits for TV confirmation (not written yet!)
    offered = api.ssh_receive_offer(pq_line + "\n", sender="192.168.1.50")
    assert offered["code"] == 202 and offered["ok"] is True
    assert offered["fingerprint"] == want_fp and offered["comment"] == "sam@laptop"
    assert not ak.exists()
    assert seen[-1] == (
        "ssh.key_offer",
        {
            "session": st["session"],
            "offer_id": offered["offer_id"],
            "comment": "sam@laptop",
            "fingerprint": want_fp,
            "will_disable_older": False,
        },
    )
    # second offer while pending is rejected so keys can't be swapped under OK
    assert api.ssh_receive_offer(pq_line)["code"] == 409

    # declining closes the window and records declined status
    dec = api.ssh_receive_decide(accept=False, session=st["session"], offer_id=offered["offer_id"])
    assert dec["accepted"] is False and not ak.exists()
    assert api.ssh_receive_status(offered["offer_id"])["offer"]["status"] == "declined"
    assert api.ssh_receive_status()["open"] is False

    # accepting writes the key and closes the window
    st2 = api.ssh_receive_start()
    off2 = api.ssh_receive_offer(pq_line)
    acc = api.ssh_receive_decide(accept=True, session=st2["session"], offer_id=off2["offer_id"])
    assert acc["accepted"] is True and acc["added"] == 1 and acc["note"] == "Key added."
    assert ak.read_text().strip() == pq_line
    assert api.ssh_receive_status(off2["offer_id"])["offer"]["status"] == "added"

    # re-offering the same key is rejected as already there (409)
    st3 = api.ssh_receive_start()
    dup = api.ssh_receive_offer(f"ssh-mldsa44-ed25519 {blob} other@laptop")
    assert dup["code"] == 409 and "already there" in dup["message"]
    api.ssh_receive_stop(st3["session"])
