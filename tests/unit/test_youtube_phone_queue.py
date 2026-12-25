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
def demo(box, tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtQuick")
    # The tests also run as root in CI. Give this app its own socket, even there.
    monkeypatch.setattr(appctl, "sock_path", lambda site: tmp_path / f"{site}.sock")
    share = box / "usr/share/couchbox"  # (the settings and apps, as on a box, with the repo's screens)
    (share / "ui").symlink_to(ROOT / "ui")
    script = (
        "import runpy; from pathlib import Path; from couchbox import appctl; "
        "appctl.sock_path = lambda site: Path.cwd() / (site + '.sock'); "
        f"runpy.run_path({str(ROOT / 'bin/couchbox-yt')!r}, run_name='__main__')"
    )
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "src"),
        COUCHBOX_SHARE=str(share),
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


def test_queue_read_edit_idempotency_and_video_end_race(demo):
    call, until = demo
    call("media", action="pause")
    before = until("state", lambda r: r.get("paused"))
    focus_before = until("focus", lambda r: r.get("queue") == 0)

    snap = until("queueRead", lambda r: r.get("ok") and r.get("canEdit"))
    session = snap["session"]
    assert len(session) == 32 and snap["reason"] is None and snap["entries"] == []
    assert snap["current"]["id"] == "demo0000001" and snap["current"]["title"] and snap["current"]["live"] is False
    assert isinstance(snap["current"]["seconds"], int) and snap["current"]["seconds"] > 0

    def vid(video_id, title, channel="Demo Channel", seconds=180, live=False):
        return {"id": video_id, "title": title, "channel": channel, "seconds": seconds, "live": live}

    # Add last (with HTML/control chars in title), add second last, then add next before first
    r1 = call(
        "queueEdit",
        action="add",
        session=session,
        requestId="1" * 32,
        video=vid("demo0000002", "<b>First\x00\nVideo</b>", "Channel A", 120),
        before=None,
    )
    assert r1["ok"] and len(r1["entries"]) == 1
    e1 = r1["entries"][0]["entry"]
    assert len(e1) == 32 and r1["entries"][0]["title"] == "<b>First Video</b>" and r1["entries"][0]["channel"] == "Channel A"

    # Playback and focus were not disturbed
    state = call("state")
    assert (state["videoId"], state["position"], state["paused"]) == (before["videoId"], before["position"], True)
    assert until("focus", lambda r: r.get("queue") == 1)["focus"] == focus_before["focus"]

    r2 = call(
        "queueEdit",
        action="add",
        session=session,
        requestId="2" * 32,
        video=vid("demo0000003", "Second Video", "Channel B", 240),
        before=None,
    )
    assert r2["ok"] and [e["id"] for e in r2["entries"]] == ["demo0000002", "demo0000003"]
    e2 = r2["entries"][1]["entry"]

    add_next_req = {
        "action": "add",
        "session": session,
        "requestId": "3" * 32,
        "video": vid("demo0000004", "Play Next Video", "Channel C", 300),
        "before": e1,
    }
    with ThreadPoolExecutor(2) as phones:
        replies = list(phones.map(lambda _: call("queueEdit", **add_next_req), range(2)))
    assert all(r["ok"] and r["result"] == "Added to play next." for r in replies)
    assert [e["id"] for e in replies[-1]["entries"]] == ["demo0000004", "demo0000002", "demo0000003"]
    e3 = replies[-1]["entries"][0]["entry"]

    # Same requestId with different payload is rejected without changing the queue
    conflict = call("queueEdit", **dict(add_next_req, before=None))
    assert not conflict["ok"] and [e["entry"] for e in conflict["entries"]] == [e3, e1, e2]

    # Move e2 before e3, then move e2 to end, then move e1 before itself (no-op)
    moved = call("queueEdit", action="move", session=session, requestId="4" * 32, entry=e2, before=e3)
    assert moved["ok"] and [e["entry"] for e in moved["entries"]] == [e2, e3, e1]
    moved_end = call("queueEdit", action="move", session=session, requestId="5" * 32, entry=e2, before=None)
    assert moved_end["ok"] and [e["entry"] for e in moved_end["entries"]] == [e3, e1, e2]
    noop = call("queueEdit", action="move", session=session, requestId="6" * 32, entry=e1, before=e1)
    assert noop["ok"] and [e["entry"] for e in noop["entries"]] == [e3, e1, e2]

    # Remove e1 and Undo back into its exact slot before e2
    removed = call("queueEdit", action="remove", session=session, requestId="7" * 32, entry=e1)
    assert removed["ok"] and [e["entry"] for e in removed["entries"]] == [e3, e2]
    undone = call(
        "queueEdit",
        action="add",
        session=session,
        requestId="8" * 32,
        video=vid("demo0000002", "First Video Restored", "Channel A", 120),
        before=e2,
    )
    assert undone["ok"] and [e["id"] for e in undone["entries"]] == ["demo0000004", "demo0000002", "demo0000003"]
    e1_restored = undone["entries"][1]["entry"]
    assert e1_restored != e1

    # Video ends while queue is populated: queue stays readable during EndScreen, edits wait,
    # and once e3 starts playing, removing or moving e3 returns a conflict without harming e1_restored/e2.
    call("media", action="seek", seconds=3599)
    call("media", action="play")
    until("focus", lambda r: r.get("detail", {}).get("ending"))
    during_end = call("queueRead")
    assert during_end["ok"] and during_end["session"] == session and during_end["canEdit"] is False
    assert during_end["reason"] and [e["entry"] for e in during_end["entries"]] == [e3, e1_restored, e2]
    refused_during_end = call("queueEdit", action="remove", session=session, requestId="9" * 32, entry=e3)
    assert not refused_during_end["ok"] and [e["entry"] for e in refused_during_end["entries"]] == [e3, e1_restored, e2]

    # Wait for e3 (demo0000004) to start playing and become editable again
    after_advance = until("queueRead", lambda r: r.get("ok") and r.get("canEdit") and (r.get("current") or {}).get("id") == "demo0000004")
    assert after_advance["session"] == session
    assert after_advance["current"]["title"] == "Play Next Video" or after_advance["current"]["id"] == "demo0000004"
    assert [e["entry"] for e in after_advance["entries"]] == [e1_restored, e2]

    # Late remove/move targeting e3 (which already started) must NOT touch e1_restored or e2
    late_remove = call("queueEdit", action="remove", session=session, requestId="a1" * 16, entry=e3)
    assert not late_remove["ok"] and [e["entry"] for e in late_remove["entries"]] == [e1_restored, e2]
    late_move = call("queueEdit", action="move", session=session, requestId="a2" * 16, entry=e2, before=e3)
    assert not late_move["ok"] and [e["entry"] for e in late_move["entries"]] == [e1_restored, e2]

    # Retrying the earlier add requestId still answers ok with the live queue and adds nothing
    retry = call("queueEdit", **add_next_req)
    assert retry["ok"] and [e["entry"] for e in retry["entries"]] == [e1_restored, e2]

    # Clear empties the queue without interrupting playback
    cleared = call("queueEdit", action="clear", session=session, requestId="a3" * 16)
    assert cleared["ok"] and cleared["entries"] == [] and cleared["current"]["id"] == "demo0000004"
    assert call("state")["videoId"] == "demo0000004"

    # Casting makes queue unreadable (session=None, canEdit=False) and rejects edits
    call("open", target="cast:demo0000005")
    cast_read = until("queueRead", lambda r: r.get("ok") and r.get("session") is None and "casting" in (r.get("reason") or ""))
    assert cast_read["canEdit"] is False and cast_read["entries"] == [] and cast_read["current"] is None
    assert not call("queueEdit", action="clear", session=session, requestId="a4" * 16)["ok"]

    # Viewer switch creates a brand-new session; old session is rejected
    call("open", target="as:guest")
    until("state", lambda r: r.get("profile") == "guest")
    call("open", target="video:demo0000006")
    new_snap = until("queueRead", lambda r: r.get("ok") and r.get("canEdit"))
    assert new_snap["session"] != session
    stale = call("queueEdit", action="clear", session=session, requestId="a5" * 16)
    assert not stale["ok"] and stale["session"] == new_snap["session"]


def test_queue_home_unreadable_legacy_ids_and_cross_endpoint_idempotency(demo):
    call, until = demo
    # Home screen (not playing) -> readable=False -> ok: True, session: None, canEdit: False
    call("open", target="home")
    home_snap = until("queueRead", lambda r: r.get("ok") and r.get("session") is None)
    assert home_snap["canEdit"] is False and home_snap["current"] is None and home_snap["entries"] == []
    assert home_snap["reason"] == "The queue works in YouTube on the TV. Start a video in YouTube first."
    assert "Start a video" in call("queueSession")["result"]

    # Back to video playback: legacy queueAppend twice with same video ID gets distinct 32-hex entry IDs
    call("open", target="video:demo0000001")
    snap = until("queueRead", lambda r: r.get("ok") and r.get("canEdit"))
    session = snap["session"]
    assert call("queueAppend", id="demo0000002", start=0, session=session, requestId="c1" * 16)["ok"]
    assert call("queueAppend", id="demo0000002", start=0, session=session, requestId="c2" * 16)["ok"]
    # Cross-endpoint requestId reuse must be rejected
    assert not call("queueEdit", action="clear", session=session, requestId="c1" * 16)["ok"]
    # Live stream entry has live=True and seconds=None
    live_add = call(
        "queueEdit",
        action="add",
        session=session,
        requestId="c3" * 16,
        video={"id": "demo0000009", "title": "Live Stream", "channel": "Live TV", "seconds": 999, "live": True},
        before=None,
    )
    assert live_add["ok"] and len(live_add["entries"]) == 3
    assert live_add["entries"][0]["entry"] != live_add["entries"][1]["entry"]
    assert all(len(e["entry"]) == 32 for e in live_add["entries"])
    assert live_add["entries"][2]["live"] is True and live_add["entries"][2]["seconds"] is None
