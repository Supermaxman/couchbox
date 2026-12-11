"""Settings backup, migration, safe-merge restore, single-phone auth, and /backup HTTP flow."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from couchbox import phone_backup, secrets, settings
from couchbox.daemon import api, api_backup, events
from couchbox.settings import backup

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clean_backup_state(monkeypatch):
    api_backup.settings_backup_stop()
    with api_backup._backup_lock:
        api_backup._backup_offers.clear()
    phone_backup.reset_rate_limits()
    yield
    api_backup.settings_backup_stop()
    with api_backup._backup_lock:
        api_backup._backup_offers.clear()
    phone_backup.reset_rate_limits()


# ------------------------------------------------------------------ export portability & exclusions


def test_export_includes_only_portable_preferences_and_omits_hostname(box):
    settings.update(
        {
            # Portable viewer preferences
            "appearance.theme": "amber",
            "home.clock": "12h",
            "home.layout": ["youtube", "jellyfin", "twitch"],
            "home.hidden": ["nebula"],
            "home.names": {"youtube": "Tube"},
            "home.web_apps": [{"name": "News", "url": "https://news.example/home"}],
            "location.name": "Madison, Wisconsin",
            "location.lat": 43.0731,
            "location.lon": -89.4012,
            "time.timezone": "America/Chicago",
            "media.jellyfin.url": "http://192.168.1.20:8096",
            "apps.twitch.chat": "side",
            "apps.idle_minutes": 120,
            "moments.list": [
                {
                    "name": "Pet music",
                    "app": "youtube",
                    "target": "video:AAAAAAAAAAA",
                    "title": "Calm piano",
                    "volume": 40,
                    "repeat": True,
                    "dark": True,
                    "leaving": True,
                }
            ],
            # Non-portable: device identity
            "network.hostname": "livingroom",
            "network.wifi_country": "US",
            "apps.airplay.name": "Living Room TV",
            "tv.cec.name": "LivingRoom",
            "tv.cec.device": "/dev/cec0",
            "display.outputs": ["HDMI-A-1"],
            "audio.output": "HDMI-1",
            "system.swap_gb": 8,
            "system.logs_mb": 500,
            "system.fan": "normal",
            # Non-portable: access controls
            "tailscale.enabled": True,
            "tailscale.tags": "tag:tv",
            "tailscale.serve_phone_page": False,
            "ssh.enabled": True,
            "ssh.github_user": "octocat",
            "phone.enabled": True,
            "apps.airplay.enabled": False,
            "apps.airplay.pin": "1234",
            "apps.fcast.enabled": False,
            # Non-portable: updates trust
            "updates.mode": "manual",
            "updates.channel": "beta",
            "updates.window": "03:00-05:00",
            "updates.os": "all",
            "updates.source": "example/fork",
        }
    )
    secrets.put("voice.llm.api_key", "sk-never-export-this")
    secrets.put("media.seerr.api_key", "seerr-secret-999")
    phone_tok = secrets.ensure_token()

    rep = backup.export_backup_report()
    doc = rep["backup"]
    raw_text = json.dumps(doc)

    assert doc["format"] == "couchbox-settings"
    assert doc["version"] == settings.current_version()
    assert doc["couchbox"] and doc["exported_at"].endswith("Z")
    assert "hostname" not in doc
    assert "livingroom" not in rep["filename"]
    assert rep["filename"].startswith("couchbox-settings-backup-") and rep["filename"].endswith(".json")

    # Every portable key is present
    for key in (
        "appearance.theme",
        "home.clock",
        "home.layout",
        "home.hidden",
        "home.names",
        "home.web_apps",
        "location.name",
        "location.lat",
        "location.lon",
        "time.timezone",
        "media.jellyfin.url",
        "apps.twitch.chat",
        "apps.idle_minutes",
        "moments.list",
    ):
        assert key in doc["settings"], key

    # Every excluded category is absent
    for excluded_key in (
        "network.hostname",
        "network.wifi_country",
        "apps.airplay.name",
        "tv.cec.name",
        "tv.cec.device",
        "display.outputs",
        "audio.output",
        "system.swap_gb",
        "system.logs_mb",
        "system.fan",
        "tailscale.enabled",
        "tailscale.tags",
        "tailscale.serve_phone_page",
        "ssh.enabled",
        "ssh.github_user",
        "phone.enabled",
        "apps.airplay.enabled",
        "apps.airplay.pin",
        "apps.fcast.enabled",
        "updates.mode",
        "updates.channel",
        "updates.window",
        "updates.os",
        "updates.source",
    ):
        assert excluded_key not in doc["settings"], excluded_key

    # Zero secret values or device hostname leaked
    for forbidden in (
        "sk-never-export-this",
        "seerr-secret-999",
        phone_tok,
        "livingroom",
        "Living Room TV",
        "octocat",
        "1234",
        "example/fork",
    ):
        assert forbidden not in raw_text


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://alice:hunter2@192.168.1.20:8096",
        "https://user@media.example",
        "https://seerr.example/api?api_key=secret123",
        "https://media.example/watch?token=abc&lang=en",
        "https://media.example/?X-Emby-Token=emby999",
        "https://media.example/?X-Plex-Token=plex999",
        "https://media.example/img.jpg?sig=deadbeef",
        "https://media.example/app#t=phonetoken123",
        "https://media.example/app#access_token=jwtvalue",
        "https://media.example/backup#s=example",
        "https://media.example/#/watch?api_key=example",
        "https://media.example/v1?authorization=Bearer123",
    ],
)
def test_credential_bearing_urls_are_omitted_on_export_and_excluded_on_import(box, bad_url):
    assert backup.url_has_credentials(bad_url) is True
    assert backup.url_has_credentials("http://192.168.1.20:8096") is False
    assert backup.url_has_credentials("https://news.example/article?page=2&lang=en") is False

    # Export omits credential-bearing URL setting and offending web_app/moment entries
    settings.update(
        {
            "media.jellyfin.url": bad_url,
            "media.frigate.url": "http://192.168.1.20:8971",
            "home.web_apps": [
                {"name": "Safe", "url": "https://news.example/feed?page=1"},
                {"name": "Private", "url": bad_url},
            ],
            "moments.list": [
                {
                    "name": "Safe moment",
                    "app": "youtube",
                    "target": "video:AAAAAAAAAAA",
                    "title": "Safe",
                    "art": "https://i.ytimg.com/vi/AAAAAAAAAAA/hqdefault.jpg",
                },
                {"name": "Private art", "app": "youtube", "target": "video:BBBBBBBBBBB", "title": "Priv", "art": bad_url},
            ],
        }
    )
    rep = backup.export_backup_report()
    exported = rep["backup"]["settings"]
    assert "media.jellyfin.url" not in exported
    assert exported["media.frigate.url"] == "http://192.168.1.20:8971"
    assert [w["name"] for w in exported["home.web_apps"]] == ["Safe"]
    assert [m["name"] for m in exported["moments.list"]] == ["Safe moment"]
    assert rep["credential_url_omitted"] == 3
    assert bad_url not in json.dumps(rep)

    # Import excludes credential-bearing URLs cleanly without echoing URL or token
    plan = backup.plan_import(
        {
            "version": 2,
            "settings": {
                "appearance.theme": "amber",
                "media.jellyfin.url": bad_url,
                "home.web_apps": [{"name": "Private", "url": bad_url}],
                "moments.list": [{"name": "Private art", "app": "youtube", "target": "video:BBBBBBBBBBB", "art": bad_url}],
            },
        }
    )
    assert plan["can_apply"] is True
    assert list(plan["apply_values"]) == ["appearance.theme"]
    excl_keys = {e["key"] for e in plan["excluded"]}
    assert excl_keys == {"media.jellyfin.url", "home.web_apps", "moments.list"}
    assert all(e["category"] == "credential_url" for e in plan["excluded"])
    assert bad_url not in json.dumps(plan)

    # Existing private URLs and lists must not enter the before/after report,
    # even when all incoming values are safe.
    replacements = {"media.jellyfin.url": "https://media.example", "home.web_apps": [], "moments.list": []}
    plan = backup.plan_import(replacements)
    assert not plan["can_apply"]
    assert not plan["changes"] and not plan["apply_values"]
    assert {row["key"] for row in plan["excluded"]} == set(replacements)
    assert bad_url not in json.dumps(plan)


def test_dynamic_schema_supports_future_portable_and_blocks_future_parental_security(box, monkeypatch):
    sch = json.loads(json.dumps(settings.schema()))
    sch["settings"]["notifications.snooze_minutes"] = {
        "type": "int",
        "min": 5,
        "max": 240,
        "default": 30,
        "page": "apps",
        "label": "Snooze",
    }
    sch["settings"]["parental.enabled"] = {"type": "bool", "default": False, "page": "apps", "label": "Parental controls"}
    sch["settings"]["kids.pin"] = {"type": "string", "default": "", "page": "home", "label": "Kids PIN"}
    sch["settings"]["home.lock_apps"] = {"type": "bool", "default": False, "page": "home", "label": "Lock apps"}
    sch["settings"]["security.strict"] = {"type": "bool", "default": False, "page": "security", "label": "Strict security"}
    monkeypatch.setattr(settings, "schema", lambda: sch)

    settings.update(
        {
            "notifications.snooze_minutes": 45,
            "parental.enabled": True,
            "kids.pin": "9876",
            "home.lock_apps": True,
            "security.strict": True,
        }
    )
    exported = backup.export_backup()["settings"]
    assert exported == {"notifications.snooze_minutes": 45}
    assert backup.is_portable_key("home.clock", sch) is True  # "clock" must not false-match "lock"


# ------------------------------------------------------------------ v1 migration & v2 preservation


def test_v1_raw_and_legacy_exports_migrate_while_v2_hidden_youtube_stays_hidden(box, runner):
    v1_values = {
        "network.hostname": "oldbox",
        "appearance.theme": "amber",
        "home.layout": ["youtube-beta", "youtube", "jellyfin"],
        "home.names": {"youtube-beta": "Tube", "youtube": "YouTube (old)"},
        "home.hidden": ["youtube-beta"],
        "apps.disabled": ["youtube"],
    }

    # 1. Raw /etc/couchbox/settings.json v1 format
    plan_raw = backup.plan_import({"version": 1, "values": v1_values})
    assert plan_raw["can_apply"] is True
    assert plan_raw["source_version"] == 1 and plan_raw["target_version"] == 2
    assert plan_raw["apply_values"]["home.layout"] == ["youtube", "jellyfin"]
    assert plan_raw["apply_values"]["home.names"] == {"youtube": "Tube"}
    assert "home.hidden" not in plan_raw["apply_values"]  # migrated to [] which equals current default
    assert "apps.disabled" not in plan_raw["apply_values"]  # migrated to [] which equals current default
    assert "network.hostname" not in plan_raw["apply_values"]
    assert any(e["key"] == "network.hostname" and e["category"] == "device" for e in plan_raw["excluded"])
    assert {m["key"] for m in plan_raw["migrated"]} >= {"home.layout", "home.names", "home.hidden", "apps.disabled"}

    # 2. Legacy versionless export with youtube-beta
    plan_legacy_marker = backup.plan_import({"couchbox": "0.24.0", "settings": v1_values})
    assert plan_legacy_marker["source_version"] == 1
    assert plan_legacy_marker["apply_values"] == plan_raw["apply_values"]

    # 3. Legacy versionless export from pre-0.20.0 without youtube-beta
    plan_old_semver = backup.plan_import({"couchbox": "0.19.1", "settings": {"home.hidden": ["youtube"]}})
    assert plan_old_semver["source_version"] == 1
    assert "home.hidden" not in plan_old_semver["apply_values"]  # v1 -> v2 unhides when only VacuumTube was hidden

    # 4. Versionless v2 export (0.35.3) that intentionally hid YouTube MUST NOT unhide it
    plan_v2_versionless = backup.plan_import({"couchbox": "0.35.3", "settings": {"home.hidden": ["youtube"]}})
    assert plan_v2_versionless["source_version"] == 2
    assert plan_v2_versionless["migrated"] == []
    assert plan_v2_versionless["apply_values"] == {"home.hidden": ["youtube"]}
    assert backup.plan_import({"values": {"home.hidden": ["youtube"]}})["apply_values"] == {"home.hidden": ["youtube"]}

    # 5. Explicit v2 export that intentionally hid YouTube MUST NOT unhide it
    plan_v2_explicit = backup.plan_import({"format": "couchbox-settings", "version": 2, "settings": {"home.hidden": ["youtube"]}})
    assert plan_v2_explicit["apply_values"] == {"home.hidden": ["youtube"]}


def test_future_schema_version_warns_and_handles_unknown_keys(box):
    plan = backup.plan_import({"version": 99, "settings": {"appearance.theme": "sakura", "future.feature": True}})
    assert plan["can_apply"] is True
    assert plan["apply_values"] == {"appearance.theme": "sakura"}
    assert plan["unknown"] == ["future.feature"]
    assert any("newer Couchbox format" in w for w in plan["warnings"])


# ------------------------------------------------------------------ malformed, invalid, merge semantics


@pytest.mark.parametrize(
    "bad_input",
    [
        "{not json",
        "",
        b"\xff\xfe",
        ["a", "b"],
        42,
        None,
        {"settings": ["not", "a", "dict"]},
        {"values": "not-a-dict"},
        {"version": 0, "settings": {}},
        {"version": -1, "settings": {}},
        {"version": "1", "settings": {}},
        {"version": True, "settings": {}},
        {"format": "something-else", "settings": {}},
        "x" * (backup.BACKUP_MAX_BYTES + 1),
    ],
)
def test_malformed_and_oversized_inputs_raise_clean_settings_error(box, bad_input):
    with pytest.raises(settings.SettingsError):
        backup.plan_import(bad_input)


def test_multiple_invalid_values_all_reported_and_atomic_refusal(box, runner):
    settings.update({"appearance.theme": "neon", "network.hostname": "keepme"})
    payload = {
        "version": 2,
        "settings": {
            "home.clock": "24h",
            "appearance.theme": "invalid-theme",
            "apps.idle_minutes": 1.5,
            "media.jellyfin.url": "ftp://wrong-scheme",
            "old.removed": 123,
            "voice.llm.api_key": "injected-secret",
        },
        "secrets": {"phone.token": "hijack"},
    }
    plan = backup.plan_import(payload)
    assert plan["can_apply"] is False
    assert {x["key"] for x in plan["invalid"]} == {"appearance.theme", "apps.idle_minutes", "media.jellyfin.url"}
    assert plan["unknown"] == ["old.removed"]
    assert {x["key"] for x in plan["excluded"]} == {"secrets", "voice.llm.api_key"}
    assert "injected-secret" not in json.dumps(plan) and "hijack" not in json.dumps(plan)

    # Strict atomic import refuses without writing valid home.clock
    with pytest.raises(api.UserError):
        api.settings_import(payload)
    assert settings.get("home.clock") == "auto"
    assert settings.get("appearance.theme") == "neon"
    assert settings.get("network.hostname") == "keepme"


def test_malformed_v1_types_do_not_crash_migration(box):
    plan = backup.plan_import({"version": 1, "values": {"home.layout": 123, "home.names": "bad", "appearance.theme": "amber"}})
    assert plan["can_apply"] is False
    assert {x["key"] for x in plan["invalid"]} == {"home.layout", "home.names"}


def test_invalid_nested_and_numeric_values_are_reported_together(box):
    plan = backup.plan_import({"home.web_apps": [{"id": 42, "name": "News", "url": "https://news.example"}], "location.lat": "NaN"})
    assert not plan["can_apply"]
    assert {row["key"] for row in plan["invalid"]} == {"home.web_apps", "location.lat"}


def test_safe_merge_preserves_unrelated_settings_and_side_effect_warnings(box, runner):
    settings.update({"network.hostname": "mybox", "voice.notes": "Keep my notes", "updates.channel": "beta"})
    plan = backup.plan_import({"version": 2, "settings": {"appearance.theme": "amber", "display.mode": "1280x720@60"}})
    assert plan["can_apply"] is True
    assert any("home screen" in w for w in plan["warnings"])
    assert any("display resolution" in w for w in plan["warnings"])

    res = api.settings_import({"version": 2, "settings": {"appearance.theme": "amber", "home.clock": "24h"}})
    assert res["changed"] == {"appearance.theme": "amber", "home.clock": "24h"}
    # Unrelated portable and non-portable settings preserved
    assert settings.get("network.hostname") == "mybox"
    assert settings.get("voice.notes") == "Keep my notes"
    assert settings.get("updates.channel") == "beta"


# ------------------------------------------------------------------ daemon transfer session & auth


def test_daemon_backup_session_single_phone_claim_and_tv_confirmation(box, runner, monkeypatch):
    seen: list[tuple[str, Any]] = []
    monkeypatch.setattr(events, "publish", lambda topic, data=None: seen.append((topic, data)))

    # Closed by default
    assert api_backup.settings_backup_status()["open"] is False
    assert api_backup.settings_backup_claim(code="AAAA-AAAA")["code"] == 403
    assert api_backup.settings_backup_export(token="any")["code"] == 403
    assert api_backup.settings_backup_preview(token="any", payload="{}")["code"] == 403
    assert api_backup.settings_backup_offer(token="any", payload="{}")["code"] == 403

    # Requires phone.enabled
    settings.update({"phone.enabled": False})
    with pytest.raises(api.UserError, match="Phone remote"):
        api_backup.settings_backup_start()
    settings.update({"phone.enabled": True, "network.hostname": "livingroom", "appearance.theme": "graphite"})

    st = api_backup.settings_backup_start()
    assert st["url"] == "http://livingroom.local:8791/backup"
    assert "#s=" in st["qr_url"]
    assert "#s=" not in st["url"]
    secret = st["qr_url"].split("#s=", 1)[1]
    assert len(secret) >= 24 and len(st["code"]) == 9

    # Before claim, export/preview/offer fail with 401
    assert api_backup.settings_backup_export(token="wrong")["code"] == 401
    assert api_backup.settings_backup_preview(token="wrong", payload="{}")["code"] == 401

    # Wrong code rejected with bad_code=True
    wrong = api_backup.settings_backup_claim(code="AAAA-AAAA")
    assert wrong["code"] == 403 and wrong["bad_code"] is True

    # First phone claims via QR secret
    claimed = api_backup.settings_backup_claim(secret=secret, sender="192.168.1.50", device="iPhone")
    assert claimed["code"] == 200 and claimed["ok"] is True and len(claimed["token"]) >= 24
    tok1 = claimed["token"]
    assert seen[-1] == ("settings.backup_claimed", {"session": st["session"], "device": "iPhone"})

    # Second phone cannot hijack via secret OR code (409)
    assert api_backup.settings_backup_claim(secret=secret, sender="192.168.1.99")["code"] == 409
    assert api_backup.settings_backup_claim(code=st["code"], sender="192.168.1.99")["code"] == 409

    # Wrong token cannot export/preview/offer
    assert api_backup.settings_backup_export(token="other-token")["code"] == 401
    assert api_backup.settings_backup_offer(token="other-token", payload='{"appearance.theme":"amber"}')["code"] == 401

    # Authorized phone previews and offers a restore — nothing written yet!
    payload = json.dumps(
        {"version": 1, "values": {"appearance.theme": "amber", "home.layout": ["youtube-beta", "jellyfin"], "network.hostname": "hijack"}}
    )
    prev = api_backup.settings_backup_preview(token=tok1, payload=payload)
    assert prev["code"] == 200 and prev["can_apply"] is True
    assert [c["key"] for c in prev["changes"]] == ["appearance.theme", "home.layout"]

    offered = api_backup.settings_backup_offer(token=tok1, payload=payload, sender="192.168.1.50")
    assert offered["code"] == 202 and offered["ok"] is True
    oid = offered["offer_id"]
    assert settings.get("appearance.theme") == "graphite"  # NOT applied before TV OK!
    assert seen[-1][0] == "settings.backup_offer" and seen[-1][1]["offer_id"] == oid

    # Second concurrent offer while pending is blocked (409)
    assert api_backup.settings_backup_offer(token=tok1, payload=payload)["code"] == 409

    # TV declines: nothing changes, session closes, token invalidated
    dec = api_backup.settings_backup_decide(accept=False, session=st["session"], offer_id=oid)
    assert dec["accepted"] is False and settings.get("appearance.theme") == "graphite"
    assert api_backup.settings_backup_status(token=tok1, offer_id=oid)["offer"]["status"] == "declined"
    assert api_backup.settings_backup_status(token="wrong-token", offer_id=oid)["offer"] is None
    assert api_backup.settings_backup_export(token=tok1)["code"] == 403

    # New session: claim via typed 8-char code (lowercase, no dash), offer, and accept on TV
    st2 = api_backup.settings_backup_start()
    c2 = api_backup.settings_backup_claim(code=st2["code"].lower().replace("-", " "), device="Mac browser")
    assert c2["code"] == 200
    tok2 = c2["token"]
    off2 = api_backup.settings_backup_offer(token=tok2, payload=payload)
    assert off2["code"] == 202
    acc = api_backup.settings_backup_decide(accept=True, session=st2["session"], offer_id=off2["offer_id"])
    assert acc["accepted"] is True and acc["applied_count"] == 2
    assert settings.get("appearance.theme") == "amber"
    assert settings.get("home.layout") == ["youtube", "jellyfin"]
    assert settings.get("network.hostname") == "livingroom"  # device identity preserved!
    assert api_backup.settings_backup_status(token=tok2, offer_id=off2["offer_id"])["offer"]["status"] == "applied"
    assert api_backup.settings_backup_export(token=tok2)["code"] == 403  # immediately invalidated!


def test_timeout_and_stop_invalidate_session_and_token(box, runner, monkeypatch):
    seen: list[tuple[str, Any]] = []
    monkeypatch.setattr(events, "publish", lambda topic, data=None: seen.append((topic, data)))

    st = api_backup.settings_backup_start()
    tok = api_backup.settings_backup_claim(code=st["code"])["token"]
    api_backup._expire_backup_wait(st["session"])
    assert api_backup.settings_backup_export(token=tok)["code"] == 403
    assert seen[-1] == ("settings.backup_closed", {"session": st["session"], "reason": "timeout"})

    st2 = api_backup.settings_backup_start()
    tok2 = api_backup.settings_backup_claim(code=st2["code"])["token"]
    api_backup.settings_backup_stop(st2["session"])
    assert api_backup.settings_backup_export(token=tok2)["code"] == 403


def test_confirmation_preserves_values_changed_after_the_offer(box, runner):
    session = api_backup.settings_backup_start()
    token = api_backup.settings_backup_claim(code=session["code"])["token"]
    original_theme = settings.get("appearance.theme")
    payload = json.dumps({"media.jellyfin.url": "https://media.example", "appearance.theme": "amber"})
    offer = api_backup.settings_backup_offer(token=token, payload=payload)
    local = "https://media.example/?key=sample"
    settings.update({"media.jellyfin.url": local})
    with pytest.raises(api.UserError, match="since the preview"):
        api_backup.settings_backup_decide(True, session=session["session"], offer_id=offer["offer_id"])
    outcome = api_backup.settings_backup_status(token=token, offer_id=offer["offer_id"])
    assert outcome["offer"]["status"] == "failed" and local not in json.dumps(outcome)
    assert settings.get("appearance.theme") == original_theme
    assert settings.get("media.jellyfin.url") == local


def test_backup_status_reports_applying_while_apply_runs(box, runner, monkeypatch):
    from couchbox.daemon import apply as daemon_apply

    st = api_backup.settings_backup_start()
    tok = api_backup.settings_backup_claim(code=st["code"])["token"]
    off = api_backup.settings_backup_offer(token=tok, payload='{"appearance.theme":"amber"}')
    oid = off["offer_id"]
    seen_during_apply: list[dict[str, Any]] = []
    real_apply = daemon_apply.apply

    def slow_apply(changed, cur):
        seen_during_apply.append(api_backup.settings_backup_status(token=tok, offer_id=oid))
        return real_apply(changed, cur)

    monkeypatch.setattr(daemon_apply, "apply", slow_apply)
    res = api_backup.settings_backup_decide(accept=True, session=st["session"], offer_id=oid)
    assert res["accepted"] is True
    assert len(seen_during_apply) == 1
    assert seen_during_apply[0]["authorized"] is False
    assert seen_during_apply[0]["offer"]["status"] == "applying"
    assert api_backup.settings_backup_status(token=tok, offer_id=oid)["offer"]["status"] == "applied"


# ------------------------------------------------------------------ phone HTTP server (/backup)


@pytest.fixture
def phone_server(box, runner, monkeypatch):
    pytest.importorskip("evdev")
    loader = importlib.machinery.SourceFileLoader("phone_mod_backup", str(REPO / "bin/couchbox-phone"))
    spec = importlib.util.spec_from_loader("phone_mod_backup", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    def local_daemon(method_name: str, **params: Any) -> Any:
        return api.METHODS[method_name].fn(**params)

    monkeypatch.setattr(mod, "call_daemon", local_daemon)
    srv = mod.Server(("::1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield mod, f"http://[::1]:{srv.server_address[1]}"
    srv.shutdown()


def http_req(url: str, *, method: str = "GET", data: bytes | None = None, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers.items()), r.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


def test_http_backup_security_and_end_to_end_flow(phone_server, runner):
    _, base = phone_server
    host = base.removeprefix("http://")
    origin = f"http://{host}"

    # 1. GET /backup HTML has no embedded secrets and no localStorage usage
    code, _, body = http_req(base + "/backup")
    html_text = body.decode()
    assert code == 200 and "Settings backup" in html_text
    assert "localStorage" not in html_text and "sessionStorage" not in html_text

    # 2. TV opens session
    settings.update({"network.hostname": "livingroom", "appearance.theme": "neon", "home.clock": "24h"})
    secrets.put("voice.llm.api_key", "sk-top-secret-value")
    st = api_backup.settings_backup_start()
    secret = st["qr_url"].split("#s=", 1)[1]

    # 3. Unauthorized LAN device cannot export, preview, or offer even while TV window is open!
    assert http_req(base + "/backup/export")[0] == 401
    assert http_req(base + "/backup/export", headers={"X-Couchbox-Backup-Token": "fake"})[0] == 401
    assert http_req(base + "/backup/preview", method="POST", data=b"{}", headers={"Origin": origin})[0] == 401
    assert http_req(base + "/backup/offer", method="POST", data=b"{}", headers={"Origin": origin})[0] == 401

    # 4. Cross-origin POSTs are rejected (403)
    assert (
        http_req(
            base + "/backup/claim",
            method="POST",
            data=json.dumps({"secret": secret}).encode(),
            headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
        )[0]
        == 403
    )

    # 5. Phone 1 claims session via secret; Phone 2 gets 409
    c1, _, b1 = http_req(
        base + "/backup/claim",
        method="POST",
        data=json.dumps({"secret": secret}).encode(),
        headers={"Content-Type": "application/json", "Origin": origin, "User-Agent": "Mozilla/5.0 (iPhone)"},
    )
    assert c1 == 200
    tok = json.loads(b1)["token"]
    c2, _, _ = http_req(
        base + "/backup/claim",
        method="POST",
        data=json.dumps({"code": st["code"]}).encode(),
        headers={"Content-Type": "application/json", "Origin": origin},
    )
    assert c2 == 409

    # 6. Authorized Phone 1 downloads portable export
    ce, hdrs, be = http_req(base + "/backup/export", headers={"X-Couchbox-Backup-Token": tok})
    assert ce == 200
    disp = hdrs.get("Content-Disposition", "")
    assert "attachment;" in disp and "couchbox-settings-backup-" in disp and "livingroom" not in disp
    exported = json.loads(be)
    assert exported["format"] == "couchbox-settings" and exported["version"] == 2
    assert exported["settings"] == {"appearance.theme": "neon", "home.clock": "24h"}
    assert "sk-top-secret-value" not in be.decode() and "livingroom" not in be.decode()

    # 7. Oversized upload refused with 413
    assert (
        http_req(
            base + "/backup/preview",
            method="POST",
            data=b"{" + b" " * (phone_backup.BACKUP_BODY + 10),
            headers={"Content-Type": "application/json", "Origin": origin, "X-Couchbox-Backup-Token": tok},
        )[0]
        == 413
    )

    # 8. Authorized Phone 1 previews and offers restore, TV confirms
    restore_doc = json.dumps(
        {"version": 2, "settings": {"appearance.theme": "sakura", "apps.twitch.chat": "side", "network.hostname": "other"}}
    ).encode()
    cp, _, bp = http_req(
        base + "/backup/preview",
        method="POST",
        data=restore_doc,
        headers={"Content-Type": "application/json", "Origin": origin, "X-Couchbox-Backup-Token": tok},
    )
    assert cp == 200 and json.loads(bp)["can_apply"] is True

    co, _, bo = http_req(
        base + "/backup/offer",
        method="POST",
        data=restore_doc,
        headers={"Content-Type": "application/json", "Origin": origin, "X-Couchbox-Backup-Token": tok},
    )
    assert co == 202
    oid = json.loads(bo)["offer_id"]
    assert settings.get("appearance.theme") == "neon"  # unchanged until TV OK!

    api_backup.settings_backup_decide(accept=True, session=st["session"], offer_id=oid)
    assert settings.get("appearance.theme") == "sakura"
    assert settings.get("apps.twitch.chat") == "side"
    assert settings.get("home.clock") == "24h"  # unrelated portable setting preserved!
    assert settings.get("network.hostname") == "livingroom"  # device identity preserved!

    # Phone 1 polls terminal status; export now denied (session ended)
    cs, _, bs = http_req(base + f"/backup/status?id={oid}", headers={"X-Couchbox-Backup-Token": tok})
    assert cs == 200 and json.loads(bs)["offer"]["status"] == "applied"
    assert http_req(base + "/backup/export", headers={"X-Couchbox-Backup-Token": tok})[0] == 403


def test_http_claim_wrong_codes_and_backup_calls_are_rate_limited(phone_server):
    _, base = phone_server
    origin = f"http://{base.removeprefix('http://')}"
    st = api_backup.settings_backup_start()

    # Wrong codes rate-limited to 5/min
    for _ in range(phone_backup.CLAIM_FAIL_LIMIT):
        assert (
            http_req(
                base + "/backup/claim",
                method="POST",
                data=json.dumps({"code": "AAAA-AAAA"}).encode(),
                headers={"Content-Type": "application/json", "Origin": origin},
            )[0]
            == 403
        )
    assert (
        http_req(
            base + "/backup/claim",
            method="POST",
            data=json.dumps({"code": st["code"]}).encode(),
            headers={"Content-Type": "application/json", "Origin": origin},
        )[0]
        == 429
    )

    # Reset claim fails, claim, then verify BACKUP_LIMIT/min on export
    phone_backup.reset_rate_limits()
    tok = json.loads(
        http_req(
            base + "/backup/claim",
            method="POST",
            data=json.dumps({"code": st["code"]}).encode(),
            headers={"Content-Type": "application/json", "Origin": origin},
        )[2]
    )["token"]
    for _ in range(phone_backup.BACKUP_LIMIT):
        assert http_req(base + "/backup/export", headers={"X-Couchbox-Backup-Token": tok})[0] == 200
    assert http_req(base + "/backup/export", headers={"X-Couchbox-Backup-Token": tok})[0] == 429
