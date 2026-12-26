"""Playable streams for the YouTube app (couchbox-yt), through yt-dlp used as a library.

YouTube changes how its players get their stream addresses every few weeks (the signature and
"n" challenges in its player JavaScript, which clients work without proof-of-origin tokens), and
yt-dlp follows those changes within days. So rather than our own copy of that, this asks yt-dlp
for a video's formats and picks one the Pi plays well:

  * H.264 (avc1) up to 1080p60, as VacuumTube's "h264ify" did: the Pi 5 has no decoder for VP9 or
    AV1, and H.264 in software is far cheaper. AAC audio, stereo first (no Opus: webm is off too).
  * adaptive video and audio are separate addresses: mpv gets them joined into one EDL "file"
    (edl://...;!new_stream;...), which it opens as one video with both tracks.
  * live streams: the HLS playlists of that video and of the sound (an external audio track).
  * formats that play right away first: some clients' addresses only open once the ads that would
    have come first are over (yt-dlp's "available_at"); the visionOS client's HLS doesn't wait.

Where yt-dlp comes from, newest first: $COUCHBOX_YTDLP, /opt/couchbox/yt-dlp/yt-dlp (the official
release, a zip Python imports; couchbox-yt-dlp keeps it current), then any yt_dlp module Python
already has (Ubuntu's python3-yt-dlp, often months old). Since late 2025 yt-dlp needs a JavaScript
runtime for YouTube's challenges (its "EJS" scripts, bundled in the release zip): deno, node, bun
or QuickJS, found on the PATH or in /opt/couchbox. Without one yt-dlp still plays through a
client that needs no JavaScript (visionOS: HLS only), so videos start, with fewer formats.
"""

import html
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from typing import Any

YTDLP_ZIP = "/opt/couchbox/yt-dlp/yt-dlp"
# JavaScript runtimes yt-dlp can use, in yt-dlp's order of preference: (yt-dlp's name, programs)
RUNTIMES = (
    ("deno", ("/opt/couchbox/deno/deno", "deno")),
    ("node", ("/opt/couchbox/node/bin/node", "node", "nodejs")),
    ("bun", ("/opt/couchbox/bun/bun", "bun")),
    ("quickjs", ("qjs",)),
)
MAX_HEIGHT = 1080
_lock = threading.Lock()  # one extraction at a time: a YoutubeDL isn't made for threads
_ydl = None
_module = None


class Unavailable(RuntimeError):
    """The video can't be played (private, removed, members only, yt-dlp missing...)."""


class NotReady(Unavailable):
    """yt-dlp isn't on the box yet: a new box fetches it with its apps once it's online. The app
    says so with a spinner and asks again, rather than showing an error."""


# ------------------------------------------------------------------ yt-dlp
def add_path() -> None:
    """yt-dlp's release on Python's path (without importing it: its EJS scripts are enough for
    the challenge solver)."""
    for path in (os.environ.get("COUCHBOX_YTDLP"), YTDLP_ZIP):
        if path and os.path.exists(path):
            if path not in sys.path:
                sys.path.insert(0, path)
            return


def module():
    """The yt_dlp module (imported once), or None when there isn't one yet. Missing is checked
    again once its release turns up (a new box fetches it after the app has started)."""
    global _module
    if _module:
        return _module
    if _module is False and not any(p and os.path.exists(p) for p in (os.environ.get("COUCHBOX_YTDLP"), YTDLP_ZIP)):
        return None
    add_path()
    import importlib

    importlib.invalidate_caches()
    for p in (os.environ.get("COUCHBOX_YTDLP"), YTDLP_ZIP):
        sys.path_importer_cache.pop(p, None)  # a path that wasn't there yet is remembered as no-importer
    try:
        import yt_dlp

        _module = yt_dlp
    except ImportError:
        _module = False
    return _module or None


def js_runtimes() -> dict[str, dict[str, str]]:
    """{runtime: {"path": ...}} for each JavaScript runtime this box has, for yt-dlp."""
    found = {}
    for name, programs in RUNTIMES:
        for p in programs:
            path = (p if os.access(p, os.X_OK) else None) if os.path.isabs(p) else shutil.which(p)
            if path:
                found[name] = {"path": path}
                break
    return found


def about() -> dict[str, Any]:
    """What plays the videos, for the Settings page and the report: yt-dlp's version and where it
    came from, and the JavaScript runtime."""
    m = module()
    rts = js_runtimes()
    js = ""
    for name, cfg in rts.items():
        try:
            out = subprocess.run([cfg["path"], "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        js = f"{name} {out.splitlines()[0] if out else ''}".strip()
        break
    return {
        "ytdlp": m.version.__version__ if m else "",
        "ytdlpPath": os.path.dirname(os.path.dirname(m.__file__)) if m else "",
        "js": js,
    }


# The quick way, as a TV app asks: the TV and visionOS clients' /player calls only, with the TV's
# visitor data, without the watch webpage, the client configs or the /next call (the app has
# its own) that yt-dlp otherwise fetches first (~1 s of the ~1.3): ~0.2-0.5 s a video. The JS
# challenges are solved in node kept running (ytjs). yt-dlp's usual way is the fallback.
FAST_CLIENTS = ["tv_samsung", "visionos"]
_fast: dict[str, Any] = {}


def _downloader(visitor: str = ""):
    global _ydl
    m = module()
    if not m:
        raise NotReady("Getting YouTube ready…")
    from couchbox.services import ytjs

    ytjs.register()
    base = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "js_runtimes": js_runtimes()}
    if visitor:
        if visitor not in _fast:
            _fast.clear()
            args = {
                "skip": ["translated_subs"],
                "player_client": FAST_CLIENTS,
                "player_skip": ["webpage", "configs", "initial_data"],
                "visitor_data": [visitor],
            }
            _fast[visitor] = m.YoutubeDL(dict(base, extractor_args={"youtube": args}))
        return _fast[visitor]
    if _ydl is None:
        _ydl = m.YoutubeDL(dict(base, extractor_args={"youtube": {"skip": ["translated_subs"]}}))
    return _ydl


def extract(video_id: str, phases: Any = None, visitor: str = "") -> dict[str, Any]:
    """yt-dlp's information about a video (formats not chosen yet): the quick way with the TV's
    visitor data, else (or when that finds nothing to play) yt-dlp's usual way. phases
    (yttiming.Phases) hears yt-dlp's progress messages: when each step began."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    with _lock:
        if visitor:
            ydl = _downloader(visitor)
            ydl.params["logger"] = phases
            try:
                info = ydl.extract_info(url, download=False, process=False)
                if info.get("formats"):
                    return info
            except Exception:  # noqa: BLE001 - the usual way says why, if it fails too
                pass
            finally:
                ydl.params["logger"] = None
            if phases is not None:
                phases.marks.append((phases.marks[-1][0] if phases.marks else 0, "fallback"))
        ydl = _downloader()
        ydl.params["logger"] = phases
        try:
            return ydl.extract_info(url, download=False, process=False)
        except Exception as err:  # yt-dlp's DownloadError, ExtractorError, ...
            raise Unavailable(friendly(str(err))) from err
        finally:
            ydl.params["logger"] = None


# yt-dlp's errors as the TV says them (the first that matches)
FRIENDLY = (
    ("not a bot", "YouTube wants this TV to prove it isn't a bot right now. Try again in a few minutes."),
    ("Private video", "This video is private."),
    ("members-only", "This video is for the channel's members."),
    ("confirm your age", "This video is age-restricted."),
    ("not available in your country", "This video isn't available here."),
    ("Video unavailable", "This video isn't available."),
    ("live event will begin", "This live stream hasn't started yet."),
)


def friendly(msg: str) -> str:
    """What yt-dlp said, for the TV: a known reason in plain words, else its first line."""
    for needle, said in FRIENDLY:
        if needle.lower() in msg.lower():
            return said
    msg = msg.replace("ERROR: ", "")
    msg = msg.split("] ", 1)[-1] if msg.startswith("[") else msg
    return msg.split("\n")[0].split(" Use --cookies")[0][:200]


# ------------------------------------------------------------------ choosing formats
def _is_h264(f):
    return (f.get("vcodec") or "").startswith(("avc1", "h264"))


def _video_only(f):
    return (f.get("vcodec") or "none") != "none" and (f.get("acodec") or "none") == "none"


def _lines(f):
    h, w = f.get("height") or 0, f.get("width") or 0
    return min(h, w) if h and w else h


def _hls(f):
    # (unprocessed information has no "protocol" yet: the address says)
    url = f.get("url") or ""
    return (f.get("protocol") or "").startswith("m3u8") or "/hls_" in url or ".m3u8" in url


def ready(f: dict[str, Any], now: float | None = None) -> bool:
    """Whether YouTube serves this format now. Some clients' addresses only open once the ads that
    would have played first are over (yt-dlp's "available_at"; until then they answer 403)."""
    return (f.get("available_at") or 0) <= (time.time() if now is None else now) + 1


def upscaled(f: dict[str, Any]) -> bool:
    """YouTube's "Super resolution" (AI-upscaled) copy of a format."""
    note = (f.get("format_note") or "").lower()
    return "upscaled" in note or "super resolution" in note


def pick(
    formats: list[dict[str, Any]],
    h264: bool = True,
    max_height: int = MAX_HEIGHT,
    now: float | None = None,
    superres: bool = True,
    audio: str = "",
) -> tuple[dict | None, dict | None]:
    """(video, audio) formats to play: the best video at max_height or less (H.264 only when
    there is H.264 and h264 is on), and when it has no sound of its own, the best stereo AAC:
    in the video's own language, or in `audio` (a language of audio_tracks()) when asked.
    Formats that play now come first (rather than wait out ads that aren't shown), then quality,
    then plain downloads (DASH, "https") before HLS: they start faster and seek better."""
    formats = [f for f in formats if f.get("url") and (f.get("protocol") or "https") in ("https", "http", "m3u8", "m3u8_native")]
    # the short side counts: a Short's 1080x1920 is "1080p"
    videos = [f for f in formats if (f.get("vcodec") or "none") != "none" and _lines(f) <= max_height and (superres or not upscaled(f))]
    if h264 and any(_is_h264(f) for f in videos):
        videos = [f for f in videos if _is_h264(f)]
    if not videos:
        return None, None

    def vkey(f):
        return (ready(f, now), _lines(f), f.get("fps") or 0, not _hls(f), (f.get("acodec") or "none") != "none", f.get("tbr") or 0)

    video = max(videos, key=vkey)
    if not _video_only(video):
        return video, None
    # sound only (an HLS rendition's codec is unknown: None, unlike "none")
    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    if not audios:
        return video, None
    same = [f for f in audios if _hls(f) == _hls(video)]
    audios = same or audios
    if audio:
        audios = [f for f in audios if f.get("language") == audio] or audios

    def akey(f):
        codec = f.get("acodec") or ""
        note = (f.get("format_note") or "").lower()
        pref = f.get("language_preference")
        return (
            # the video's own language, never a dub (YouTube's auto-dubs: Arabic, Korean, ...):
            # yt-dlp marks the original 10 (the default 5, others -1) in DASH, but leaves its HLS
            # dubs unmarked (None), and these come before the original in its list
            "dubbed" not in note and (pref is None or pref >= 0),
            pref or 0,
            ready(f, now),
            codec.startswith("mp4a") or (_hls(f) and not codec),  # HLS audio renditions don't say (AAC)
            0 < (f.get("audio_channels") or 2) <= 2,
            "drc" not in (f.get("format_id") or ""),  # dynamic range compressed: the quiet copy
            # HLS: "Default, high" over "Default, low" (a live stream's), a video's itag 234 (AAC
            # 128k) over 233 (48k): yt-dlp gives those no bitrate, so the first listed won (233)
            "high" in note or str(f.get("format_id") or "").split("-")[0] == "234",
            f.get("abr") or f.get("tbr") or 0,
        )

    return video, max(audios, key=akey)


def _track_name(f: dict[str, Any]) -> str:
    """A sound track's name from its format_note: yt-dlp's "English (US) original (default),
    medium" or "Arabic, low" (DASH), "العربية - dubbed-auto" (HLS: the language's own name);
    from_player's "English (US) original"."""
    note = f.get("format_note") or ""
    if " - " in note and _hls(f):
        return note.split(" - ")[0]
    note = re.sub(r",\s*(low|medium|high|ultralow)$", "", note, flags=re.I)
    return note.replace(" (default)", "").strip()


def audio_tracks(formats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A video's sound in each language, when it has more than one (YouTube's auto-dubs), as
    YouTube's TV app lists them under Settings → Audio track: the original first, then the
    dubs by name. [{lang, name, original}], [] for one language."""
    tracks: dict[str, dict[str, Any]] = {}
    for f in formats:
        lang = f.get("language")
        if not lang or (f.get("vcodec") or "none") != "none" or f.get("acodec") == "none" or not f.get("url"):
            continue
        name = _track_name(f)
        original = (f.get("language_preference") or 0) >= 10 or "original" in (f.get("format_note") or "").lower()
        t = tracks.setdefault(lang, {"lang": lang, "name": name, "original": original})
        t["original"] = t["original"] or original
        if name and not _hls(f):  # DASH names are in English (HLS's in the language's own)
            t["name"] = name
    if len(tracks) < 2:
        return []
    return sorted(tracks.values(), key=lambda t: (not t["original"], t["name"].lower()))


def edl(*urls: str) -> str:
    """One mpv "file" from separate streams: edl://%len%url;!new_stream;%len%url."""
    parts = []
    for i, u in enumerate(urls):
        if i:
            parts.append("!new_stream")
        parts.append(f"%{len(u.encode())}%{u}")
    return "edl://" + ";".join(parts)


def playable(
    info: dict[str, Any], h264: bool = True, max_height: int = MAX_HEIGHT, superres: bool = True, lead: float = 0.0, audio: str = ""
) -> dict[str, Any]:
    """What MpvVideo plays for yt-dlp's information: {url, opts, live, width, height, ...}.
    lead: formats that open within this many seconds count as ready (the caller waits for them:
    "probe" is the address to try meanwhile)."""
    formats = info.get("formats") or []
    live = info.get("live_status") in ("is_live", "post_live") or bool(info.get("is_live"))
    video, audio = pick(formats, h264, max_height, now=time.time() + lead, superres=superres, audio=audio)
    if video is None:
        raise Unavailable("YouTube didn't offer a format this TV can play.")
    out = {
        "protocol": "hls" if _hls(video) else "dash" if audio else "https",
        "itags": [f.get("format_id") for f in (video, audio) if f],
        "live": live,
        "width": video.get("width") or 0,
        "height": video.get("height") or 0,
        "fps": video.get("fps") or 0,
        "vcodec": (video.get("vcodec") or "").split(".")[0],
        "acodec": ((audio or video).get("acodec") or "").split(".")[0],
        "audio": (audio or {}).get("language") or "",  # the sound's language (audio_tracks' lang)
        "opts": "",
    }
    if audio and live:
        # a live stream's video and sound playlists: the sound as an external track (an EDL is a
        # finite timeline; the master playlist made mpv open every variant first, ~20 s)
        out["url"] = video["url"]
        out["opts"] = f"audio-file=%{len(audio['url'].encode())}%{audio['url']}"
    elif audio:
        out["url"] = edl(video["url"], audio["url"])
    else:
        out["url"] = video["url"]
    if live:  # mpv calls a live stream unseekable: back into what it has read (its cache) and forward again
        out["opts"] = ",".join(x for x in (out["opts"], "force-seekable=yes") if x)
    # nothing that plays now: wait until it does (the player says so meanwhile)
    out["wait"] = max(0, round(max((f.get("available_at") or 0) for f in (video, audio) if f) - time.time(), 1))
    if out["wait"]:
        out["probe"] = video["url"]
        out["until"] = max((f.get("available_at") or 0) for f in (video, audio) if f)
    return out


def chapters(info: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"start": float(c.get("start_time") or 0), "title": c.get("title") or ""} for c in info.get("chapters") or [] if c.get("title")]


_WORD_AT = re.compile(r"<(\d+:\d\d:\d\d\.\d{3})>")
_C_TAG = re.compile(r"</?c(?:\.[\w.]+)?>")


def _vtt_secs(t: str) -> float:
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _vtt_stamp(x: float) -> str:
    h, ms = divmod(round(x * 1000), 3_600_000)
    m, ms = divmod(ms, 60_000)
    return f"{h:02d}:{m:02d}:{ms // 1000:02d}.{ms % 1000:03d}"


def rolling_vtt(text: str) -> str:
    """YouTube's generated captions as its apps show them: each word as it's spoken, under the
    line before. Their WebVTT gives every word its time (<00:00:01.300><c> word</c>), but mpv
    shows a cue's whole text from its start, up to seconds ahead of the speech; so each such cue
    becomes one per word. Captions without word times come back as they were."""
    if not _WORD_AT.search(text):
        return text
    blocks = re.split(r"\n\n+", text.replace("\r\n", "\n").strip("\n"))  # (a line of one space is a cue's blank line)
    out = [blocks[0]]
    for block in blocks[1:]:
        lines = block.split("\n")
        i = next((k for k, line in enumerate(lines) if "-->" in line), None)
        m = re.match(r"\s*(\S+)\s+-->\s+(\S+)(.*)", lines[i]) if i is not None else None
        body = lines[i + 1 :] if m else []
        if not m or not body or not _WORD_AT.search(body[-1]):
            out.append(_C_TAG.sub("", block))
            continue
        start, end, cue = _vtt_secs(m[1]), _vtt_secs(m[2]), m[3]
        above = [_C_TAG.sub("", line) for line in body[:-1] if line.strip()]
        parts = _WORD_AT.split(_C_TAG.sub("", body[-1]))  # [word, time, word, time, word...]
        words = [(start, parts[0])] + [(_vtt_secs(parts[k]), parts[k + 1]) for k in range(1, len(parts) - 1, 2)]
        said = ""
        for n, (at, word) in enumerate(words):
            said += word
            at = min(max(at, start), end)
            until = min(max(words[n + 1][0] if n + 1 < len(words) else end, at), end)
            if until > at:
                out.append(f"{_vtt_stamp(at)} --> {_vtt_stamp(until)}{cue}\n" + "\n".join([*above, said.strip()]))
    return "\n\n".join(out) + "\n"


LATE = 2.0  # seconds behind the speech: a video's own captions in time start before the words, broadcast ones 4 to 10 s after
_COMPARED = 20 * 60  # seconds of a video compared: a stream's hours of captions would take the Pi a second
_RUN = 4  # words


def _said(text: str) -> dict[tuple[str, ...], float]:
    """Every run of four words that occurs once in a caption track, and when it's shown."""
    words: list[tuple[float, str]] = []
    above: list[str] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        rows = block.strip("\n").split("\n")
        i = next((k for k, row in enumerate(rows) if "-->" in row), None)
        m = re.match(r"\s*(\d+:\d\d:\d\d\.\d{3})\s", rows[i]) if i is not None else None
        if not m:
            continue
        start = _vtt_secs(m[1])
        if start > _COMPARED:
            break
        shown = []
        for row in rows[i + 1 :]:
            line = html.unescape(re.sub(r"<[^>]*>", "", row)).strip()
            if not line:
                continue
            shown.append(line)
            if line in above:  # (carried over from the cue before, as rolling captions do)
                continue
            # a word may be cut in two, each part with its time (<00:00:02.034><c>S</c>): it counts from its first
            said, at = "", []
            for k, part in enumerate(_WORD_AT.split(re.sub(r"</?[a-z][^>]*>", "", row))):
                if k % 2:
                    start = _vtt_secs(part)
                else:
                    part = html.unescape(part)
                    said += part
                    at += [start] * len(part)
            words += [(at[w.start()], w[0].lower()) for w in re.finditer(r"[^\W_]+", said)]
        above = shown
    runs: dict[tuple[str, ...], float] = {}
    twice = set()
    for i in range(len(words) - _RUN + 1):
        run = tuple(w for _, w in words[i : i + _RUN])
        if run in runs:
            twice.add(run)
        runs[run] = words[i][0]
    return {run: at for run, at in runs.items() if run not in twice}


def late_by(own: str, spoken: str) -> float | None:
    """How many seconds a video's own captions run behind the speech, by YouTube's generated ones
    (which have each word's time); None when the two have too little in common to tell. A TV
    station's clips often carry the captions typed live for the broadcast, seconds late."""
    a, b = _said(own), _said(spoken)
    behind = [a[run] - b[run] for run in a.keys() & b.keys()]
    return round(statistics.median(behind), 1) if len(behind) >= 10 else None


def lines_apart(text: str) -> str:
    """Each line of a caption as a cue of its own, the bottom one first: mpv stacks them, and
    each gets its own box as YouTube draws them (one cue's lines share a box as wide as the
    longest). Blank lines (a line of one space) are left out."""
    blocks = re.split(r"\n\n+", text.replace("\r\n", "\n").strip("\n"))
    out = [blocks[0]]
    for block in blocks[1:]:
        lines = block.split("\n")
        i = next((k for k, line in enumerate(lines) if "-->" in line), None)
        body = [line for line in lines[i + 1 :] if line.strip()] if i is not None else []
        if len(body) < 2:
            out.append("\n".join(lines[: i + 1] + body) if i is not None else block)
            continue
        out += [f"{lines[i]}\n{line}" for line in reversed(body)]
    return "\n\n".join(out) + "\n"


LANG_NAMES = {
    "ar": "Arabic",
    "bn": "Bengali",
    "cs": "Czech",
    "da": "Danish",
    "de": "German",
    "el": "Greek",
    "en": "English",
    "es": "Spanish",
    "fi": "Finnish",
    "fr": "French",
    "he": "Hebrew",
    "hi": "Hindi",
    "hu": "Hungarian",
    "id": "Indonesian",
    "it": "Italian",
    "iw": "Hebrew",
    "ja": "Japanese",
    "ko": "Korean",
    "nl": "Dutch",
    "no": "Norwegian",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "sv": "Swedish",
    "th": "Thai",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
    "zh": "Chinese",
    "zh-Hans": "Chinese (Simplified)",
    "zh-Hant": "Chinese (Traditional)",
}


def _lang_name(code: str) -> str:
    clean = (code or "").removesuffix("-orig")
    return LANG_NAMES.get(clean) or LANG_NAMES.get(clean.split("-")[0]) or clean


def _is_vtt(t: dict[str, Any]) -> bool:
    """A track that is a WebVTT file: yt-dlp also lists HLS playlists of captions, often first."""
    return t.get("ext") == "vtt" and bool(t.get("url")) and not str(t.get("protocol") or "").startswith("m3u8")


def captions(info: dict[str, Any], want: tuple[str, ...] = ("en",)) -> list[dict[str, Any]]:
    """Captions to offer, as YouTube's TV app does: the video's own (every language), its
    automatic ones (whatever their language), and when nothing is in a wanted language, one
    translated to it by YouTube ("auto-translated"): [{lang, name, url, auto, translated}]
    (WebVTT, which mpv reads); the video's own first, the wanted languages first among them.
    One of its own that has a generated one in the same language names it too ("spoken", its
    url): what tells whether it runs late (late_by)."""
    out = []

    def vtt_of(tracks):
        return next((t for t in tracks or [] if _is_vtt(t)), None)

    def add(lang, vtt, auto, translated=False):
        name = vtt.get("name") or _lang_name(lang)
        if auto and not translated and "auto" not in name.lower():
            name = f"{name} (auto-generated)"
        out.append({"lang": lang, "name": name, "url": vtt["url"], "auto": auto, "translated": translated})

    for lang, tracks in (info.get("subtitles") or {}).items():
        vtt = vtt_of(tracks)
        if vtt and lang != "live_chat":
            add(lang, vtt, False)
    autos = info.get("automatic_captions") or {}
    # yt-dlp lists YouTube's automatic captions in every language it translates them to, the
    # spoken one as "xx-orig" (ours, from /player: the spoken one only, marked "orig")
    for lang, tracks in autos.items():
        vtt = vtt_of(tracks)
        if not vtt or vtt_of(autos.get(f"{lang}-orig")):  # (what's spoken is in "en-orig"; "en" may start with a dub's, translated)
            continue
        orig = lang.endswith("-orig") or vtt.get("orig")
        if orig or lang.split("-")[0] in want:
            spoken = lang.removesuffix("-orig")
            translated = (
                not orig
                and any(k.endswith("-orig") for k in autos)
                and not any(k.removesuffix("-orig").split("-")[0] == lang.split("-")[0] and k.endswith("-orig") for k in autos)
            )
            base_name = (vtt.get("name") or _lang_name(spoken)).removesuffix(" (Original)")
            add(spoken, dict(vtt, name=base_name + (" (auto-translated)" if translated else "")), True, translated)
    # nothing in a wanted language: YouTube's translation of a track that offers one (tlang)
    if not any(c["lang"].split("-")[0] in want for c in out):
        src = next((t for t in info.get("_tracks") or [] if t.get("translatable")), None)
        if src:
            name = _lang_name(want[0])
            out.append(
                {
                    "lang": want[0],
                    "name": f"{name} (auto-translated)",
                    "url": src["url"] + "&tlang=" + want[0],
                    "auto": True,
                    "translated": True,
                }
            )
    seen, uniq = set(), []
    for c in out:
        key = (c["lang"], c["auto"], c["translated"])
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    uniq.sort(key=lambda c: (c["auto"], c["lang"].split("-")[0] not in want, c["translated"], c["lang"]))  # the video's own first
    heard = {c["lang"].split("-")[0]: c for c in reversed(uniq) if c["auto"] and not c["translated"]}
    for c in uniq:
        if not c["auto"] and c["lang"].split("-")[0] in heard:
            c["spoken"] = heard[c["lang"].split("-")[0]]["url"]
    if uniq[12:] and uniq[0].get("spoken"):  # the first one's generated track stays, however many languages there are
        uniq[11:] = [next((c for c in uniq[11:] if c["url"] == uniq[0]["spoken"]), uniq[11])]
    return uniq[:12]


def translate_base(info: dict[str, Any]) -> str:
    """A translatable caption track's base WebVTT URL (without any tlang= parameter) so the player
    can request YouTube's auto-translation into any language ("Auto-translated"). "" when none."""
    from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

    def strip_tlang(url: str) -> str:
        u = urlparse(url)
        q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "tlang"]
        return urlunparse(u._replace(query=urlencode(q)))

    for t in info.get("_tracks") or []:
        if t.get("translatable") and t.get("url"):
            return strip_tlang(t["url"])
    for group in (info.get("subtitles") or {}, info.get("automatic_captions") or {}):
        for lang, tracks in group.items():
            if lang == "live_chat":
                continue
            vtt = next((t for t in tracks or [] if _is_vtt(t)), None)
            if vtt and "timedtext" in vtt["url"]:
                return strip_tlang(vtt["url"])
    return ""


def heights(formats: list[dict[str, Any]], h264: bool = True) -> list[int]:
    """The qualities to offer (the short side, as YouTube names them: 1080, 720...)."""
    vids = [f for f in formats if (f.get("vcodec") or "none") != "none" and f.get("url")]
    if h264 and any(_is_h264(f) for f in vids):
        vids = [f for f in vids if _is_h264(f)]
    return sorted({_lines(f) for f in vids if _lines(f) >= 144}, reverse=True)


def storyboard(formats: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The video's storyboard (the frames the bar shows while seeking): the largest of yt-dlp's
    "storyboard" formats (board()), and in "small" the smallest one, when there are more: the whole
    video in a sheet or two, so there's a picture while the marker moves too fast for the large ones."""
    boards = [
        b for f in formats if f.get("format_note") == "storyboard" or str(f.get("format_id", "")).startswith("sb") for b in [board(f)] if b
    ]
    if not boards:
        return None
    best, small = max(boards, key=lambda b: b["width"]), min(boards, key=lambda b: b["width"])
    return dict(best, small=small if small["width"] < best["width"] else None)


def board(f: dict[str, Any]) -> dict[str, Any] | None:
    """A storyboard format as {width, height, cols, rows, step, sheets: [{url, start, end}]} (each sheet
    a grid of cols x rows frames, in order, covering start..end seconds)."""
    if not f.get("fragments") or not f.get("columns") or not f.get("rows"):
        return None
    sheets, at = [], 0.0
    for frag in f["fragments"]:
        d = float(frag.get("duration") or 0)
        if not frag.get("url") or d <= 0:
            continue
        sheets.append({"url": frag["url"], "start": at, "end": at + d})
        at += d
    if not sheets:
        return None
    per = int(f["columns"]) * int(f["rows"])
    # seconds from one frame to the next: the last sheet holds only the frames that are left, so its
    # length says nothing (nor does the only sheet of a short video)
    step = 1 / float(f["fps"]) if f.get("fps") else (sheets[0]["end"] - sheets[0]["start"]) / per
    return {
        "width": int(f.get("width") or 0),
        "height": int(f.get("height") or 0),
        "cols": int(f["columns"]),
        "rows": int(f["rows"]),
        "step": step,
        "sheets": sheets,
    }


def protocol(url: str) -> str:
    return "hls" if "m3u8" in url or "/hls_" in url else "dash" if url.startswith("edl://") else "https"


def resolve(
    video_id: str,
    h264: bool = True,
    max_height: int = MAX_HEIGHT,
    superres: bool = True,
    info: dict[str, Any] | None = None,
    lead: float = 0.0,
    visitor: str = "",
    audio: str = "",
) -> dict[str, Any]:
    """Everything the player needs for a video: the stream (playable()) and what yt-dlp knows
    about it (title, channel, chapters, length, portrait for Shorts). info: yt-dlp's, from
    before (ytworker's cache); else it's asked for now."""
    from couchbox.services import yttiming

    t = time.monotonic()
    phases = yttiming.Phases()
    if info is None:
        info = extract(video_id, phases, visitor)
    took = yttiming.ms(t)
    out = playable(info, h264, max_height, superres, lead, audio)
    out.update(
        {
            "id": info.get("id") or video_id,
            "title": info.get("title") or "",
            "channel": info.get("channel") or info.get("uploader") or "",
            "channelId": info.get("channel_id") or "",
            "duration": float(info.get("duration") or 0),
            "chapters": chapters(info),
            "views": info.get("view_count") or 0,
            "likes": info.get("like_count") or 0,
            "timestamp": info.get("timestamp") or info.get("release_timestamp") or 0,
            "portrait": bool(out["height"] and out["width"] and out["height"] > out["width"]),
            "dvr": float(info.get("dvr") or 0),  # a live stream's DVR window (seconds), when it's played from its segments
            "behind": float(info.get("behind") or 0),
            "captions": captions(info),
            "translateBase": "" if out["live"] else translate_base(info),
            "storyboard": storyboard(info.get("formats") or []),
            "heights": [h for h in heights(info.get("formats") or [], h264) if h <= max(max_height, MAX_HEIGHT)],
            "maxHeight": max_height,
            "audios": [] if out["live"] else audio_tracks(info.get("formats") or []),
            "took": round(time.monotonic() - t, 2),
        }
    )
    spans = phases.spans(took)
    out["timing"] = dict(spans, extract=took, protocol=out["protocol"])
    return out


# ------------------------------------------------------------------ from our own /player call
def _codecs(mime: str) -> tuple[str, str]:
    """(vcodec, acodec) of 'video/mp4; codecs="avc1.4d401f"' (as yt-dlp names them)."""
    import re

    kind = mime.split("/")[0]
    codec = (re.search(r'codecs="([^"]+)"', mime) or [None, ""])[1].split(",")[0].strip()
    return (codec, "none") if kind == "video" else ("none", codec)


def _storyboard_formats(pr: dict[str, Any], duration: float) -> list[dict[str, Any]]:
    """The player response's storyboard spec as yt-dlp's storyboard formats (for storyboard())."""
    spec = (((pr.get("storyboards") or {}).get("playerStoryboardSpecRenderer") or {}).get("spec")) or ""
    parts = spec.split("|")
    if len(parts) < 2:
        return []
    base, out = parts[0], []
    for i, level in enumerate(parts[1:]):
        f = level.split("#")
        if len(f) < 8:
            continue
        w, h, count, cols, rows, interval = (int(x or 0) for x in f[:6])
        name, sigh = f[6], f[7]
        per = cols * rows or 1
        sheets = -(-count // per) if count else 0
        step = interval / 1000 if interval else (duration / count if count else 0)
        url = base.replace("$L", str(i)).replace("$N", name) + f"&sigh={sigh}"
        frags = [{"url": url.replace("$M", str(j)), "duration": step * min(per, count - j * per)} for j in range(sheets)]
        out.append(
            {
                "format_id": f"sb{i}",
                "format_note": "storyboard",
                "width": w,
                "height": h,
                "columns": cols,
                "rows": rows,
                "fps": 1 / step if step else 0,
                "fragments": frags,
                "url": frags[0]["url"] if frags else "",
                "vcodec": "none",
                "acodec": "none",
            }
        )
    return out


def hls_formats(master: str) -> list[dict[str, Any]]:
    """A live stream's HLS master playlist as yt-dlp's formats: each variant (its resolution, frame
    rate, codecs: with sound of its own or not) and each sound rendition."""
    import re

    def attrs(line: str) -> dict[str, str]:
        return {k: v.strip('"') for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', line.split(":", 1)[1])}

    out, lines = [], [ln.strip() for ln in master.splitlines()]
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-MEDIA:"):
            a = attrs(ln)
            if a.get("TYPE") == "AUDIO" and a.get("URI"):
                note = ("Default, " if a.get("DEFAULT") == "YES" else "") + (a.get("NAME") or "")
                out.append(
                    {
                        "format_id": f"hls-audio-{a.get('GROUP-ID', '')}",
                        "url": a["URI"],
                        "vcodec": "none",
                        "acodec": "mp4a.40.2",
                        "protocol": "m3u8_native",
                        "format_note": note,
                        "language_preference": 10 if a.get("DEFAULT") == "YES" else -1,
                    }
                )
        elif ln.startswith("#EXT-X-STREAM-INF:") and i + 1 < len(lines) and lines[i + 1].startswith("http"):
            a = attrs(ln)
            codecs = [c.strip() for c in a.get("CODECS", "").split(",") if c.strip()]
            w, _, h = a.get("RESOLUTION", "").partition("x")
            fps = float(a.get("FRAME-RATE") or 0)
            v = next((c for c in codecs if not c.startswith("mp4a")), "none")
            muxed = any(c.startswith("mp4a") for c in codecs) and not a.get("AUDIO")
            out.append(
                {
                    "format_id": f"hls-{h or '?'}p{round(fps) or ''}",
                    "url": lines[i + 1],
                    "vcodec": v,
                    "acodec": next(c for c in codecs if c.startswith("mp4a")) if muxed else "none",
                    "width": int(w) if w.isdigit() else None,
                    "height": int(h) if h.isdigit() else None,
                    "fps": fps or None,
                    "tbr": int(a.get("BANDWIDTH") or 0) / 1000,
                    "protocol": "m3u8_native",
                }
            )
    return out


def _deciphered(raw: list[dict[str, Any]], solve: Any) -> list[dict[str, Any]]:
    """An InnerTube answer's formats as yt-dlp's, each address deciphered (its signature and
    "n", solve(n, sig) -> ({n: answer}, {sig: answer})); those it can't are left out."""
    from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse, urlunparse

    pending = []
    for f in raw:
        if f.get("url"):
            url, s, sp = f["url"], "", ""
        else:
            c = parse_qs(f.get("signatureCipher") or f.get("cipher") or "")
            url, s, sp = (c.get("url") or [""])[0], (c.get("s") or [""])[0], (c.get("sp") or ["signature"])[0]
        if not url:
            continue
        n = (parse_qs(urlparse(url).query).get("n") or [""])[0]
        pending.append((f, url, s, sp, n))
    n_ans, sig_ans = solve([p[4] for p in pending if p[4]], [p[2] for p in pending if p[2]])
    formats = []
    for f, url, s, sp, n in pending:
        u = urlparse(url)
        q = parse_qsl(u.query, keep_blank_values=True)
        if n:
            if n not in n_ans:
                continue
            q = [(k, n_ans[n] if k == "n" else v) for k, v in q]
        if s:
            if s not in sig_ans:
                continue
            q.append((sp, sig_ans[s]))
        vcodec, acodec = _codecs(f.get("mimeType") or "")
        track = f.get("audioTrack") or {}
        formats.append(
            {
                "format_id": f"{f.get('itag')}" + ("-drc" if f.get("isDrc") else ""),
                "url": urlunparse(u._replace(query=urlencode(q))),
                "vcodec": vcodec,
                "acodec": acodec,
                "width": f.get("width"),
                "height": f.get("height"),
                "fps": f.get("fps"),
                "tbr": (f.get("bitrate") or 0) / 1000,
                "abr": (f.get("averageBitrate") or f.get("bitrate") or 0) / 1000 if vcodec == "none" else None,
                "audio_channels": f.get("audioChannels"),
                "format_note": f.get("qualityLabel") or track.get("displayName") or "",
                "language": (track.get("id") or "").split(".")[0] or None,
                "language_preference": (10 if track.get("audioIsDefault") else -1) if track else None,
            }
        )
    return formats


def from_player(pr: dict[str, Any], solve: Any, get: Any = None, live_behind: float | None = None) -> dict[str, Any]:
    """yt-dlp's information, as extract() gives it, from an InnerTube /player response (the TV
    client, signed in: no ads, so DASH opens at once): every format's address deciphered (its
    signature and "n", solve(n, sig) -> ({n: answer}, {sig: answer})). A live stream: its HLS,
    its DASH manifest, or else its adaptive formats through ytlive's server. Unavailable when it
    has nothing to play this way."""
    status = (pr.get("playabilityStatus") or {}).get("status")
    if status != "OK":
        raise Unavailable((pr.get("playabilityStatus") or {}).get("reason") or "YouTube won't play this video here.")
    vd = pr.get("videoDetails") or {}
    sd = pr.get("streamingData") or {}
    raw = (sd.get("adaptiveFormats") or []) + (sd.get("formats") or [])
    if (vd.get("isLive") or not raw) and sd.get("hlsManifestUrl") and get is not None and live_behind is None:
        # live: its HLS master playlist, the variants and the sound read from it (no challenges)
        r = get(sd["hlsManifestUrl"], timeout=(8, 20))
        formats = hls_formats(getattr(r, "text", "") or "")
        if not formats:
            raise Unavailable("no live variants: the usual way")
        return {
            "id": vd.get("videoId") or "",
            "title": vd.get("title") or "",
            "channel": vd.get("author") or "",
            "channel_id": vd.get("channelId") or "",
            "duration": 0.0,
            "live_status": "is_live",
            "is_live": True,
            "formats": formats,
            "subtitles": {},
            "automatic_captions": {},
        }
    if vd.get("isLive") and sd.get("dashManifestUrl") and live_behind is None:  # live, only as DASH: the manifest, to mpv
        return {
            "id": vd.get("videoId") or "",
            "title": vd.get("title") or "",
            "channel": vd.get("author") or "",
            "channel_id": vd.get("channelId") or "",
            "duration": 0.0,
            "live_status": "is_live",
            "is_live": True,
            "formats": [
                {
                    "format_id": "dash-live",
                    "url": sd["dashManifestUrl"],
                    "vcodec": "avc1",
                    "acodec": "mp4a.40.2",
                    "height": 1080,
                    "fps": 30,
                    "protocol": "https",
                }
            ],
            "subtitles": {},
            "automatic_captions": {},
        }
    # live from its adaptive formats: when it has nothing else, or to go back into its DVR window
    # (live_behind seconds behind the newest segment: mpv can't seek back far in the HLS)
    live_adaptive = bool(
        vd.get("isLive") and raw and (live_behind is not None or (not sd.get("hlsManifestUrl") and not sd.get("dashManifestUrl")))
    )
    if not live_adaptive and (vd.get("isLive") or vd.get("isLiveContent") and sd.get("hlsManifestUrl") or not raw):
        raise Unavailable("not a plain video (live): the usual way")
    formats = _deciphered(raw, solve)
    if live_adaptive:
        # live, its adaptive formats only (the TV's clients signed in): each one's segments,
        # one after another, from ytlive's server on this box (mpv reads them as one MP4)
        from couchbox.services import ytlive

        formats = [f for f in formats if not str(f["format_id"]).endswith("-drc")]
        seconds = next((float(f["targetDurationSec"]) for f in raw if f.get("targetDurationSec")), 5.0)
        window = next((float(f["maxDvrDurationSec"]) for f in raw if f.get("maxDvrDurationSec")), 0.0)
        local = ytlive.PROXY.group({f["format_id"]: f["url"] for f in formats}, seconds, behind=live_behind or 0.0, window=window)
        for f in formats:
            f["url"] = local[f["format_id"]]
            f["protocol"] = "http"  # (to 127.0.0.1)
        return {
            "id": vd.get("videoId") or "",
            "title": vd.get("title") or "",
            "channel": vd.get("author") or "",
            "channel_id": vd.get("channelId") or "",
            "duration": 0.0,
            "live_status": "is_live",
            "is_live": True,
            "formats": formats,
            "subtitles": {},
            "automatic_captions": {},
            "dvr": window,
            "behind": live_behind or 0.0,
        }
    duration = float(vd.get("lengthSeconds") or 0)
    subs: dict[str, list] = {}
    auto: dict[str, list] = {}
    tracks: list[dict[str, Any]] = []  # every track, for a translation when none is in English
    for t in ((pr.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get("captionTracks") or []:
        lang = t.get("languageCode") or ""
        name = "".join(r.get("text", "") for r in (t.get("name") or {}).get("runs") or []) or (t.get("name") or {}).get("simpleText", "")
        entry = {"ext": "vtt", "url": (t.get("baseUrl") or "") + "&fmt=vtt", "name": name}
        if t.get("kind") == "asr":
            entry["orig"] = True  # (the spoken language's: translations come by tlang)
        (auto if t.get("kind") == "asr" else subs).setdefault(lang, []).append(entry)
        tracks.append({"url": entry["url"], "translatable": bool(t.get("isTranslatable")), "asr": t.get("kind") == "asr"})
    return {
        "id": vd.get("videoId") or "",
        "title": vd.get("title") or "",
        "channel": vd.get("author") or "",
        "channel_id": vd.get("channelId") or "",
        "duration": duration,
        "view_count": int(vd.get("viewCount") or 0),
        "live_status": "not_live",
        "formats": formats + _storyboard_formats(pr, duration),
        "subtitles": subs,
        "automatic_captions": auto,
        "_tracks": tracks,
    }
