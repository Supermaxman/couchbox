"""A remote mic press, a delayed local STT reply, and one private native-app connection."""

import fcntl
import importlib.machinery
import importlib.util
import json
import os
import queue
import socket
import socketserver
import tempfile
import threading
import time
import uuid
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from couchbox import appctl, settings
from couchbox.voice import find_dictation, tools

PCM = bytes(32000)


def start_server(stack, server):
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    stack.callback(server.server_close)
    stack.callback(server.shutdown)
    return server


@pytest.fixture
def rig(monkeypatch, capfd):
    with ExitStack() as stack:
        # Keep the AF_UNIX address short even when pytest uses long test directory names.
        runtime = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        sock = runtime / "app-yt.sock"
        monkeypatch.setattr(appctl, "sock_path", lambda site: runtime / f"app-{site}.sock")
        r = SimpleNamespace(
            marker=runtime / "yt-find-editor",
            sock=sock,
            stt_calls=0,
            started=threading.Event(),
            transcription=threading.Event(),
            stt_status=200,
            text="pause",
            submitted=threading.Event(),
            deliver=threading.Event(),
            called=[],
            applied=[],
            other_routes=[],
            finished=queue.Queue(),
            lose_ack=False,
            editor_finished=threading.Event(),
        )

        class Speech(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                assert self.path == "/audio/transcriptions"
                assert b"voice.wav" in self.rfile.read(int(self.headers["Content-Length"]))
                r.stt_calls += 1
                r.started.set()
                assert r.transcription.wait(3)
                self.send_response(r.stt_status, "pause")  # an HTTP error can echo the input, too
                self.end_headers()
                self.wfile.write(json.dumps({"text": r.text}).encode())

        class Editor(socketserver.StreamRequestHandler):
            def handle(self):
                req = json.loads(self.rfile.readline())
                r.called.append(req)
                r.submitted.set()
                assert r.deliver.wait(3)
                try:
                    # Just like Qt, decline a disconnected caller or an expired/replaced opening.
                    try:
                        self.connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
                        return
                    except BlockingIOError:
                        pass
                    accepted = req["session"] == r.session and time.monotonic() < req["expires"]
                    if accepted:
                        r.applied.append(req["text"])
                        r.session = ""
                    if not r.lose_ack:
                        self.wfile.write(json.dumps({"accepted": accepted}).encode() + b"\n")
                finally:
                    r.editor_finished.set()

        class EditorServer(socketserver.ThreadingTCPServer):
            address_family = socket.AF_UNIX

        speech = start_server(stack, ThreadingHTTPServer(("127.0.0.1", 0), Speech))
        start_server(stack, EditorServer(str(sock), Editor))
        settings.update(
            {
                "voice.mode": "assistant",
                "voice.stt.url": f"http://127.0.0.1:{speech.server_port}",
                "voice.llm.url": "http://127.0.0.1:1",
                "voice.llm.model": "unused",
            }
        )
        loader = importlib.machinery.SourceFileLoader("voice", str(Path(__file__).resolve().parents[2] / "bin/couchbox-voice"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        r.voice = mod.Service()
        server = start_server(stack, r.voice.make_server(0))
        r.http = f"http://127.0.0.1:{server.server_port}"
        handle = r.voice.handle

        def track(*args):
            try:
                handle(*args)
            finally:
                r.finished.put(True)

        monkeypatch.setattr(r.voice, "handle", track)

        def forbidden(*args, **kwargs):
            r.other_routes.append((args, kwargs))
            raise AssertionError("unexpected ordinary voice route")

        for obj, names in [
            (r.voice, ("dictate", "command")),
            (r.voice.agent, ("run",)),
            (tools, ("enter_text", "press", "media", "run_tool")),
        ]:
            for name in names:
                monkeypatch.setattr(obj, name, forbidden)

        def open_editor():
            r.session = uuid.uuid4().hex
            with tempfile.NamedTemporaryFile(dir=runtime, delete=False) as temp:
                temp.write(r.session.encode())
                temp.flush()
                # The writer's lock is held across rename, until the editor closes.
                r.writer = stack.enter_context(open(temp.name, "rb"))
                fcntl.flock(r.writer, fcntl.LOCK_EX)
                os.replace(temp.name, r.marker)

        def close_editor():
            r.session = ""
            r.marker.unlink()
            r.writer.close()

        r.open = open_editor
        r.close = close_editor
        r.session = ""
        yield r
        r.transcription.set()
        r.deliver.set()
        assert not r.other_routes
        out, err = capfd.readouterr()
        assert "pause" not in (out + err).casefold()
        for path in ("/state", "/log"):
            assert "pause" not in requests.get(r.http + path, timeout=1).text.casefold()


def press_and_record(r):
    r.voice.on_press()
    r.voice.on_release(PCM)
    assert r.started.wait(2)


def finish(r):
    r.transcription.set()
    r.deliver.set()
    assert r.finished.get(timeout=2)


@pytest.mark.parametrize(("spoken", "words"), [("pause", "pause"), (" Pause. ", "Pause"), ("pa.use!?", "pa.use")])
def test_capture_before_typing_notification_and_deliver_only_once(rig, spoken, words):
    rig.open()
    rig.text = spoken
    session = rig.session
    press_and_record(rig)
    rig.voice.on_release(PCM)  # duplicate release, same physical press
    requests.post(rig.http + "/typing", headers={"X-Couchbox": "1"}, json={"on": True}, timeout=1).raise_for_status()
    finish(rig)
    assert rig.stt_calls == 1
    (req,) = rig.called
    assert req == {"op": "submitDictation", "session": session, "text": words, "expires": req["expires"]}
    assert rig.applied == [words]


def test_stt_punctuation_alone_is_consumed_without_a_submission(rig):
    rig.open()
    rig.text = " .!? "
    press_and_record(rig)
    finish(rig)
    assert rig.stt_calls == 1 and not rig.called and not rig.applied


@pytest.mark.parametrize("change", ["close", "reopen", "restart", "unavailable", "cancel", "new press", "expired", "STT error"])
def test_delayed_transcription_stays_bound_or_is_discarded(rig, change):
    rig.open()
    first = rig.session
    press_and_record(rig)
    if change in ("close", "reopen"):
        rig.close()
        if change == "reopen":
            rig.open()
    elif change == "restart":
        rig.writer.close()  # a crashed writer left its old marker behind
        rig.open()
    elif change == "unavailable":
        rig.sock.unlink()
    elif change == "cancel":
        assert requests.post(rig.http + "/cancel", headers={"X-Couchbox": "1"}, timeout=1).json()["cancelled"]
    elif change == "new press":
        rig.voice.on_press()
    elif change == "expired":
        rig.voice.cancel.expires = time.monotonic() - 1
    elif change == "STT error":
        rig.stt_status = 400
    finish(rig)
    assert rig.stt_calls == 1
    assert [req["session"] for req in rig.called] == ([first] if change in ("close", "reopen", "restart") else [])
    assert not rig.applied


@pytest.mark.parametrize("outcome", ["lost ack", "cancel before apply", "new press before apply", "expired before apply"])
def test_uncertain_delivery_has_one_attempt(rig, outcome):
    rig.open()
    rig.lose_ack = outcome == "lost ack"
    press_and_record(rig)
    rig.transcription.set()
    assert rig.submitted.wait(2)
    if outcome == "cancel before apply":
        rig.voice.cancel_all()
    elif outcome == "new press before apply":
        rig.voice.on_press()
    elif outcome == "expired before apply":
        assert rig.finished.get(timeout=2)  # the private client has timed out and disconnected
    rig.deliver.set()
    if outcome != "expired before apply":
        assert rig.finished.get(timeout=2)
    assert rig.editor_finished.wait(2)
    assert rig.applied == (["pause"] if rig.lose_ack else [])
    assert len(rig.called) == 1


def test_invalid_live_registration_consumes_press_without_stt(rig):
    rig.open()
    rig.marker.write_bytes(b"bad")
    rig.voice.on_press()
    rig.voice.on_release(PCM)
    assert rig.finished.get(timeout=2)
    assert not rig.stt_calls and not rig.called


@pytest.mark.parametrize("stale_file", [False, True])
def test_ordinary_press_is_ordinary_after_app_exit(rig, monkeypatch, stale_file):
    if stale_file:
        rig.open()
        rig.writer.close()
    heard = []
    rig.text = "garden"
    monkeypatch.setattr(rig.voice, "dictate", lambda text, *_: heard.append(text) or True)
    press_and_record(rig)
    finish(rig)
    assert heard == ["garden"] and not rig.called
    # Ordinary voice intentionally publishes the words. They have no Find origin in this case.
    assert "garden" in requests.get(rig.http + "/log", timeout=1).text


@pytest.mark.parametrize("replace", [False, True])
def test_close_between_open_and_lock_is_consumed(rig, monkeypatch, replace):
    rig.open()
    flock = fcntl.flock

    def retire(fd, operation):
        if operation & fcntl.LOCK_SH:
            rig.close()
            if replace:
                rig.open()
        return flock(fd, operation)

    monkeypatch.setattr(fcntl, "flock", retire)
    target = find_dictation.at_press()
    assert isinstance(target, find_dictation.FindCapture) and not target.session


def test_back_before_release_discards_audio(rig):
    rig.open()
    rig.voice.on_press()
    assert rig.voice.cancel_all()
    rig.voice.on_release(PCM)
    assert rig.voice.state["phase"] == "idle"
    assert not rig.stt_calls and not rig.called
