"""Timelapse (couchbox.timelapse): the speeds offered, Frigate's export asked for, the file brought
over and kept, the list, and the day's directed timelapse."""

import datetime
import json
import os
import shutil
import subprocess
import time

import pytest

from couchbox import timelapse

H = 3600


def at(hour, minute=0, day=18):
    return datetime.datetime(2026, 11, day, hour, minute).timestamp()


def test_the_speeds_make_a_sensible_length():
    hour = {s["speed"] for s in timelapse.speeds(H)}
    assert hour == {2, 5, 10, 30, 60, 120, 300}  # 2x: half an hour; 600x would be 6 s
    day = timelapse.speeds(24 * H)
    assert [s["speed"] for s in day] == [60, 120, 300, 600, 1200]  # every frame of a day would take Frigate too long
    assert day[-1]["lengthLabel"] == "1 min 12 s"
    assert all(s["ready"] <= timelapse.SLOWEST for s in day)


def test_the_times_offered():
    spans = {s["key"]: s for s in timelapse.spans(at(17, 30))}
    assert list(spans) == ["hour", "3h", "today", "yesterday"]
    assert spans["yesterday"]["start"] == at(0, day=17) and spans["yesterday"]["end"] == at(0)
    assert spans["today"]["start"] == at(0) and spans["today"]["end"] == at(17, 30)
    assert spans["hour"]["hours"] == "4:30 PM – 5:30 PM" and spans["yesterday"]["hours"] == "Tuesday, all day"
    best = spans["yesterday"]["speeds"][spans["yesterday"]["best"]]
    assert best["speed"] == 1200  # about a minute and a half, the closest
    early = [s["key"] for s in timelapse.spans(at(2))]
    assert early == ["hour", "3h", "yesterday"]  # today so far: no more than the last 3 hours yet


def test_frigate_decodes_only_the_keyframes_it_needs_when_fast():
    fast_in, fast_out = timelapse.ffmpeg_args(600)
    assert "-skip_frame nokey" in fast_in and "setpts=0.001667*PTS" in fast_out and "-r 24" in fast_out
    assert "-bsf:v noise=drop=not(key)+gte(mod(pts*tb\\,25)\\,2.5)" in fast_in  # one keyframe in each 25 s (a frame at 600x)
    assert " " not in fast_in.split("-bsf:v ")[1].split(" ")[0]  # (Frigate splits the arguments on spaces)
    old_in, _ = timelapse.ffmpeg_args(600, fast=False)
    assert old_in == "-an -skip_frame nokey"
    slow_in, slow_out = timelapse.ffmpeg_args(2)
    assert "skip_frame" not in slow_in and "bsf" not in slow_in and "setpts=0.500000*PTS" in slow_out


# ------------------------------------------------------------------ a made-up Frigate
class Reply:
    def __init__(self, code=200, body=None, data=b""):
        self.status_code, self.body, self.data = code, body, data
        self.ok = code < 400
        self.content = b"x" if body is not None else data
        self.headers = {"Content-Length": str(len(data))} if data else {}

    def json(self):
        return self.body

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(self.status_code)

    def iter_content(self, n):
        yield self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeFrigate:
    def __init__(self, fail=False, viewer=False):
        self.calls, self.polls, self.fail, self.viewer = [], 0, fail, viewer

    def request(self, method, path, stream=False, **kw):
        self.calls.append((method, path, kw.get("json")))
        if path.startswith("/api/export/custom/"):
            if self.viewer and "bsf" in kw["json"]["ffmpeg_input_args"]:
                return Reply(400, {"success": False, "message": "Invalid ffmpeg input arguments: Forbidden ffmpeg argument: -bsf:v"})
            return Reply(202, {"success": True, "export_id": "yard_ab12"})
        if path == "/api/exports/yard_ab12":
            self.polls += 1
            if self.fail:
                return Reply(404, {"success": False})
            return Reply(200, {"in_progress": self.polls < 2, "video_path": "/media/frigate/exports/yard_x_ab12.mp4"})
        if path == "/api/jobs/export/yard_ab12":
            return Reply(
                200, {"status": "failed", "error_message": "no recordings"} if self.fail else {"status": "running", "progress_percent": 50}
            )
        if path == "/exports/yard_x_ab12.mp4":
            return Reply(200, data=b"mp4 bytes")
        if path == "/api/exports/delete":
            return Reply(200, {"success": True})
        return Reply(404, {})


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(timelapse, "POLL", 0)


def make(f, home, camera="yard", start=None, end=None, speed=1200):
    e = timelapse.new_entry("camera", camera, "Yard", start or at(0, day=17), end or at(0), speed)
    timelapse.write(e, home)
    return timelapse.Maker(f, e, home, log=lambda m: None, playing=lambda where: False).run()


def test_made_by_frigate_brought_over_kept_and_taken_off_frigate(tmp_path, fast):
    f = FakeFrigate()
    e = make(f, tmp_path)
    assert e["state"] == "ready" and open(e["file"], "rb").read() == b"mp4 bytes"
    assert e["file"] == str(tmp_path / ".local/share/couchbox-timelapse" / f"{e['id']}.mp4")
    method, path, body = f.calls[0]
    assert path == f"/api/export/custom/yard/start/{int(at(0, day=17))}/end/{int(at(0))}"
    assert body["ffmpeg_output_args"].startswith("-vf setpts=0.000833*PTS") and body["name"] == timelapse.NAME
    assert f.calls[-1] == ("POST", "/api/exports/delete", {"ids": ["yard_ab12"]})
    kept = timelapse.read(e["id"], tmp_path)  # on the disk, for the list (and the app closed meanwhile)
    assert kept["state"] == "ready" and kept["percent"] == 100 and kept["length"] == 24 * H / 1200


def test_plays_from_frigate_while_its_brought_over_and_stays_there_while_played(tmp_path, fast):
    seen = {}

    class Copying(FakeFrigate):
        def request(self, method, path, stream=False, **kw):
            if path.startswith("/exports/"):  # being copied: listed as playable from Frigate's copy
                seen["copying"] = timelapse.listing(timelapse.read(entry["id"], tmp_path))
            return super().request(method, path, stream, **kw)

    plays = []

    def playing(where):  # the Frigate app plays Frigate's copy, until two looks after it's on the TV
        plays.append((where, timelapse.read(entry["id"], tmp_path)["state"], any(c[1] == "/api/exports/delete" for c in f.calls)))
        return len(plays) <= 2

    entry = timelapse.write(timelapse.new_entry("camera", "yard", "Yard", at(8), at(9), 600), tmp_path)
    f = Copying()
    e = timelapse.Maker(f, entry, tmp_path, log=lambda m: None, playing=playing).run()
    assert seen["copying"]["state"] == "making" and seen["copying"]["stream"] == "/exports/yard_x_ab12.mp4"
    assert plays == [("/exports/yard_x_ab12.mp4", "ready", False)] * 3  # listed as on the TV; Frigate's kept meanwhile
    assert f.calls[-1] == ("POST", "/api/exports/delete", {"ids": ["yard_ab12"]})
    assert e["state"] == "ready" and timelapse.listing(e)["stream"] == "" and e["file"]


def test_a_copy_broken_off_leaves_nothing_half_done(tmp_path, fast):
    class Broken(Reply):
        def iter_content(self, n):
            yield b"mp4 "
            raise ConnectionError("the Wi-Fi dropped")

    class Dropping(FakeFrigate):
        def request(self, method, path, stream=False, **kw):
            if path.startswith("/exports/"):
                self.calls.append((method, path, None))
                return Broken(200, data=b"mp4 bytes")
            return super().request(method, path, stream, **kw)

    f = Dropping()
    e = make(f, tmp_path)
    assert e["state"] == "failed" and "Wi-Fi" in e["error"] and timelapse.listing(e)["stream"] == ""
    assert not list((tmp_path / ".local/share/couchbox-timelapse").glob("*.part*"))
    assert f.calls[-1][1] == "/api/exports/delete"


def test_a_frigate_that_refuses_the_fast_way_makes_it_the_slower_way(tmp_path, fast):
    f = FakeFrigate(viewer=True)  # a viewer's sign-in: Frigate checks the arguments
    e = make(f, tmp_path)
    exports = [c[2]["ffmpeg_input_args"] for c in f.calls if c[1].startswith("/api/export/custom/")]
    assert e["state"] == "ready" and len(exports) == 2 and "bsf" in exports[0] and exports[1] == "-an -skip_frame nokey"


def test_frigate_failing_says_why(tmp_path, fast):
    e = make(FakeFrigate(fail=True), tmp_path, start=at(8), end=at(9), speed=10)
    assert e["state"] == "failed" and "no recordings" in e["error"]
    assert timelapse.read(e["id"], tmp_path)["state"] == "failed"


def test_removed_while_being_made_stops(tmp_path, fast):
    class Removing(FakeFrigate):
        def request(self, method, path, stream=False, **kw):
            if path.startswith("/api/jobs/export/"):
                timelapse.remove(entry["id"], tmp_path)
            return super().request(method, path, stream, **kw)

    entry = timelapse.write(timelapse.new_entry("camera", "yard", "Yard", at(8), at(9), 60), tmp_path)
    f = Removing()
    f.polls = -5  # (still making a while)
    timelapse.Maker(f, entry, tmp_path, log=lambda m: None).run()
    assert timelapse.read(entry["id"], tmp_path) is None and not list((tmp_path / ".local/share/couchbox-timelapse").glob("*.mp4"))
    assert f.calls[-1][1] == "/api/exports/delete"


# ------------------------------------------------------------------ the list
def test_the_list_newest_first_and_one_whose_maker_stopped_failed(tmp_path):
    d = timelapse.saved_dir(tmp_path)
    old = timelapse.write(dict(timelapse.new_entry("camera", "yard", "Yard", at(8), at(9), 60), made=100.0), tmp_path)
    (d / f"{old['id']}.mp4").write_bytes(b"v")
    timelapse.write(dict(old, state="ready", file=str(d / f"{old['id']}.mp4")), tmp_path)
    gone = timelapse.write(
        dict(timelapse.new_entry("camera", "hall", "Hall", at(8), at(9), 60), made=200.0, state="ready", file=str(d / "x.mp4")), tmp_path
    )
    stuck = timelapse.write(dict(timelapse.new_entry("camera", "door", "Door", at(8), at(9), 60), made=300.0), tmp_path)
    rows = timelapse.saved(tmp_path, now=time.time() + timelapse.STALE + 5)
    assert [r["id"] for r in rows] == [stuck["id"], old["id"]]  # (the one whose file went: not listed)
    assert rows[0]["state"] == "failed" and rows[0]["error"]
    assert gone["id"] not in [r["id"] for r in rows]


def test_the_last_releases_timelapses_join_the_list(tmp_path):
    old = timelapse.old_dir(tmp_path)
    old.mkdir(parents=True)
    (old / f"living_room-{int(at(0, day=17))}-{int(at(0))}-300x.mp4").write_bytes(b"v")
    rows = timelapse.saved(tmp_path)
    assert len(rows) == 1 and rows[0]["state"] == "ready" and rows[0]["cameraLabel"] == "Living room" and rows[0]["speed"] == 300
    assert os.path.exists(rows[0]["file"]) and not old.exists()
    assert timelapse.listing(rows[0], now=at(12))["when"] == "Yesterday, all day"


def test_the_oldest_go_past_the_limit(tmp_path):
    d = timelapse.saved_dir(tmp_path)
    for i in range(4):
        e = timelapse.new_entry("camera", "yard", "Yard", at(8 + i), at(9 + i), 60)
        (d.mkdir(parents=True, exist_ok=True), (d / f"{e['id']}.mp4").write_bytes(b"x" * 1000))
        timelapse.write(dict(e, state="ready", file=str(d / f"{e['id']}.mp4"), made=1000.0 + i), tmp_path)
    timelapse.prune(tmp_path, keep_bytes=2500)
    assert [r["start"] for r in timelapse.saved(tmp_path)] == [int(at(11)), int(at(10))]
    assert len(list(d.glob("*.mp4"))) == 2


def test_begin_starts_it_in_the_background_once(tmp_path):
    ran = []
    e = timelapse.begin("yard", "Yard", at(8), at(9), 60, home=tmp_path, spawn=ran.append)
    assert ran == [["/usr/lib/couchbox/bin/couchbox-timelapse", "--make", e["id"]]]
    assert timelapse.read(e["id"], tmp_path)["state"] == "making"
    assert timelapse.begin("yard", "Yard", at(8), at(9), 60, home=tmp_path, spawn=ran.append)["id"] == e["id"] and len(ran) == 1
    timelapse.write(dict(e, state="failed", error="Frigate kept no recordings of that camera then."), tmp_path)
    assert timelapse.listing(timelapse.read(e["id"], tmp_path))["error"] == "No recordings then"
    timelapse.retry(e["id"], tmp_path, spawn=ran.append)  # OK on a failed one: made again
    assert len(ran) == 2 and timelapse.read(e["id"], tmp_path)["state"] == "making"
    d = timelapse.write(
        dict(timelapse.new_entry("directed", "", "", at(0), at(17), 60, eid="directed-2026-11-18"), state="failed"), tmp_path
    )
    timelapse.retry(d["id"], tmp_path, spawn=ran.append)
    assert ran[-1] == ["/usr/lib/couchbox/bin/couchbox-timelapse", "--directed", "2026-11-18"]


def test_how_the_page_lists_them():
    e = dict(timelapse.new_entry("camera", "yard", "Backyard", at(15), at(16), 120), state="ready", file="/f.mp4")
    x = timelapse.listing(e, now=at(20))
    assert (x["title"], x["when"], x["detail"]) == ("Backyard", "Today, 3:00 PM – 4:00 PM", "120x  ·  30 s")
    assert x["artCamera"] == "yard" and x["artTime"] == int(at(15, 30))
    d = dict(
        timelapse.new_entry("directed", "", "Every camera", at(0), at(17), 60, eid="directed-x"),
        state="ready",
        length=170.0,
        shots=[{"camera": "hall", "label": "Hall", "start": at(9), "end": at(9, 10), "at": 0.0, "seconds": 10.0}],
    )
    x = timelapse.listing(d, now=at(20, day=20))
    assert (x["title"], x["when"], x["detail"]) == (
        "Every camera, directed",
        "Wednesday, 12:00 AM – 5:00 PM",
        "60x  ·  2 min 50 s",
    )
    assert x["shots"] == [{"at": 0.0, "label": "Hall", "start": at(9), "end": at(9, 10)}] and x["artCamera"] == "hall"


# ------------------------------------------------------------------ the directed timelapse
def review(camera, start, end, objects=("person",)):
    return {"camera": camera, "start_time": start, "end_time": end, "data": {"objects": list(objects)}}


def test_only_people_and_animals_count():
    rows = [
        review("hall", at(9), at(9, 5)),
        review("drive", at(9), at(9, 5), ["car"]),
        review("yard", at(10), at(10, 3), ["dog-verified"]),
        review(
            "hall",
            at(
                9,
                5,
            )
            + 30,
            at(9, 8),
        ),
        review("hall", at(11), None),
    ]
    acts = timelapse.activity(rows, at(0), at(17))
    assert set(acts) == {"hall", "yard"}
    assert acts["hall"] == [(at(9) - timelapse.PAD, at(9, 8) + timelapse.PAD)]  # 30 s apart: one


def test_it_follows_whoever_is_there_and_leaves_the_empty_time_out():
    acts = {
        "hall": [(at(9), at(9, 8))],
        "yard": [(at(9, 5), at(9, 40))],  # the dog goes out while someone is still in the hall
        "kitchen": [(at(13), at(13, 5))],  # three hours of nobody, then the kitchen
    }
    shots = timelapse.direct(acts, 60)
    assert [s["camera"] for s in shots] == ["hall", "yard", "kitchen"]
    assert shots[0]["start"] == at(9) and shots[1]["start"] == at(9, 8)  # stays on the hall until they leave it
    assert shots[1]["end"] == at(9, 40) and shots[2]["start"] == at(13)  # 9:40 to 1 pm: left out


def test_a_long_stretch_gives_way_to_another_camera():
    acts = {"living": [(at(8), at(12))], "yard": [(at(9), at(9, 30))]}
    shots = timelapse.direct(acts, 60)
    assert shots[0] == {"camera": "living", "start": int(at(8)), "end": int(at(9))}  # alone: as long as it lasts
    assert shots[1] == {"camera": "yard", "start": int(at(9)), "end": int(at(9) + timelapse.LONGEST_SHOT)}  # then turns about
    assert shots[2]["camera"] == "living"
    assert shots[-1]["camera"] == "living" and shots[-1]["end"] == at(12)


def test_no_shot_is_a_blink():
    acts = {"a": [(at(9), at(9) + 10)], "b": [(at(9) + 10, at(9, 30))]}
    shots = timelapse.direct(acts, 120)
    assert all(s["end"] - s["start"] >= timelapse.SHORTEST_SHOT * 120 for s in shots)
    assert [s["camera"] for s in shots] == ["a", "b"] and shots[0]["end"] == shots[1]["start"]


def test_the_day_comes_to_about_three_minutes():
    rows = [review(["hall", "yard", "kitchen"][i % 3], at(7) + i * 600, at(7) + i * 600 + 400) for i in range(60)]
    e = timelapse.plan_directed(rows, at(0), at(17), {"hall": "Hallway"}, datetime.date(2026, 11, 18))
    video = sum(s["end"] - s["start"] for s in e["shots"]) / e["speed"]
    assert e["id"] == "directed-2026-11-18" and e["kind"] == "directed" and e["state"] == "making"
    assert timelapse.DIRECTED_LENGTH / 3 < video <= timelapse.DIRECTED_LENGTH * 1.3
    assert e["shots"][0]["label"] == "Hallway" and e["shots"][1]["label"] == "Yard"
    assert [s["start"] for s in e["shots"]] == sorted(s["start"] for s in e["shots"])
    walk_bys = [review("hall", at(9) + i * 900, at(9) + i * 900 + 20) for i in range(8)]  # a quiet day: the short ones too
    assert timelapse.plan_directed(walk_bys, at(0), at(17), {}, datetime.date(2026, 11, 18))["shots"]
    assert timelapse.plan_directed([review("drive", at(9), at(10), ["car"])], at(0), at(17), {}, datetime.date(2026, 11, 18)) is None


def test_made_once_it_is_five():
    assert timelapse.directed_window(at(16, 59)) is None
    assert timelapse.directed_window(at(17, 1)) == (datetime.date(2026, 11, 18), at(0), at(17))


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs ffmpeg")
def test_the_shots_are_put_end_to_end(tmp_path):
    parts = []
    for i, (size, secs) in enumerate([("320x180", 2), ("320x180", 3)]):
        p = tmp_path / f"{i}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc=size={size}:rate=24:duration={secs}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(p),
            ],
            check=True,
        )
        parts.append(({"camera": f"c{i}", "label": f"C{i}", "start": i, "end": i + 1}, p))
    path, kept = timelapse.join(parts, tmp_path / "out", tmp_path)
    assert path.suffix == ".mp4" and [k["at"] for k in kept] == [0.0, pytest.approx(2.0, abs=0.1)]
    assert timelapse.probe(path)["duration"] == pytest.approx(5.0, abs=0.2)
    assert json.dumps(kept)  # (kept in the entry)
