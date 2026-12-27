"""The YouTube app's extras, as VacuumTube offers them, and their settings:

* SponsorBlock (sponsor.ajay.app): the parts of a video its viewers marked (a sponsor, a
  self-promotion...); the player skips the chosen kinds and says so, with an undo.
* DeArrow (the same people): titles and pictures its viewers wrote in place of clickbait.
* Return YouTube Dislike (returnyoutubedislikeapi.com): the dislike count YouTube hides.
* Hide Shorts: Shorts left out of the pages.
* H.264 only (VacuumTube's "h264ify"): the Pi decodes H.264 in hardware; off, other codecs too.

SponsorBlock and DeArrow are asked by the first 4 hex digits of the video id's SHA-256 (their
"privacy" API): the answer holds every video with that prefix and we pick ours, so the services
never learn which video plays. Return YouTube Dislike is asked by the id. Answers are kept for
the app's life (an hour at most). The settings are one file, ~/.local/share/couchbox-yt/settings.json
(the TV's, not a profile's).
"""

import hashlib
import json
import os
import tempfile
import threading
import time
from typing import Any

import requests
from urllib3.exceptions import ProtocolError

SPONSORBLOCK = "https://sponsor.ajay.app/api"
DEARROW_THUMB = "https://dearrow-thumb.ajay.app/api/v1/getThumbnail"
RYD = "https://returnyoutubedislikeapi.com/votes"
TIMEOUT = (5, 10)
KEEP = 3600

# SponsorBlock's kinds of segment, as its site names them (the player's toast says these)
CATEGORIES = {
    "sponsor": "Sponsor",
    "selfpromo": "Self-promotion",
    "interaction": "Interaction reminder",
    "intro": "Intro",
    "outro": "Endcards and credits",
    "preview": "Preview or recap",
    "hook": "Hook",
    "filler": "Filler",
    "music_offtopic": "Non-music part",
}
# YouTube TV's closed caption style options (Player → Settings → Captions → Caption style, and Settings → Captions)
CAPTION_STYLE_CHOICES: dict[str, tuple[str, ...]] = {
    "font": ("proportional_sans", "monospaced_sans", "proportional_serif", "monospaced_serif", "casual", "cursive", "small_caps"),
    "color": ("white", "yellow", "green", "cyan", "blue", "magenta", "red", "black"),
    "size": ("50", "75", "100", "150", "200", "300"),
    "text_opacity": ("25", "50", "75", "100"),
    "edge": ("none", "drop_shadow", "raised", "depressed", "uniform"),
    "bg_color": ("black", "white", "yellow", "green", "cyan", "blue", "magenta", "red"),
    "bg_opacity": ("0", "25", "50", "75", "100"),
    "window_color": ("black", "white", "yellow", "green", "cyan", "blue", "magenta", "red"),
    "window_opacity": ("0", "25", "50", "75", "100"),
}
CAPTION_STYLE_DEFAULTS: dict[str, str] = {
    "font": "proportional_sans",
    "color": "white",
    "size": "100",
    "text_opacity": "100",
    "edge": "none",
    "bg_color": "black",
    "bg_opacity": "75",
    "window_color": "black",
    "window_opacity": "0",
}
# VacuumTube's defaults: SponsorBlock on, skipping sponsors only; the rest off; H.264 only
DEFAULTS: dict[str, Any] = {
    "sponsorblock": True,
    "skip": {k: k == "sponsor" for k in CATEGORIES},
    "dearrow": False,
    "dislikes": False,
    "hide_shorts": False,
    "h264": True,
    # VacuumTube's other options, its defaults
    "block_continue": False,  # no "Video paused. Continue watching?" after a long autoplay
    "remove_superres": False,  # leave out YouTube's AI-upscaled ("Super resolution") formats
    "unlock_resolution": False,  # past 1080p (VP9/AV1, with H.264 only off)
    "pause_on_blur": False,  # pause when another window comes in front
    "remaining_time": False,  # the time left instead of the length
    "captions_always": True,  # captions on for every video, English first (VacuumTube's keep_captions)
    "caption_style": dict(CAPTION_STYLE_DEFAULTS),
    "previews": True,  # Home's focused card plays its video in its picture, without sound (YouTube's Previews)
    "autoplay": True,  # the next video plays by itself when one ends (YouTube's Autoplay next video)
    "restricted": False,  # YouTube's Restricted mode (InnerTube's safety mode) for every profile on this TV
    "parent_code": "",  # a parent code's hash: Restricted mode and the code itself change only with it
    # the TV's refresh rate to the video's: off | film (24 and 25 fps films only) | always. Off:
    # each switch blanks the TV for a second or two, too often for YouTube's short videos
    "match_rate": "off",
    "cast": True,  # the TV as a cast target for the YouTube phone app (couchbox-yt-cast, DIAL and the Lounge)
    # the guide's tabs: those YouTube's TV app lists, so all of it fits the screen; News and Sports when turned on
    "guide_tabs": {"music": True, "live": True, "movies": True, "gaming": True, "podcasts": True, "news": False, "sports": False},
}


VIEWING_KEYS = ("hide_shorts", "autoplay")


def _save_json(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=os.path.dirname(path), delete=False) as f:
        try:
            json.dump(data, f, indent=1)
            f.close()
            os.replace(f.name, path)
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)


class ViewingPreferences:
    """One local file per Google account, with a separate pair of overrides for each channel."""

    def __init__(self, data_dir):
        self.dir = data_dir
        self.guest = {}

    def path(self, account):
        digest = hashlib.sha256(account.encode()).hexdigest()
        return os.path.join(self.dir, f"viewing-{digest}.json")

    def _read(self, account):
        try:
            with open(self.path(account)) as f:
                channels = json.load(f)
            if not isinstance(channels, dict) or not all(
                isinstance(prefs, dict) and all(k in VIEWING_KEYS and isinstance(v, bool) for k, v in prefs.items())
                for prefs in channels.values()
            ):
                raise ValueError("invalid channel settings")
        except FileNotFoundError:
            return {}
        except (ValueError, OSError) as err:
            raise ValueError("Couldn’t read this account’s viewing preferences. Try selecting the viewer again.") from err
        return channels

    def get(self, profile):
        if not profile:
            return self.guest
        return self._read(profile["account"]).get(profile["id"], {})

    def set(self, profile, key, value):
        if key != "viewing.reset" and (key not in VIEWING_KEYS or not isinstance(value, bool)):
            raise ValueError("Unknown viewing preference.")
        if not profile:
            self.guest = {} if key == "viewing.reset" else {**self.guest, key: value}
            return self.guest
        channels = self._read(profile["account"])
        pid = profile["id"]
        if key == "viewing.reset":
            if pid not in channels:
                return {}
            del channels[pid]
        else:
            channels[pid] = {**channels.get(pid, {}), key: value}
        try:
            _save_json(self.path(profile["account"]), channels)
        except OSError as err:
            raise ValueError("Couldn’t save viewing preferences. Try the change again.") from err
        return channels.get(pid, {})

    def forget(self, account):
        try:
            os.remove(self.path(account))
        except FileNotFoundError:
            pass


class Settings:
    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, "settings.json")
        self.lock = threading.Lock()

    def get(self) -> dict[str, Any]:
        try:
            with open(self.path) as f:
                saved = json.load(f)
        except FileNotFoundError:
            saved = {}
        except (ValueError, OSError) as err:
            raise ValueError("Couldn’t read this TV’s settings. Try again.") from err
        if not isinstance(saved, dict) or any(
            key in saved and not isinstance(saved[key], type(DEFAULTS[key])) for key in ("parent_code", "restricted")
        ):
            raise ValueError("Couldn’t read this TV’s settings. Try again.")
        out = json.loads(json.dumps(DEFAULTS))
        for k, v in saved.items():
            if k == "skip" and isinstance(v, dict):
                out["skip"].update({c: bool(on) for c, on in v.items() if c in CATEGORIES})
            elif k == "guide_tabs" and isinstance(v, dict):
                tabs = {t: bool(on) for t, on in v.items() if t in DEFAULTS["guide_tabs"]}
                # every tab on: a file from when they all were by default (up to 0.40), nothing chosen
                if not all(tabs.get(t) for t in DEFAULTS["guide_tabs"]):
                    out["guide_tabs"].update(tabs)
            elif k == "caption_style" and isinstance(v, dict):
                for ck, cv in v.items():
                    if ck in CAPTION_STYLE_CHOICES and str(cv) in CAPTION_STYLE_CHOICES[ck]:
                        out["caption_style"][ck] = str(cv)
            elif k == "match_rate":
                out[k] = v if v in ("off", "film", "always") else DEFAULTS[k]
            elif k in DEFAULTS and isinstance(v, type(DEFAULTS[k])):
                out[k] = v
        return out

    def set(self, key: str, value: Any) -> dict[str, Any]:
        """key: a setting, or "skip.<category>"."""
        with self.lock:
            cur = self.get()
            if key.startswith("skip."):
                if key[5:] not in CATEGORIES:
                    raise ValueError(f"no SponsorBlock category {key[5:]}")
                cur["skip"][key[5:]] = bool(value)
            elif key.startswith("tab."):
                if key[4:] not in DEFAULTS["guide_tabs"]:
                    raise ValueError(f"no guide tab {key[4:]}")
                cur["guide_tabs"][key[4:]] = bool(value)
            elif key == "caption_style.reset":
                cur["caption_style"] = dict(CAPTION_STYLE_DEFAULTS)
            elif key.startswith("caption_style."):
                ck = key[14:]
                if ck not in CAPTION_STYLE_CHOICES:
                    raise ValueError(f"no caption style {ck}")
                sv = str(value)
                if sv not in CAPTION_STYLE_CHOICES[ck]:
                    raise ValueError(f"no caption style value {sv!r} for {ck}")
                cur["caption_style"][ck] = sv
            elif key == "match_rate":
                if value not in ("off", "film", "always"):
                    raise ValueError(f"no frame rate matching {value!r}")
                cur[key] = value
            elif key in DEFAULTS and not isinstance(DEFAULTS[key], dict):
                cur[key] = type(DEFAULTS[key])(value)
            else:
                raise ValueError(f"no setting {key}")
            # only the tabs that aren't at their default: a file with every tab on is an old one (get())
            tabs = {t: on for t, on in cur["guide_tabs"].items() if on != DEFAULTS["guide_tabs"][t]}
            try:
                _save_json(self.path, dict(cur, guide_tabs=tabs))
            except OSError as err:
                raise ValueError("Couldn’t save this TV’s settings. Try the change again.") from err
            return cur


def prefix(video_id: str) -> str:
    return hashlib.sha256(video_id.encode()).hexdigest()[:4]


class Extras:
    def __init__(self, session: requests.Session | None = None):
        self.s = session or requests.Session()
        self.s.headers.setdefault("User-Agent", "couchbox-yt (https://github.com/Supermaxman/couchbox)")
        self.cache: dict[str, tuple[float, Any]] = {}
        self.lock = threading.Lock()

    def _get(self, key, fetch):
        with self.lock:
            hit = self.cache.get(key)
        if hit and time.time() - hit[0] < KEEP:
            return hit[1]
        try:
            value = fetch()
        except requests.ConnectionError as err:
            # Idle for more than about five minutes (a long video), a kept connection is gone, and
            # that only shows once it's asked: "connection reset". Ask once more on a new one, with
            # the other idle ones closed. (No answer in time and no internet aren't ProtocolError.)
            if not (err.args and isinstance(err.args[0], ProtocolError)):
                raise
            self.s.close()
            value = fetch()
        with self.lock:
            if len(self.cache) > 500:
                self.cache.clear()
            self.cache[key] = (time.time(), value)
        return value

    # ------------------------------------------------------------------ SponsorBlock
    def segments(self, video_id: str) -> list[dict[str, Any]]:
        """[{category, label, start, end, action}] for the video, every category (the player picks
        which to skip; the bar shows them all). [] when there are none or the service is down."""

        def fetch():
            r = self.s.get(
                f"{SPONSORBLOCK}/skipSegments/{prefix(video_id)}",
                params={"categories": json.dumps(list(CATEGORIES)), "actionTypes": json.dumps(["skip", "mute"])},
                timeout=TIMEOUT,
            )
            if r.status_code == 404:  # nothing for this prefix
                return []
            r.raise_for_status()
            return r.json()

        try:
            data = self._get("sb:" + prefix(video_id), fetch)
        except (requests.RequestException, ValueError) as err:
            print(f"SponsorBlock: no answer ({type(err).__name__})", flush=True)
            return []
        return parse_segments(data, video_id)

    # ------------------------------------------------------------------ DeArrow
    def branding(self, video_id: str) -> dict[str, str]:
        """{title, thumb} from DeArrow for the video (either may be missing: keep YouTube's)."""

        def fetch():
            r = self.s.get(f"{SPONSORBLOCK}/branding/{prefix(video_id)}", timeout=TIMEOUT)
            if r.status_code == 404:
                return {}
            r.raise_for_status()
            return r.json()

        try:
            data = self._get("da:" + prefix(video_id), fetch)
        except (requests.RequestException, ValueError) as err:
            print(f"DeArrow: no answer ({type(err).__name__})", flush=True)
            return {}
        return parse_branding(data, video_id)

    # ------------------------------------------------------------------ Return YouTube Dislike
    def votes(self, video_id: str) -> dict[str, int]:
        """{likes, dislikes} (estimates), {} when the service doesn't know."""

        def fetch():
            r = self.s.get(RYD, params={"videoId": video_id}, timeout=TIMEOUT)
            if r.status_code in (400, 404):
                return {}
            r.raise_for_status()
            return r.json()

        try:
            data = self._get("ryd:" + video_id, fetch)
        except (requests.RequestException, ValueError) as err:
            print(f"Return YouTube Dislike: no answer ({type(err).__name__})", flush=True)
            return {}
        if not isinstance(data, dict) or "dislikes" not in data:
            return {}
        if not data.get("likes") and not data.get("dislikes") and not data.get("viewCount"):
            return {}  # a video it knows nothing about (it answers 0 and 0)
        return {"likes": int(data.get("likes") or 0), "dislikes": int(data.get("dislikes") or 0)}


def parse_segments(data: Any, video_id: str) -> list[dict[str, Any]]:
    """SponsorBlock's privacy answer (a list of videos) -> this video's segments, in order."""
    out = []
    for v in data if isinstance(data, list) else []:
        if v.get("videoID") != video_id:
            continue
        for s in v.get("segments") or []:
            seg, cat = s.get("segment") or [], s.get("category", "")
            if len(seg) != 2 or cat not in CATEGORIES or not seg[1] > seg[0]:
                continue
            out.append(
                {
                    "category": cat,
                    "label": CATEGORIES[cat],
                    "start": float(seg[0]),
                    "end": float(seg[1]),
                    "action": s.get("actionType", "skip"),
                }
            )
    return sorted(out, key=lambda s: s["start"])


def parse_branding(data: Any, video_id: str) -> dict[str, str]:
    """DeArrow's privacy answer ({id: {titles, thumbnails}}) -> {title, thumb} for this video: the
    best title that isn't the original (DeArrow's ">" marks one for auto-formatting), and a frame
    of the video as its picture when viewers chose one."""
    v = (data or {}).get(video_id) if isinstance(data, dict) else None
    if not isinstance(v, dict):
        return {}
    out: dict[str, str] = {}
    for t in v.get("titles") or []:  # DeArrow sends them best first
        if t.get("original") or (t.get("votes", 0) < 0 and not t.get("locked")):
            continue
        title = (t.get("title") or "").replace(">", "").strip()
        if title:
            out["title"] = title
            break
    for th in v.get("thumbnails") or []:
        if th.get("original") or (th.get("votes", 0) < 0 and not th.get("locked")):
            continue
        if th.get("timestamp") is not None:
            out["thumb"] = f"{DEARROW_THUMB}?videoID={video_id}&time={float(th['timestamp'])}"
            break
    return out


def hide_shorts(page: Any) -> Any:
    """A page (or a list of more cards) without Shorts: their cards, and shelves left empty."""
    if isinstance(page, dict) and "shelves" in page:
        shelves = []
        for s in page.get("shelves") or []:
            items = [i for i in s.get("items") or [] if i.get("type") != "short"]
            if items or s.get("refresh"):  # (Home's Refresh row has no cards)
                s = dict(s, items=items)
                if s.get("cluster"):
                    c = s["cluster"]
                    s["cluster"] = {k: dict(c[k], items=[i for i in c[k].get("items") or [] if i.get("type") != "short"]) for k in c}
                shelves.append(s)
        return dict(page, shelves=shelves)
    if isinstance(page, dict) and "items" in page:
        return dict(page, items=[i for i in page["items"] if i.get("type") != "short"])
    return page
