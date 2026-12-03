"""Timelapse, the Frigate app's page: a camera's recordings sped up, 2x to 1200x, over the last
hour, the last 3 hours, today so far or yesterday; and every day at DIRECTED_HOUR, the day's
directed timelapse: every camera, cutting to the one where people or animals are, the empty
stretches left out.

Frigate makes each one (its export with our own speed: POST /api/export/custom/..., ffmpeg's
setpts), the TV brings the file over and keeps it (seeking in it works from the disk), and the
export is then taken off Frigate's Exports page. A camera's plays as soon as Frigate has made it:
from Frigate's copy (stream, through the Frigate app's relay) while the TV's is coming, which is
taken off Frigate once the TV has its own and isn't playing Frigate's (at most LINGER later). From KEYFRAMES_FROM up Frigate reads only the
recordings' keyframes, and of those only one for each frame of the timelapse (the rest are
dropped before they're decoded: a whole day in under two minutes); slower speeds read every
frame and are offered for the last hour only. A Frigate that won't take that (an older one, or a
viewer's sign-in: Frigate checks a non-admin's ffmpeg arguments) makes it the slower way.

The making runs in a process of its own (couchbox-timelapse --make ID, its own unit), so it
carries on when the Frigate app is closed; the Timelapse page lists what's kept and what's being
made from the files below. The directed one is made by couchbox-morning.

Files (the TV user's):
  ~/.local/share/couchbox-timelapse/<id>.json   {id, kind (camera | directed), camera,
                                                cameraLabel, start, end, speed, made, state
                                                (making | ready | failed), percent, error, file,
                                                updated, stream (while the file is coming:
                                                Frigate's copy, /exports/...), shots
                                                (directed: [{camera, label,
                                                start, end, at}], at: its second in the video)}
  ~/.local/share/couchbox-timelapse/<id>.mp4    the oldest go once they hold more than KEEP_BYTES
"""

import datetime
import json
import os
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from couchbox import away

SPEEDS = (2, 5, 10, 30, 60, 120, 300, 600, 1200)
KEYFRAMES_FROM = 60  # speeds from here read only the keyframes
KEY_GAP = 2.5  # seconds: cameras' keyframes come at least this often (Frigate's: every 2 s)
FPS = 24  # the Pi decodes Frigate's 1440p at about 45 frames a second: room to spare
BITRATE = "-b:v 8M -maxrate 12M -bufsize 16M"
SHORTEST = 10  # seconds of video
LONGEST = 30 * 60
SLOWEST = 8 * 60  # the longest wait for Frigate to make one
READ_ALL = 15  # how much faster than real time Frigate reads every frame (measured on a desktop-class server)
READ_KEYS = 550  # ... only the keyframes it needs (a 17-hour day: 102 s)
BEST = 90  # the speed first offered makes about this much video
KEEP_BYTES = 10 * 1024**3
POLL = 1.0  # seconds between asking Frigate how far along it is
STALE = 120  # ... one that hasn't for this long was stopped (the TV restarted)
FAILED_FOR = 2 * 86400  # one that failed stays on the list this long
NAME = "Couchbox timelapse"
AT_ONCE = 3  # Frigate makes this many exports at a time (record.export.max_concurrent)
LINGER = 3 * 3600  # seconds Frigate's copy stays while the TV plays it (then it goes anyway)
# bytes a second a camera's copy takes, so it can play from Frigate meanwhile: at full speed over
# the TV's Wi-Fi (~25 Mbit/s) the copy took all of it, and Frigate's took 5-11 s to its first
# picture (0.3 s with the copy at this)
SHARE = 1_000_000

# the directed timelapse
LIVE = away.PEOPLE | away.ANIMALS
DIRECTED_HOUR = 17  # o'clock: made then, of the day from midnight
DIRECTED_LENGTH = 180  # seconds of video aimed at
PAD = 4  # seconds kept before and after what Frigate saw
JOIN = 60  # a camera's moments this close are one shot (the seconds between kept)
LONGEST_SHOT = 10 * 60  # on one camera at most this long while another has someone
SHORTEST_SHOT = 2.0  # seconds of video a shot lasts at least
STEP = 5  # seconds: how finely the cuts are placed
LASTING = 120  # seconds: the moments shown (shorter ones only on a quiet day)
QUIET = 10 * 60  # ... less than this of those


def saved_dir(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".local/share/couchbox-timelapse"


def old_dir(home: Path | None = None) -> Path:
    """Where 0.31 kept its last two (moved into the list once)."""
    return (home or Path.home()) / ".cache/couchbox-frigate/timelapse"


# ------------------------------------------------------------------ what's offered
def length_label(seconds: float) -> str:
    """ "45 s", "1 min 12 s", "24 min"."""
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    return f"{m} min" + (f" {s} s" if s and m < 10 else "")


def making_seconds(span: float, speed: int) -> float:
    return span / (READ_KEYS if speed >= KEYFRAMES_FROM else READ_ALL)


def speeds(span: float) -> list[dict[str, Any]]:
    """The speeds offered for span seconds of recordings: each {speed, label, length, lengthLabel,
    ready}, the video neither too short nor too long, nor too slow for Frigate to make."""
    out = []
    for sp in SPEEDS:
        length = span / sp
        ready = making_seconds(span, sp)
        if SHORTEST <= length <= LONGEST and ready <= SLOWEST:
            out.append({"speed": sp, "label": f"{sp}x", "length": length, "lengthLabel": length_label(length), "ready": ready})
    return out


def clock(t: float) -> str:
    d = datetime.datetime.fromtimestamp(t)
    return f"{d.hour % 12 or 12}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"


def midnight(day: datetime.date) -> float:
    return datetime.datetime.combine(day, datetime.time()).timestamp()


def spans(now: float | None = None) -> list[dict[str, Any]]:
    """The times offered: [{key, label, hours, start, end, speeds, best}] (hours: "4:34 PM – 5:34
    PM", "Tuesday, all day"; best: the index of the speed first offered). Today so far only once
    there's more of it than the last 3 hours."""
    now = time.time() if now is None else now
    today = datetime.date.fromtimestamp(now)
    mid, yesterday = midnight(today), midnight(today - datetime.timedelta(days=1))
    rows = [("hour", "Last hour", now - 3600, now), ("3h", "Last 3 hours", now - 3 * 3600, now)]
    if now - mid > 3 * 3600 + 600:
        rows.append(("today", "Today so far", mid, now))
    rows.append(("yesterday", "Yesterday", yesterday, mid))
    out = []
    for key, label, start, end in rows:
        sp = speeds(end - start)
        if sp:
            best = min(range(len(sp)), key=lambda i: abs(sp[i]["length"] - BEST))
            hours = f"{datetime.date.fromtimestamp(start):%A}, all day" if key == "yesterday" else f"{clock(start)} – {clock(end)}"
            out.append({"key": key, "label": label, "hours": hours, "start": int(start), "end": int(end), "speeds": sp, "best": best})
    return out


def ffmpeg_args(speed: int, fast: bool = True) -> tuple[str, str]:
    """Frigate's custom export's (input, output) ffmpeg arguments for a speed. Fast: of the
    keyframes, only the first in each frame's slot of the timelapse (speed / FPS seconds) is
    decoded, the rest dropped as they're read (the noise bitstream filter; no spaces: Frigate
    splits the arguments on them)."""
    if speed < KEYFRAMES_FROM:
        inp = "-an"
    elif fast:
        inp = f"-an -bsf:v noise=drop=not(key)+gte(mod(pts*tb\\,{speed / FPS:g})\\,{KEY_GAP:g}) -skip_frame nokey"
    else:
        inp = "-an -skip_frame nokey"
    return inp, f"-vf setpts={1 / speed:.6f}*PTS -r {FPS} {BITRATE}"


# ------------------------------------------------------------------ the kept ones
def entry_id(camera: str, start: float, end: float, speed: int) -> str:
    return f"{camera}-{int(start)}-{int(end)}-{int(speed)}x"


def directed_id(day: datetime.date) -> str:
    return f"directed-{day.isoformat()}"


def read(eid: str, home: Path | None = None) -> dict[str, Any] | None:
    if not eid or "/" in eid or eid.startswith("."):
        return None
    e = away.read_json(saved_dir(home) / f"{eid}.json")
    return e if isinstance(e, dict) and e.get("id") == eid else None


def write(e: dict[str, Any], home: Path | None = None) -> dict[str, Any]:
    e["updated"] = time.time()
    away.write_json(saved_dir(home) / f"{e['id']}.json", e)
    return e


def new_entry(kind: str, camera: str, label: str, start: float, end: float, speed: int, eid: str = "") -> dict[str, Any]:
    return {
        "id": eid or entry_id(camera, start, end, speed),
        "kind": kind,
        "camera": camera,
        "cameraLabel": label,
        "start": int(start),
        "end": int(end),
        "speed": int(speed),
        "made": time.time(),
        "state": "making",
        "percent": 0.0,
        "error": "",
        "file": "",
    }


def _adopt_old(home: Path | None = None) -> None:
    """0.31's last two timelapses (camera-start-end-speedx.mp4) join the list."""
    d = old_dir(home)
    if not d.is_dir():
        return
    for p in d.glob("*.mp4"):
        try:
            camera, start, end, speed = p.stem.rsplit("-", 3)
            e = new_entry("camera", camera, away.camera_name(camera), int(start), int(end), int(speed.rstrip("x")))
        except ValueError:
            continue
        saved_dir(home).mkdir(parents=True, exist_ok=True)
        dst = saved_dir(home) / f"{e['id']}.mp4"
        shutil.move(str(p), dst)
        e.update(state="ready", percent=100.0, file=str(dst), made=p.stat().st_mtime if p.exists() else dst.stat().st_mtime)
        write(e, home)
    shutil.rmtree(d, ignore_errors=True)


def saved(home: Path | None = None, now: float | None = None) -> list[dict[str, Any]]:
    """Every kept timelapse and every one being made, the newest first. One said to be in the
    making that hasn't moved for STALE (its maker stopped) is failed; a ready one whose file
    went is left out."""
    now = time.time() if now is None else now
    _adopt_old(home)
    d = saved_dir(home)
    out = []
    for p in d.glob("*.json") if d.is_dir() else []:
        e = away.read_json(p)
        if not isinstance(e, dict) or not e.get("id"):
            continue
        if e.get("state") == "making" and now - float(e.get("updated") or 0) > STALE:
            e.update(state="failed", error="It stopped before it was finished.")
        if e.get("state") == "ready" and not os.path.exists(e.get("file") or ""):
            continue
        out.append(e)
    return sorted(out, key=lambda e: -float(e.get("made") or 0))


def remove(eid: str, home: Path | None = None) -> None:
    e = read(eid, home)
    if not e:
        return
    for p in (saved_dir(home) / f"{eid}.json", Path(e.get("file") or saved_dir(home) / f"{eid}.mp4")):
        if p.parent == saved_dir(home):
            p.unlink(missing_ok=True)


def prune(home: Path | None = None, keep_bytes: int = KEEP_BYTES) -> None:
    """The oldest go once the kept ones hold more than keep_bytes (none being made), and
    the ones that failed after FAILED_FOR."""
    total = 0
    for e in saved(home):
        f = e.get("file") or ""
        if e.get("state") == "failed" and time.time() - float(e.get("made") or 0) > FAILED_FOR:
            remove(e["id"], home)
        if e.get("state") != "ready" or not os.path.exists(f):
            continue
        total += os.path.getsize(f)
        if total > keep_bytes:
            remove(e["id"], home)
    d = saved_dir(home)
    for p in d.glob("*.part*") if d.is_dir() else []:
        if time.time() - p.stat().st_mtime > 3600:
            p.unlink(missing_ok=True)


def when(e: dict[str, Any], now: float | None = None) -> str:
    """ "Today, 7:00 AM – 5:00 PM", "Yesterday, all day", "Mon, Nov 30, 4:30 PM – 5:30 PM"."""
    now = time.time() if now is None else now
    today = datetime.date.fromtimestamp(now)
    d = datetime.date.fromtimestamp(e["start"])
    if d == today:
        day = "Today"
    elif d == today - datetime.timedelta(days=1):
        day = "Yesterday"
    elif (today - d).days < 7:
        day = f"{d:%A}"
    else:
        day = f"{d:%a}, {d:%b} {d.day}"
    if e["start"] == midnight(d) and e["end"] == midnight(d + datetime.timedelta(days=1)):
        return f"{day}, all day"
    return f"{day}, {clock(e['start'])} – {clock(e['end'])}"


def listing(e: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """A kept one as the Timelapse page lists it and the player takes it."""
    directed = e.get("kind") == "directed"
    shots = e.get("shots") or []
    length = e.get("length") or (e["end"] - e["start"]) / max(1, e["speed"])
    title = "Every camera, directed" if directed else e.get("cameraLabel") or away.camera_name(e.get("camera", ""))
    art = shots[min(len(shots) - 1, len(shots) // 3)] if shots else e
    return {
        "id": e["id"],
        "kind": e.get("kind", "camera"),
        "title": title,
        "when": when(e, now),
        "detail": f"{e['speed']}x  ·  {length_label(length)}",
        "state": e.get("state", "failed"),
        "percent": float(e.get("percent") or 0),
        "error": "No recordings then" if "no recordings" in (e.get("error") or "") else "Couldn't be made",
        "file": e.get("file") or "",
        "stream": (e.get("stream") or "") if e.get("state") == "making" and not e.get("file") else "",
        "artCamera": art.get("camera") or "",
        "artTime": round(((art.get("start") or 0) + (art.get("end") or 0)) / 2 / 60) * 60,
        "start": e["start"],
        "end": e["end"],
        "shots": [{"at": s["at"], "label": s["label"], "start": s["start"], "end": s["end"]} for s in shots if "at" in s],
        "speed": e["speed"],
    }


# ------------------------------------------------------------------ making one
class Gone(Exception):
    """The one being made was removed from the list: stop."""


class Export:
    """One Frigate export, brought to path: run() waits for Frigate (progress(percent) as it
    goes), fetches it and takes it off Frigate's Exports page. made(where): Frigate has it (its
    path on Frigate's web server), playable from there; fetched(): the TV has it; playing(where):
    whether Frigate's copy is being played (it stays until it isn't); rate: the copy's bytes a
    second at most (0: as fast as it comes)."""

    def __init__(
        self,
        f: Any,
        camera: str,
        start: float,
        end: float,
        speed: int,
        path: Path,
        progress: Callable[[float, str], None] = lambda p, step: None,
        made: Callable[[str], None] = lambda where: None,
        fetched: Callable[[], None] = lambda: None,
        playing: Callable[[str], bool] = lambda where: False,
        rate: float = 0,
    ):
        self.f, self.camera, self.start, self.end, self.speed = f, camera, int(start), int(end), int(speed)
        self.path, self.progress = path, progress
        self.made, self.fetched, self.playing, self.rate = made, fetched, playing, rate
        self.export_id = ""

    def run(self) -> Path:
        try:
            try:
                where = self._export(fast=True)
            except RuntimeError as err:  # an older Frigate, or a viewer's sign-in: the slower way
                if self.speed < KEYFRAMES_FROM or "busy" in str(err) or "no recordings" in str(err):
                    raise
                self._forget()
                where = self._export(fast=False)
            self.made(where)
            self._fetch(where)
            self.fetched()
            until = time.time() + LINGER
            while time.time() < until and self.playing(where):
                time.sleep(POLL * 15)
            return self.path
        finally:
            self._forget()

    def _export(self, fast: bool) -> str:
        """Ask Frigate for it and wait; the file's path on Frigate's web server."""
        inp, out = ffmpeg_args(self.speed, fast)
        body: dict[str, Any] = {}
        for tries in range(60):  # (busy with others: a minute's waiting for a place)
            r = self.f.request(
                "POST",
                f"/api/export/custom/{self.camera}/start/{self.start}/end/{self.end}",
                json={"name": NAME, "source": "recordings", "ffmpeg_input_args": inp, "ffmpeg_output_args": out, "cpu_fallback": True},
            )
            body = r.json() if r.content else {}
            if r.status_code != 503:
                break
            time.sleep(POLL * 2)
        if not r.ok or not body.get("export_id"):
            if r.status_code == 503:
                raise RuntimeError("Frigate is busy with other exports. Try again in a few minutes.")
            if r.status_code == 400 and "ffmpeg" not in (body.get("message") or ""):
                raise RuntimeError("Frigate kept no recordings of that camera then.")
            raise RuntimeError(body.get("message") or f"Frigate said {r.status_code}.")
        self.export_id = body["export_id"]
        while True:
            ex = self.f.request("GET", f"/api/exports/{self.export_id}")
            row = ex.json() if ex.ok else {}
            if ex.ok and row.get("in_progress") is False:
                return "/exports/" + os.path.basename(row["video_path"])
            job = self.f.request("GET", f"/api/jobs/export/{self.export_id}")
            j = job.json() if job.ok else {}
            if j.get("status") in ("failed", "cancelled") or (not ex.ok and not job.ok):
                self.export_id = ""  # (Frigate removes a failed one itself)
                raise RuntimeError("Frigate couldn't make it" + (f": {j['error_message']}" if j.get("error_message") else "."))
            self.progress(float(j.get("progress_percent") or 0), "making")
            time.sleep(POLL)

    def _fetch(self, where: str) -> None:
        self.progress(0.0, "fetching")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".part")
        try:
            with self.f.request("GET", where, stream=True, timeout=(8, 120)) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0)
                got, began = 0, time.monotonic()
                with open(tmp, "wb") as out:
                    for chunk in r.iter_content(512 * 1024):
                        out.write(chunk)
                        got += len(chunk)
                        if total:
                            self.progress(100 * got / total, "fetching")
                        if self.rate:  # (it plays from Frigate meanwhile: room on the Wi-Fi for that)
                            time.sleep(max(0.0, began + got / self.rate - time.monotonic()))
            os.replace(tmp, self.path)
        except BaseException:  # (removed meanwhile, or the copy broke off: not kept half-done)
            tmp.unlink(missing_ok=True)
            raise

    def _forget(self) -> None:
        """Take it off Frigate's Exports page (it's on the TV now, or wasn't wanted)."""
        if not self.export_id:
            return
        eid, self.export_id = self.export_id, ""
        for _ in range(30):  # (Frigate won't delete one in progress)
            try:
                r = self.f.request("POST", "/api/exports/delete", json={"ids": [eid]})
                if r.ok or r.status_code in (403, 404):
                    return
            except Exception:  # noqa: BLE001 - left on Frigate's Exports page
                return
            time.sleep(POLL * 10)


def frigate_app_plays(where: str) -> bool:
    """Whether the Frigate app on this TV is playing Frigate's copy of an export now."""
    from couchbox import appctl

    try:
        if not appctl.running("frigate"):
            return False
        return str(appctl.call("frigate", {"op": "state"}, timeout=5).get("stream") or "").endswith(where)
    except Exception:  # noqa: BLE001 - not answering: not playing it
        return False


class Maker:
    """Makes a kept entry (state making), writing how far along it is into its file."""

    def __init__(
        self,
        f: Any,
        e: dict[str, Any],
        home: Path | None = None,
        log: Callable[[str], None] = print,
        playing: Callable[[str], bool] = frigate_app_plays,
    ):
        self.f, self.e, self.home, self.log, self.playing = f, e, home, log, playing
        self.lock = threading.Lock()
        self.said = 0.0

    def _set(self, force: bool = False, **kw: Any) -> None:
        with self.lock:
            self.e.update(kw)
            if force or time.time() - self.said >= 2.0:
                if not read(self.e["id"], self.home):  # removed from the list meanwhile
                    raise Gone
                write(self.e, self.home)
                self.said = time.time()

    def run(self) -> dict[str, Any]:
        try:
            if self.e.get("kind") == "directed":
                self._directed()
            else:
                self._camera()
            self._set(force=True, state="ready", percent=100.0, error="")
            prune(self.home)
        except Gone:
            pass
        except Exception as err:  # noqa: BLE001 - said on the page
            self.log(f"timelapse {self.e['id']}: {err}")
            try:
                self._set(force=True, state="failed", error=str(err) or err.__class__.__name__, stream="")
            except Gone:
                pass
        return self.e

    def _camera(self) -> None:
        e = self.e
        path = saved_dir(self.home) / f"{e['id']}.mp4"

        def progress(p: float, step: str) -> None:
            self._set(percent=round(p * 0.9 if step == "making" else 90 + p / 10, 1), step=step)

        def fetched() -> None:  # listed as ready now (Frigate's copy may stay a while: Export)
            self._set(force=True, file=str(path), length=(e["end"] - e["start"]) / e["speed"], stream="", state="ready", percent=100.0)

        Export(
            self.f,
            e["camera"],
            e["start"],
            e["end"],
            e["speed"],
            path,
            progress,
            made=lambda where: self._set(force=True, stream=where, length=(e["end"] - e["start"]) / e["speed"]),
            fetched=fetched,
            playing=self.playing,
            rate=SHARE,
        ).run()

    def _directed(self) -> None:
        """Each shot an export of its own (AT_ONCE at a time), then put end to end on the TV."""
        e = self.e
        shots = e["shots"]
        tmp = saved_dir(self.home) / f".{e['id']}.parts"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        done = [0.0] * len(shots)

        def one(i: int) -> Path | None:
            s = shots[i]

            def progress(p: float, step: str) -> None:
                done[i] = p * 0.8 / 100 if step == "making" else 0.8 + p * 0.2 / 100
                self._set(percent=round(90 * sum(done) / len(shots), 1))

            try:
                return Export(self.f, s["camera"], s["start"], s["end"], e["speed"], tmp / f"{i:04d}.mp4", progress).run()
            except Gone:
                raise
            except Exception as err:  # noqa: BLE001 - that shot left out
                self.log(f"shot {i} ({s['camera']} {clock(s['start'])}): {err}")
                return None
            finally:
                done[i] = 1.0

        try:
            with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
                parts = list(pool.map(one, range(len(shots))))
            got = [(s, p) for s, p in zip(shots, parts, strict=False) if p]
            if not got or len(got) < len(shots) / 2:
                raise RuntimeError(f"Frigate made only {len(got)} of its {len(shots)} shots.")
            self._set(force=True, percent=92.0, step="joining")
            path, kept = join(got, saved_dir(self.home) / e["id"], tmp)
            e.update(file=str(path), shots=kept, length=kept[-1]["at"] + kept[-1]["seconds"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def probe(path: Path) -> dict[str, Any]:
    """A video's {width, height, duration} (ffprobe)."""
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    j = json.loads(r.stdout)
    st = (j.get("streams") or [{}])[0]
    return {"width": st.get("width"), "height": st.get("height"), "duration": float((j.get("format") or {}).get("duration") or 0)}


def join(got: list[tuple[dict[str, Any], Path]], base: Path, tmp: Path) -> tuple[Path, list[dict[str, Any]]]:
    """The shots' videos end to end (copied, not encoded again: the Pi has no encoder): an MP4,
    or MPEG-TS when the cameras' sizes differ (it says each part's size as it comes). The file,
    and the shots with where each starts in it (at) and how long it lasts."""
    kept, at, sizes = [], 0.0, set()
    for s, p in got:
        info = probe(p)
        if info["duration"] <= 0:
            continue
        sizes.add((info["width"], info["height"]))
        kept.append(dict(s, at=round(at, 3), seconds=round(info["duration"], 3), part=str(p)))
        at += info["duration"]
    if not kept:
        raise RuntimeError("None of the shots could be read.")
    path = base.with_suffix(".mp4" if len(sizes) == 1 else ".ts")
    listing_file = tmp / "parts.txt"
    listing_file.write_text("".join(f"file '{k['part']}'\n" for k in kept))
    part = path.with_name(path.name + ".part")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing_file), "-c", "copy"]
        + (["-movflags", "+faststart", "-f", "mp4"] if path.suffix == ".mp4" else ["-f", "mpegts"])
        + [str(part)],
        capture_output=True,
        timeout=900,
        check=True,
    )
    os.replace(part, path)
    for k in kept:
        del k["part"]
    return path, kept


# ------------------------------------------------------------------ the directed timelapse
def activity(rows: list[dict[str, Any]], start: float, end: float) -> dict[str, list[tuple[float, float]]]:
    """Each camera's stretches with people or animals in them (Frigate's review items, PAD
    either side, those JOIN apart as one), within start to end."""
    raw: dict[str, list[tuple[float, float]]] = {}
    for r in rows:
        objs = {o.split("-verified")[0] for o in (r.get("data") or {}).get("objects") or []}
        s, e = r.get("start_time"), r.get("end_time")
        if not objs & LIVE or s is None or e is None:
            continue
        s, e = max(start, s - PAD), min(end, e + PAD)
        if e > s:
            raw.setdefault(r["camera"], []).append((s, e))
    out = {}
    for cam, iv in raw.items():
        iv.sort()
        merged = [iv[0]]
        for s, e in iv[1:]:
            if s - merged[-1][1] <= JOIN:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        out[cam] = merged
    return out


def direct(acts: dict[str, list[tuple[float, float]]], speed: int) -> list[dict[str, Any]]:
    """The shots, in time order: [{camera, start, end}]. It stays on a camera while someone's
    there (at most LONGEST_SHOT while another camera has someone too), cuts to a camera with
    someone when they leave (the one shown least lately), and leaves out the time nobody's on
    any. A shot lasts SHORTEST_SHOT of video at least; a camera's shots JOIN apart are one."""
    if not acts:
        return []
    shortest = SHORTEST_SHOT * speed
    t = min(iv[0][0] for iv in acts.values())
    last = max(iv[-1][1] for iv in acts.values())
    idx = {c: 0 for c in acts}
    shown = {c: -1.0 for c in acts}
    shots: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    def active(at: float) -> list[str]:
        out = []
        for c, iv in acts.items():
            while idx[c] < len(iv) and iv[idx[c]][1] <= at:
                idx[c] += 1
            if idx[c] < len(iv) and iv[idx[c]][0] <= at:
                out.append(c)
        return out

    def close(at: float) -> None:
        nonlocal cur
        if cur:
            cur["end"] = max(at, cur["start"] + shortest)
            shown[cur["camera"]] = cur["end"]
            shots.append(cur)
            cur = None

    while t < last:
        on = active(t)
        if cur and t < cur["start"] + shortest:
            pass  # (too short yet to cut)
        elif cur and cur["camera"] in on and (len(on) == 1 or t - cur["start"] < LONGEST_SHOT):
            pass
        elif not on:
            close(t)
            nxt = [iv[idx[c]][0] for c, iv in acts.items() if idx[c] < len(iv) and iv[idx[c]][0] > t]
            if not nxt:
                break
            t = max(t + STEP, min(nxt))
            continue
        else:
            others = [c for c in on if not cur or c != cur["camera"]] or on
            pick = min(others, key=lambda c: (shown[c], c))
            if not cur or pick != cur["camera"]:
                close(t)
                cur = {"camera": pick, "start": t}
        t += STEP
    close(min(t, last))
    joined: list[dict[str, Any]] = []
    for s in shots:
        if joined and joined[-1]["camera"] == s["camera"] and s["start"] - joined[-1]["end"] <= JOIN:
            joined[-1]["end"] = max(joined[-1]["end"], s["end"])
        elif joined and s["start"] < joined[-1]["end"]:  # (a short one stretched over the next)
            if s["end"] - joined[-1]["end"] >= shortest:
                joined.append(dict(s, start=joined[-1]["end"]))
        else:
            joined.append(dict(s))
    return [dict(s, start=int(s["start"]), end=int(round(s["end"]))) for s in joined]


def lasting(acts: dict[str, list[tuple[float, float]]]) -> dict[str, list[tuple[float, float]]]:
    """The stretches of LASTING or more (a walk past the camera is a blink sped up); all of them
    on a quiet day, when those come to less than QUIET."""
    long = {c: [(s, e) for s, e in iv if e - s >= LASTING] for c, iv in acts.items()}
    long = {c: iv for c, iv in long.items() if iv}
    return long if sum(e - s for iv in long.values() for s, e in iv) >= QUIET else acts


def directed_speed(acts: dict[str, list[tuple[float, float]]]) -> int:
    """The slowest keyframes speed that makes the day no more than about DIRECTED_LENGTH."""
    fast = [s for s in SPEEDS if s >= KEYFRAMES_FROM]
    for sp in fast:
        if sum(s["end"] - s["start"] for s in direct(acts, sp)) / sp <= DIRECTED_LENGTH * 1.3:
            return sp
    return fast[-1]


def plan_directed(
    rows: list[dict[str, Any]], start: float, end: float, labels: dict[str, str], day: datetime.date
) -> dict[str, Any] | None:
    """The directed timelapse's entry, its shots chosen (state making); None when nobody was on
    any camera."""
    acts = lasting(activity(rows, start, end))
    if not acts:
        return None
    speed = directed_speed(acts)
    shots = direct(acts, speed)
    if sum(s["end"] - s["start"] for s in shots) / speed < SHORTEST:
        return None
    e = new_entry("directed", "", "Every camera", start, end, speed, eid=directed_id(day))
    e["shots"] = [dict(s, label=labels.get(s["camera"]) or away.camera_name(s["camera"])) for s in shots]
    return e


def directed_window(now: float) -> tuple[datetime.date, float, float] | None:
    """Today's (day, start, end) once it's DIRECTED_HOUR."""
    day = datetime.date.fromtimestamp(now)
    end = midnight(day) + DIRECTED_HOUR * 3600
    return (day, midnight(day), end) if now >= end else None


def make_directed(
    f: Any, day: datetime.date, start: float, end: float, home: Path | None = None, log: Callable[[str], None] = print
) -> dict[str, Any] | None:
    """Make the day's directed timelapse here and now (couchbox-morning, couchbox-timelapse
    --directed); its entry, or None when there was nobody to show."""
    cfg = f.raw_config()
    labels = {n: away.camera_name(n, c.get("friendly_name") or "") for n, c in (cfg.get("cameras") or {}).items()}
    rows = f.review_rows(start, end, limit=5000)
    e = plan_directed(rows, start, end, labels, day)
    if not e:
        log(f"directed timelapse {day}: nobody on the cameras")
        return None
    log(f"directed timelapse {day}: {len(e['shots'])} shots at {e['speed']}x")
    write(e, home)
    t0 = time.monotonic()
    e = Maker(f, e, home, log).run()
    log(f"directed timelapse {day}: {e['state']} {e.get('error') or ''} ({time.monotonic() - t0:.0f}s)")
    return e


# ------------------------------------------------------------------ starting one in the background
def begin(
    camera: str,
    label: str,
    start: float,
    end: float,
    speed: int,
    home: Path | None = None,
    spawn: Callable[[list[str]], None] | None = None,
) -> dict[str, Any]:
    """Start making one (couchbox-timelapse --make ID, a unit of its own); its entry. The same
    one already kept or being made: that one."""
    e = new_entry("camera", camera, label, start, end, speed)
    old = read(e["id"], home)
    if old and old.get("state") == "ready" and os.path.exists(old.get("file") or ""):
        return old
    if old and old.get("state") == "making" and time.time() - float(old.get("updated") or 0) <= STALE:
        return old
    write(e, home)
    (spawn or _spawn)(["/usr/lib/couchbox/bin/couchbox-timelapse", "--make", e["id"]])
    return e


def retry(eid: str, home: Path | None = None, spawn: Callable[[list[str]], None] | None = None) -> dict[str, Any] | None:
    """Make a failed one again, in the background; its entry."""
    e = read(eid, home)
    if not e or e.get("state") != "failed":
        return e
    if e.get("kind") == "directed":
        e.update(state="making", percent=0.0, error="", stream="")
        write(e, home)
        day = datetime.date.fromtimestamp(e["start"]).isoformat()
        (spawn or _spawn)(["/usr/lib/couchbox/bin/couchbox-timelapse", "--directed", day])
        return e
    return begin(e["camera"], e.get("cameraLabel") or "", e["start"], e["end"], e["speed"], home, spawn)


def _spawn(cmd: list[str]) -> None:
    unit = f"couchbox-timelapse-{int(time.time() * 1000) % 10**9}"
    try:
        subprocess.run(
            ["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}", "-p", "Nice=10", "--", *cmd],
            capture_output=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


# ------------------------------------------------------------------ made up (screenshots)
def demo_saved(now: float | None = None) -> list[dict[str, Any]]:
    now = time.time() if now is None else now
    today = datetime.date.fromtimestamp(now)
    mid = midnight(today)
    y = midnight(today - datetime.timedelta(days=1))
    rows = [
        new_entry("camera", "backyard", "Backyard", now - 3 * 3600, now, 120),
        new_entry("directed", "", "Every camera", y, y + 17 * 3600, 60, eid=directed_id(today - datetime.timedelta(days=1))),
        new_entry("camera", "front_door", "Front door", y, mid, 600),
        new_entry("camera", "living_room", "Living room", y + 15 * 3600, y + 16 * 3600, 60),
        new_entry("camera", "driveway", "Driveway", y - 86400, y, 1200),
        new_entry("camera", "kitchen", "Kitchen", y - 2 * 86400 + 9 * 3600, y - 2 * 86400 + 12 * 3600, 120),
    ]
    rows[0].update(state="making", percent=46.0, made=now)
    rows[1].update(
        state="ready",
        file="demo:recording",
        made=y + 17 * 3600 + 200,
        shots=[
            {"camera": c, "label": lbl, "start": y + h * 3600, "end": y + h * 3600 + 900, "at": i * 15.0, "seconds": 15.0}
            for i, (c, lbl, h) in enumerate(
                [
                    ("stairs", "Stairs", 7.3),
                    ("backyard", "Backyard", 7.4),
                    ("living_room", "Living room", 8.3),
                    ("kitchen", "Kitchen", 14.4),
                ]
            )
        ],
    )
    rows[1]["length"] = 172
    for i, r in enumerate(rows[2:], 2):
        r.update(state="ready", file="demo:recording", made=y + 3600 * (20 - 6 * i))
    rows[4].update(state="failed", error="Frigate kept no recordings of that camera then.", file="")
    rows[3].update(state="making", percent=94.0, step="fetching", stream="demo:recording", file="")  # made: plays while it's saved
    return rows
