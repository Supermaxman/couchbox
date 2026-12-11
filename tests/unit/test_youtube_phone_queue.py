"""The real native control socket, QML player and in-memory queue, with the app's offline demo."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from couchbox import appctl

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def demo(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtQuick")
    # The tests also run as root in CI. Give this app its own socket, even there.
    monkeypatch.setattr(appctl, "sock_path", lambda site: tmp_path / f"{site}.sock")
    script = (
        "import runpy; from pathlib import Path; from couchbox import appctl; "
        "appctl.sock_path = lambda site: Path.cwd() / (site + '.sock'); "
        f"runpy.run_path({str(ROOT / 'bin/couchbox-yt')!r}, run_name='__main__')"
    )
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "src"),
        COUCHBOX_SHARE=str(ROOT),
        XDG_CACHE_HOME=str(tmp_path),
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        COUCHBOX_MUTE="1",
        COUCHBOX_NO_MPRIS="1",
    )
    with (tmp_path / "demo.log").open("w+") as log:
        proc = subprocess.Popen(
            [sys.executable, "-c", script, "--demo", "--open", "video:demo0000001"],
            cwd=tmp_path,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:

            def call(op, **args):
                return appctl.call("yt", {"op": op, **args}, timeout=4)

            def until(op, predicate, **args):
                end = time.monotonic() + 12
                last = None
                while proc.poll() is None and time.monotonic() < end:
                    try:
                        last = call(op, **args)
                    except appctl.NotRunning:
                        pass
                    if last and predicate(last):
                        return last
                    time.sleep(0.05)
                log.seek(0)
                pytest.fail(f"{op}: {last}\n{log.read()[-2000:]}")

            until("queueSession", lambda r: r["ok"])
            yield call, until
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def test_phone_append_is_acknowledged_once_and_uses_its_timestamp(demo):
    call, until = demo
    call("media", action="pause")
    before = until("state", lambda r: r.get("paused"))
    focus = until("focus", lambda r: r.get("queue") == 0)
    session = call("queueSession")["session"]
    request = {"id": "demo0000002", "start": 90, "session": session, "requestId": "a" * 32}
    with ThreadPoolExecutor(2) as phones:
        replies = list(phones.map(lambda _: call("queueAppend", **request), range(2)))
    assert replies == [{"ok": True, "result": "Added to the YouTube queue."}] * 2
    assert not call("queueAppend", **dict(request, start=20))["ok"]
    after = until("focus", lambda r: r.get("queue") == 1)
    assert after["focus"] == focus["focus"]
    state = call("state")
    assert (state["videoId"], state["position"], state["paused"]) == (before["videoId"], before["position"], True)
    assert call("queueAppend", **dict(request, id="demo0000003", requestId="b" * 32))["ok"]
    call("media", action="seek", seconds=3599)
    call("media", action="play")
    until("state", lambda r: r.get("videoId") == request["id"] and 90 <= r["position"] < 96)
    assert call("queueAppend", **request) == replies[0]
    until("focus", lambda r: r.get("queue") == 1)
    call("open", target="cast:demo0000005")
    until("queueSession", lambda r: "casting" in r.get("result", ""))
    assert not call("queueAppend", **request)["ok"]
    call("media", action="pause")
    assert "casting" in call("queueSession")["result"]
    # Lounge takes over while a manual entry is waiting. Its end screen must leave that entry alone.
    call("media", action="seek", seconds=3599)
    call("media", action="play")
    until("state", lambda r: r.get("videoId") not in (None, "", "demo0000005"))
    assert until("focus", lambda r: r.get("detail", {}).get("videoId") != "demo0000005")["queue"] == 1
    call("open", target="video:demo0000008")
    until("queueSession", lambda r: r["ok"])
    call("media", action="seek", seconds=3599)
    until("state", lambda r: r.get("videoId") == "demo0000003")
    until("focus", lambda r: r.get("queue") == 0)
    another = dict(request, session=until("queueSession", lambda r: r["ok"])["session"])
    assert call("queueAppend", **another)["ok"]
    call("open", target="profiles")
    until("queueSession", lambda r: "viewer" in r.get("result", ""))
    call("open", target="as:guest")
    until("state", lambda r: r.get("profile") == "guest")
    call("open", target="video:demo0000004")
    target = until("queueSession", lambda r: r["ok"])
    assert target["session"] != session
    assert not call("queueAppend", **request)["ok"]
    until("focus", lambda r: r.get("queue") == 0)
