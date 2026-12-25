"""Casting from the phone app: the Lounge's streamed answers taken apart, the phone's commands
read, the TV's replies put together, and DIAL's documents. Made-up data in YouTube's shapes."""

import importlib.machinery
import importlib.util
import json
import logging
import stat
import time
from pathlib import Path

import pytest
import requests

from couchbox.services import ytcast as C

ROOT = Path(__file__).resolve().parents[2]


def chunk(arr):
    body = json.dumps(arr)
    return f"{len(body)}\n{body}"


def test_the_bind_stream():
    first = [[0, ["c", "SID123", "", 8]], [1, ["S", "gsess"]], [2, ["loungeStatus", {"devices": "[]"}]]]
    second = [
        [3, ["setPlaylist", {"videoId": "vid00000001", "currentTime": "42.5", "videoIds": "vid00000000,vid00000001", "currentIndex": "1"}]]
    ]
    text = chunk(first) + "\n" + chunk(second)
    assert [e[0] for e in C.parse_chunks(text)] == [0, 1, 2, 3]
    # a chunk cut off mid-way stays for the next read
    entries, rest = C.split_chunks(text[:-5])
    assert [e[0] for e in entries] == [0, 1, 2] and rest.strip().startswith(str(len(json.dumps(second))))
    assert C.command(second[0]) == (3, "setPlaylist", second[0][1][1])
    assert C.command([4, ["noop"]]) == (4, "noop", {})


def test_the_session_and_commands_reach_their_handler():
    lounge = C.Lounge("Test TV", screen_id="s", device_id="d")
    lounge.token, lounge.token_expires = "t", 1e12
    got = []
    lounge.on_command = lambda n, a: got.append(n)
    lounge._handle(C.parse_chunks(chunk([[0, ["c", "SID1", "", 8]], [1, ["S", "gs1"]], [2, ["play"]], [3, ["noop"]]])))
    assert (lounge.sid, lounge.gsession, lounge.aid) == ("SID1", "gs1", 3)
    assert got == ["play"]
    p = lounge._params(RID="rpc")
    assert p["SID"] == "SID1" and p["gsessionid"] == "gs1" and p["AID"] == "3" and p["device"] == "LOUNGE_SCREEN"


def test_playlists():
    p = C.playlist({"videoIds": "a1,b2,c3", "currentIndex": "2", "currentTime": "10"})
    assert p == {"videoId": "c3", "start": 10.0, "videoIds": ["a1", "b2", "c3"], "index": 2, "listId": ""}
    p = C.playlist({"videoId": "zz", "listId": "RDzz"})
    assert p["videoIds"] == ["zz"] and p["index"] == 0 and p["listId"] == "RDzz"


def test_what_the_tv_says():
    form = C.outgoing([("nowPlaying", {"videoId": "a1", "currentTime": 3.5}), ("onVolumeChanged", {"volume": 40})], ofs=7)
    assert form == {
        "count": "2",
        "ofs": "7",
        "req0__sc": "nowPlaying",
        "req0_videoId": "a1",
        "req0_currentTime": "3.5",
        "req1__sc": "onVolumeChanged",
        "req1_volume": "40",
    }


def test_dial_documents():
    assert "<friendlyName>Couchbox YouTube (beta)</friendlyName>" in C.device_xml("Couchbox YouTube (beta)", "u-1")
    app = C.app_xml(True, "screen&1")
    assert "<state>running</state>" in app and "screen&amp;1" in app and 'rel="run"' in app
    assert "<state>stopped</state>" in C.app_xml(False, "x")
    reply = C.ssdp_reply("http://192.0.2.5:56789/dd.xml", "u-1").decode()
    assert reply.startswith("HTTP/1.1 200 OK") and "LOCATION: http://192.0.2.5:56789/dd.xml" in reply and C.DIAL_ST in reply


def test_phones_list_the_tv_under_its_name(box):
    from couchbox import settings

    assert C.cast_name() == "Couchbox"
    settings.update({"network.hostname": "living-room"})
    assert C.cast_name() == "living-room"
    settings.update({"media.youtube.client": "vacuumtube"})
    (box / "var/lib/flatpak/app/rocks.shy.VacuumTube").mkdir(parents=True)
    assert C.cast_name() == "living-room (Couchbox YouTube)"  # beside VacuumTube's own


class YouTube:
    """The Lounge as YouTube answers it since December 2026: a screen gets a secret, and every
    pairing and bind request without the right one is refused. Records what it was asked."""

    REFUSAL = "<HTML><HEAD><TITLE>Invalid or missing screen id secret.</TITLE></HEAD><BODY>403</BODY></HTML>"

    def __init__(self):
        self.headers, self.asked, self.screens, self.refuse, self.broken = {}, [], 0, set(), ""

    def answer(self, code, body):
        r = requests.Response()
        r.status_code, r._content, r.encoding = code, (body if isinstance(body, str) else json.dumps(body)).encode(), "utf-8"
        r._content_consumed = True  # iter_content reads it again, as the poll does
        r.url = "https://youtube.invalid/?loungeIdToken=token-1&screenIdSecret=secret-1"
        return r

    def get(self, url, params=None, **kw):
        return self.ask(url.rsplit("/", 1)[1], dict(params or {}))

    def post(self, url, params=None, data=None, **kw):
        return self.ask(url.rsplit("/", 1)[1], {**(params or {}), **(data or {})})

    def ask(self, what, sent):
        self.asked.append((what, sent))
        if self.broken:
            raise requests.ConnectionError(f"no route to {what}?screenIdSecret=secret-1")
        if what == "generate_screen_id":
            if sent.get("enable_screen_id_secret_generation") != "true":
                return self.answer(200, "plainscreen")
            self.screens += 1
            return self.answer(200, {"screenId": f"screen-{self.screens}", "screenIdSecret": f"secret-{self.screens}"})
        if what == "get_lounge_token_batch":
            n = sent["screen_ids"].rsplit("-", 1)[1]
            return self.answer(200, {"screens": [{"loungeToken": f"token-{n}", "expiration": (time.time() + 1e6) * 1000}]})
        n = (sent.get("screen_id") or sent.get("loungeIdToken") or "-?").rsplit("-", 1)[1]
        if sent.get("screenIdSecret") != f"secret-{n}" or sent["screenIdSecret"] in self.refuse:
            return self.answer(403, self.REFUSAL)
        if what == "get_pairing_code":
            return self.answer(200, "123456789012")
        if what == "bind" and sent.get("CVER"):
            return self.answer(200, chunk([[0, ["c", f"SID-{n}", "", 8]], [1, ["S", "gs"]]]))
        return self.answer(200, "")

    def did(self, what):
        return [sent for name, sent in self.asked if name == what]


def lounge(yt, **kw):
    return C.Lounge("Test TV", device_id="d", session=yt, **kw)


def test_every_request_of_the_screen_carries_its_secret():
    yt = YouTube()
    tv = lounge(yt)
    assert tv.pairing_code() == "123456789012"
    tv.register("phone-code")
    tv.bind()
    assert tv.sid == "SID-1"
    tv.send(("onVolumeChanged", {"volume": 40}))
    tv.poll_once()
    assert yt.screens == 1  # one screen for all of it
    sent = yt.did("get_pairing_code") + yt.did("register_pairing_code") + yt.did("bind")
    assert len(sent) == 5 and all(s["screenIdSecret"] == "secret-1" for s in sent)
    assert yt.did("register_pairing_code")[0]["pairing_code"] == "phone-code"
    assert tv.sid == "SID-1"  # nothing was refused


def test_a_screen_from_before_the_secret_is_replaced_and_a_good_one_kept():
    yt = YouTube()
    kept = []
    old = lounge(yt, screen_id="plainscreen")
    old.on_screen = lambda: kept.append((old.screen_id, old.secret))
    assert old.ensure_screen() == "screen-1" and kept == [("screen-1", "secret-1")]
    again = lounge(yt, screen_id="screen-1", secret="secret-1", screen_made=time.time())
    again.bind()
    assert again.sid == "SID-1" and yt.screens == 1


def test_a_refused_screen_is_replaced_at_most_once_a_day():
    yt = YouTube()
    yt.refuse = {"secret-1"}
    tv = lounge(yt, screen_id="screen-1", secret="secret-1", screen_made=time.time() - 2 * 86400)
    yt.screens = 1
    assert tv.pairing_code() == "123456789012" and tv.screen_id == "screen-2"
    assert yt.did("get_pairing_code")[-1]["lounge_token"] == "token-2"  # the old screen's token went with it
    yt.refuse = {"secret-1", "secret-2"}
    for _ in range(3):
        with pytest.raises(C.ScreenRefused):
            tv.pairing_code()
    assert yt.screens == 2
    tv.screen_made = time.time() + 1e6  # the clock was wrong when it was made
    assert tv.pairing_code() and tv.screen_id == "screen-3"
    # someone else replaced it meanwhile: no second one
    assert tv.replace_screen("secret-2") and yt.screens == 3


def test_the_lounge_binds_again_after_a_refusal_and_says_why(monkeypatch, caplog):
    yt = YouTube()
    yt.refuse = {"secret-1"}
    yt.screens = 1
    tv = lounge(yt, screen_id="screen-1", secret="secret-1", screen_made=0.0)
    waits = []

    def sleep(s):
        waits.append(s)
        tv.stopping = len(waits) > 3  # (it never bound: the test ends all the same)

    monkeypatch.setattr(C.time, "sleep", sleep)
    monkeypatch.setattr(tv, "poll_once", lambda: setattr(tv, "stopping", True))
    with caplog.at_level(logging.INFO):
        tv.run()
    assert tv.sid == "SID-2" and len(waits) == 1
    assert "YouTube answered 403: Invalid or missing screen id secret; again in 2 s" in caplog.text
    assert "secret-" not in caplog.text and "token-" not in caplog.text


def test_a_refused_message_makes_the_lounge_bind_again(caplog):
    yt = YouTube()
    tv = lounge(yt)
    tv.bind()
    yt.refuse = {"secret-1"}
    tv.send(("onVolumeChanged", {"volume": 40}))
    assert tv.sid == "" and "couldn't send onVolumeChanged (YouTube answered 403" in caplog.text


def test_errors_never_carry_the_address():
    yt = YouTube()
    for body in ("<title>Bad loungeIdToken=AbCdEf123</title>", "<title>AbCdEfGhIjKlMnOpQrStUvWx</title>", "no title", ""):
        with pytest.raises(C.LoungeError) as err:
            C.check(yt.answer(500, body))
        assert str(err.value) == "YouTube answered 500" and not isinstance(err.value, C.ScreenRefused)
    with pytest.raises(C.LoungeError) as err:
        C.check(yt.answer(403, "<title>Forbidden</title>"))
    assert not isinstance(err.value, C.ScreenRefused) and C.reason(err.value) == "YouTube answered 403: Forbidden"
    assert C.reason(requests.ConnectionError("https://x/?screenIdSecret=secret-1")) == "ConnectionError"


@pytest.fixture
def receiver(box, tmp_path, monkeypatch):
    """couchbox-yt-cast's Receiver, its file in tmp_path and YouTube made up."""
    loader = importlib.machinery.SourceFileLoader("couchbox_yt_cast", str(ROOT / "bin/couchbox-yt-cast"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("couchbox_yt_cast", loader))
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "DIR", str(tmp_path / "yt"))
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "yt/cast.json"))
    yt = YouTube()

    def start():
        r = mod.Receiver()
        r.lounge.s = yt
        return r

    return mod, yt, start


def test_the_tv_keeps_its_screen_and_secret_over_a_restart(receiver, tmp_path):
    mod, yt, start = receiver
    file = tmp_path / "yt/cast.json"
    mod.save_state({"udn": "u-1", "device": "d-1", "screen": "plainscreen"})  # from before the secret
    assert start().screen_id() == "screen-1"
    kept = json.loads(file.read_text())
    assert (kept["screen"], kept["secret"], kept["udn"], kept["device"]) == ("screen-1", "secret-1", "u-1", "d-1")
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    r = start()
    assert r.control({"op": "code"})["code"] == "123 456 789 012" and yt.screens == 1
    yt.refuse = {"secret-1"}
    assert "error" in r.control({"op": "code"}) and yt.screens == 1  # made today: the limit holds over the restart


def test_no_code_is_said_plainly_and_nothing_private_is_logged(receiver, caplog):
    mod, yt, start = receiver
    r = start()
    r.screen_id()
    yt.refuse = {"secret-1"}
    said = r.control({"op": "code"})
    yt.broken = "offline"
    assert said == r.control({"op": "code"}) == {"error": "YouTube didn't give a code. Try again later."}
    assert "no TV code: YouTube answered 403: Invalid or missing screen id secret" in caplog.text
    assert "no TV code: ConnectionError" in caplog.text
    assert "secret-" not in caplog.text and "token-" not in caplog.text


def test_a_full_disk_does_not_stop_casting(receiver, monkeypatch, caplog):
    mod, yt, start = receiver
    monkeypatch.setattr(mod.os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(OSError("No space left on device")))
    assert start().screen_id() == "screen-1" and "couldn't keep the screen" in caplog.text


def test_dial_answers_without_a_screen_while_offline(receiver, caplog):
    mod, yt, start = receiver
    yt.broken = "offline"
    r = start()
    assert r.screen_id() == "" and "no screen yet: ConnectionError" in caplog.text
    yt.broken = ""
    assert r.screen_id() == "screen-1"


def test_a_phone_found_over_wifi_is_registered_with_the_secret(receiver, monkeypatch, caplog):
    mod, yt, start = receiver
    monkeypatch.setattr(mod, "app_running", lambda: False)
    opened = []
    monkeypatch.setattr(mod, "app_open", opened.append)
    r = start()
    with caplog.at_level(logging.INFO):
        r.launch({"pairingCode": "phone-code"})
    assert opened == ["home"] and "a phone paired (DIAL)" in caplog.text
    assert yt.did("register_pairing_code")[0]["screenIdSecret"] == "secret-1"
    yt.refuse = {"secret-1"}
    r.launch({"pairingCode": "phone-code"})
    assert "pairing failed: YouTube answered 403" in caplog.text and "secret-" not in caplog.text


def test_a_slow_code_is_said_plainly(box, monkeypatch):
    from couchbox import appctl

    loader = importlib.machinery.SourceFileLoader("couchbox_yt_code", str(ROOT / "bin/couchbox-yt"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("couchbox_yt_code", loader))
    loader.exec_module(mod)

    def slow(*a, **k):
        raise TimeoutError("timed out")

    monkeypatch.setattr(appctl, "call", slow)
    assert mod.cast_code(False) == {"error": "YouTube didn't give a code. Try again later."}
