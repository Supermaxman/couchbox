"""Paired phone / Home YouTube guest search, suggestions, and queue handlers for couchbox-phone.

Security and isolation invariants:
- couchbox-phone runs as root while couchbox-yt runs as the `tv` user.
- This module NEVER writes into ~tv/.local/share/couchbox-yt. It reads ~tv's settings.json
  read-only to follow the TV's Restricted mode setting, failing closed to Restricted (True)
  whenever settings.json cannot be safely read or parsed.
- Guest YouTube clients keep their own visitor/runtime files under /run/couchbox/phone/
  (paths.run() / "phone"), isolated per Restricted mode setting. They never sign in, never
  touch watch history or recent searches, never wake the TV, and never call used().
- Rate limits are separate from couchbox-phone's SEND_LIMIT so search autocomplete and queue
  reordering do not lock out Send to TV (/send).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

from couchbox import appctl, apps, home, paths, settings
from couchbox.services import youtube, ytextras

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
DURATION_RE = re.compile(r"^\d+(?::\d{1,2}){1,2}$")
VIEWS_RE = re.compile(r"\b(views?|watching)\b", re.IGNORECASE)
PUBLISHED_RE = re.compile(r"\b(ago|streamed|premiered|today|yesterday)\b", re.IGNORECASE)
BIDI_OVERRIDE = frozenset([*(chr(c) for c in range(0x202A, 0x202F)), *(chr(c) for c in range(0x2066, 0x206A)), "\ufeff"])

TITLE_MAX = 200
CHANNEL_MAX = 120
META_MAX = 80
QUERY_MAX = 100
MAX_RESULTS = 30
MAX_SUGGESTIONS = 10
MAX_SECONDS = 86400 * 7
QUEUE_BODY = 16384

SUGGEST_LIMIT = 120
SEARCH_LIMIT = 30
QUEUE_EDIT_LIMIT = 60

SUGGEST_TTL = 60.0
SUGGEST_CACHE_MAX = 128
SEARCH_TTL = 120.0
SEARCH_CACHE_MAX = 32

SUGGEST_TIMEOUT = (2.0, 3.0)
SEARCH_TIMEOUT = (3.0, 6.0)
QUEUE_IPC_TIMEOUT = 3.0

UNPLAYABLE_BADGE_RE = re.compile(
    r"\b(?:"
    r"ad|sponsored|paid promotion|buy|rent|try now|free with ads|"
    r"members only|members first|upcoming|premiere|paid|purchase|"
    r"primetime|youtube tv|subscription"
    r")\b",
    re.IGNORECASE,
)
UNPLAYABLE_DURATIONS = frozenset({"UPCOMING", "PREMIERE", "PREMIERES"})

_state_lock = threading.Lock()
_suggest_hits: list[float] = []
_search_hits: list[float] = []
_queue_edit_hits: list[float] = []
_suggest_cache: dict[tuple[bool, str], tuple[float, list[str]]] = {}
_search_cache: dict[tuple[bool, str], tuple[float, list[dict[str, Any]]]] = {}
_guest_clients: dict[bool, youtube.YouTube] = {}


def reset_state() -> None:
    """Clear in-memory rate limits, caches, and guest YouTube clients (for unit tests)."""
    with _state_lock:
        _suggest_hits.clear()
        _search_hits.clear()
        _queue_edit_hits.clear()
        _suggest_cache.clear()
        _search_cache.clear()
        for client in _guest_clients.values():
            try:
                client.pool.shutdown(wait=False, cancel_futures=True)
                client.s.close()
            except Exception:
                pass
        _guest_clients.clear()


def clean_text(value: Any, limit: int) -> str:
    """Drop control / bidi-override characters, collapse whitespace, and cap length."""
    if not isinstance(value, str):
        return ""
    chars: list[str] = []
    for ch in value:
        if ch in ("\n", "\r", "\t", "\u2028", "\u2029"):
            chars.append(" ")
        elif ch in BIDI_OVERRIDE or unicodedata.category(ch) == "Cc":
            continue
        else:
            chars.append(ch)
    return " ".join("".join(chars).split())[:limit].strip()


def youtube_native_enabled(config: dict[str, Any] | None = None) -> bool:
    """True when the YouTube tile is on the home row and uses Couchbox's native YouTube app."""
    try:
        cfg = settings.load() if config is None else config
        return bool(apps.youtube_native(cfg) and any(a.id == "youtube" for a in apps.home_row(cfg)))
    except Exception:
        return False


def status_features(config: dict[str, Any] | None = None) -> list[str]:
    """Supported phone-service features advertised in GET /status."""
    if youtube_native_enabled(config):
        return ["youtube.search", "youtube.queue"]
    return []


def tv_youtube_dir() -> Path:
    """The tv user's YouTube data directory (read-only from couchbox-phone)."""
    return home.tv_home() / ".local/share/couchbox-yt"


def read_restricted_mode() -> bool:
    """Read ~tv/.local/share/couchbox-yt/settings.json read-only; fail closed to True on error."""
    try:
        return bool(ytextras.Settings(str(tv_youtube_dir())).get()["restricted"])
    except (ValueError, OSError):
        return True


def guest_data_dir(restricted: bool) -> Path:
    """Isolated runtime data directory for couchbox-phone's guest YouTube client."""
    phone_dir = paths.run() / "phone"
    os.makedirs(phone_dir, mode=0o755, exist_ok=True)
    return phone_dir / ("youtube-restricted" if restricted else "youtube-guest")


def _guest_client(restricted: bool) -> youtube.YouTube:
    """Return a cached guest-only YouTube client isolated per Restricted mode setting."""
    with _state_lock:
        client = _guest_clients.get(restricted)
        data_dir = str(guest_data_dir(restricted))
        if client is not None and client.dir == data_dir:
            return client
        client = youtube.YouTube(
            data_dir=data_dir,
            client=youtube.TV_CLIENT,
            timeout=SEARCH_TIMEOUT,
        )
        client.restricted = restricted
        client.use_cache = False
        _guest_clients[restricted] = client
        return client


def _take_rate_slot(bucket: list[float], limit: int) -> bool:
    with _state_lock:
        now = time.monotonic()
        bucket[:] = [t for t in bucket if now - t < 60.0]
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def _cache_get(cache: dict[tuple[bool, str], tuple[float, Any]], key: tuple[bool, str], ttl: float) -> Any | None:
    with _state_lock:
        hit = cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < ttl:
            return hit[1]
        if hit is not None:
            cache.pop(key, None)
        return None


def _cache_put(cache: dict[tuple[bool, str], tuple[float, Any]], key: tuple[bool, str], value: Any, max_size: int) -> None:
    with _state_lock:
        cache.pop(key, None)
        while len(cache) >= max_size:
            cache.pop(next(iter(cache)))
        cache[key] = (time.monotonic(), value)


def parse_duration_seconds(value: Any) -> int | None:
    """Parse a card duration string like '12:34' or '1:05:56' into integer seconds, or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= MAX_SECONDS else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not DURATION_RE.fullmatch(text):
        return None
    secs = youtube.seconds(text)
    return secs if 0 <= secs <= MAX_SECONDS else None


def _is_unplayable_badge(badge: str) -> bool:
    low = badge.strip().lower()
    if not low:
        return False
    if low in youtube.AD_BADGES:
        return True
    return bool(UNPLAYABLE_BADGE_RE.search(low))


def is_unplayable_card(card: dict[str, Any]) -> bool:
    """True for ads, paid/rental/members-only content, upcoming premieres, and non-videos."""
    if not isinstance(card, dict):
        return True
    if card.get("type") not in ("video", "live"):
        return True
    if not VIDEO_ID_RE.fullmatch(str(card.get("id") or "")):
        return True
    if youtube.is_ad(card) or card.get("pay"):
        return True
    if any(_is_unplayable_badge(str(b)) for b in card.get("badges") or []):
        return True
    dur = str(card.get("duration") or "").strip().upper()
    if dur in UNPLAYABLE_DURATIONS:
        return True
    return False


def parse_meta_line(line: str) -> tuple[str | None, str | None]:
    """Extract (views, published) from a YouTube card metadata line like '1.2M views • 3 days ago'."""
    parts = [clean_text(p, META_MAX) for p in re.split(r"\s*[•·]\s*", line or "")]
    parts = [p for p in parts if p]
    views: str | None = None
    published: str | None = None
    leftover: list[str] = []
    for part in parts:
        if views is None and VIEWS_RE.search(part):
            views = part
        elif published is None and PUBLISHED_RE.search(part):
            published = part
        else:
            leftover.append(part)
    if published is None and views is not None and leftover:
        published = leftover[0]
    return views, published


def normalize_search_results(page: dict[str, Any], limit: int = MAX_RESULTS) -> list[dict[str, Any]]:
    """Flatten InnerTube search shelves into playable video/live result dicts."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for shelf in (page or {}).get("shelves") or []:
        if not isinstance(shelf, dict):
            continue
        if shelf.get("topics") or shelf.get("refresh"):
            continue
        if str(shelf.get("title") or "").strip().lower() == "shorts":
            continue
        for card in shelf.get("items") or []:
            if is_unplayable_card(card):
                continue
            vid = str(card["id"])
            if vid in seen:
                continue
            title = clean_text(card.get("title"), TITLE_MAX)
            if not title:
                continue
            lines = [clean_text(x, TITLE_MAX) for x in (card.get("lines") or []) if isinstance(x, str)]
            lines = [x for x in lines if x]
            explicit_channel = clean_text(card.get("channel"), CHANNEL_MAX)
            if explicit_channel:
                channel = explicit_channel
                meta_line = " • ".join(lines[1:] if lines and lines[0] == explicit_channel else lines)
            elif len(lines) >= 2:
                channel = lines[0][:CHANNEL_MAX].strip()
                meta_line = " • ".join(lines[1:])
            elif len(lines) == 1:
                parts = [p.strip() for p in re.split(r"\s*[•·]\s*", lines[0]) if p.strip()]
                if len(parts) >= 2 and not (VIEWS_RE.search(parts[0]) or PUBLISHED_RE.search(parts[0])):
                    channel = parts[0][:CHANNEL_MAX].strip()
                    meta_line = " • ".join(parts[1:])
                elif VIEWS_RE.search(lines[0]) or PUBLISHED_RE.search(lines[0]):
                    channel = ""
                    meta_line = lines[0]
                else:
                    channel = lines[0][:CHANNEL_MAX].strip()
                    meta_line = ""
            else:
                channel = ""
                meta_line = ""
            live = bool(card.get("live") or card.get("type") == "live")
            seconds = None if live else parse_duration_seconds(card.get("duration"))
            views, published = parse_meta_line(meta_line)
            seen.add(vid)
            results.append(
                {
                    "id": vid,
                    "title": title,
                    "channel": channel,
                    "seconds": seconds,
                    "live": live,
                    "published": published,
                    "views": views,
                }
            )
            if len(results) >= limit:
                return results
    return results


def _parse_query_param(raw_path: str) -> tuple[str | None, str | None]:
    qs = parse_qs(urlparse(raw_path).query, keep_blank_values=True)
    raw = (qs.get("q") or [""])[0]
    if not isinstance(raw, str):
        return None, "Type something to search for."
    raw = raw.strip()
    if not raw:
        return None, "Type something to search for."
    if len(raw) > QUERY_MAX:
        return None, f"Search text must be {QUERY_MAX} characters or fewer."
    cleaned = clean_text(raw, QUERY_MAX)
    if not cleaned:
        return None, "Type something to search for."
    return cleaned, None


def validate_video(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(raw, dict):
        return None, "Include a video to add to the queue."
    vid = raw.get("id")
    if not isinstance(vid, str) or not VIDEO_ID_RE.fullmatch(vid):
        return None, "Invalid YouTube video ID."
    raw_title = raw.get("title")
    if not isinstance(raw_title, str):
        return None, "Video title must be text."
    title = clean_text(raw_title, TITLE_MAX)
    raw_channel = raw.get("channel", "")
    if not isinstance(raw_channel, str):
        return None, "Video channel must be text."
    channel = clean_text(raw_channel, CHANNEL_MAX)
    live = raw.get("live", False)
    if not isinstance(live, bool):
        return None, "Video live flag must be true or false."
    raw_seconds = raw.get("seconds", None)
    if raw_seconds is None:
        seconds = None
    elif isinstance(raw_seconds, bool) or not isinstance(raw_seconds, int) or raw_seconds < 0 or raw_seconds > MAX_SECONDS:
        return None, "Video length must be a whole number of seconds or null."
    else:
        seconds = None if live else raw_seconds
    return {"id": vid, "title": title, "channel": channel, "seconds": seconds, "live": live}, None


def validate_queue_edit(body: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate a POST /youtube/queue JSON body into a couchbox-yt control-socket request."""
    if not isinstance(body, dict):
        return None, "Send a JSON object for queue changes."
    session = body.get("session")
    if not isinstance(session, str) or not HEX32_RE.fullmatch(session):
        return None, "Missing or invalid queue session."
    request_id = body.get("requestId")
    if not isinstance(request_id, str) or not HEX32_RE.fullmatch(request_id):
        return None, "Missing or invalid requestId."
    action = body.get("op")
    if action not in ("add", "move", "remove", "clear"):
        return None, "Unknown queue action."

    req: dict[str, Any] = {
        "op": "queueEdit",
        "action": action,
        "session": session,
        "requestId": request_id,
    }
    if action in ("add", "move"):
        before = body.get("before", None)
        if before is not None and (not isinstance(before, str) or not HEX32_RE.fullmatch(before)):
            return None, "Invalid queue position."
        req["before"] = before
    if action == "add":
        video, err = validate_video(body.get("video"))
        if err:
            return None, err
        req["video"] = video
    if action in ("move", "remove"):
        entry = body.get("entry")
        if not isinstance(entry, str) or not HEX32_RE.fullmatch(entry):
            return None, "Missing or invalid queue entry."
        req["entry"] = entry
    return req, None


def _empty_queue(reason: str, *, ok: bool = True, include_result: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": ok,
        "session": None,
        "canEdit": False,
        "reason": reason,
        "current": None,
        "entries": [],
    }
    if include_result:
        out["result"] = reason
    return out


def handle_get(handler: Any, path: str) -> None:
    """Handle paired GET /youtube/suggest, /youtube/search, and /youtube/queue."""
    if path == "/youtube/suggest":
        if not youtube_native_enabled():
            return handler.reply(409, {"ok": False, "result": "YouTube search needs Couchbox YouTube on the TV."})
        q, err = _parse_query_param(handler.path)
        if err or q is None:
            return handler.reply(400, {"ok": False, "result": err or "Type something to search for."})
        if not _take_rate_slot(_suggest_hits, SUGGEST_LIMIT):
            return handler.reply(429, {"ok": False, "result": "Too many suggestion requests. Wait a moment."})
        restricted = read_restricted_mode()
        cache_key = (restricted, q.lower())
        cached = _cache_get(_suggest_cache, cache_key, SUGGEST_TTL)
        if cached is not None:
            return handler.reply(200, {"ok": True, "suggestions": list(cached)})
        try:
            # Parity with couchbox-yt: YouTube.suggest() calls suggestqueries with TV client params.
            raw = _guest_client(restricted).suggest(q, timeout=SUGGEST_TIMEOUT)
        except (requests.RequestException, youtube.YouTubeError, OSError, ValueError):
            return handler.reply(503, {"ok": False, "result": "YouTube suggestions didn't answer."})
        suggestions: list[str] = []
        seen: set[str] = set()
        for item in raw or []:
            s = clean_text(item, TITLE_MAX)
            low = s.lower()
            if s and low not in seen:
                seen.add(low)
                suggestions.append(s)
                if len(suggestions) >= MAX_SUGGESTIONS:
                    break
        _cache_put(_suggest_cache, cache_key, suggestions, SUGGEST_CACHE_MAX)
        return handler.reply(200, {"ok": True, "suggestions": list(suggestions)})

    if path == "/youtube/search":
        if not youtube_native_enabled():
            return handler.reply(409, {"ok": False, "result": "YouTube search needs Couchbox YouTube on the TV."})
        q, err = _parse_query_param(handler.path)
        if err or q is None:
            return handler.reply(400, {"ok": False, "result": err or "Type something to search for."})
        if not _take_rate_slot(_search_hits, SEARCH_LIMIT):
            return handler.reply(429, {"ok": False, "result": "Too many searches. Wait a minute."})
        restricted = read_restricted_mode()
        cache_key = (restricted, q.lower())
        cached = _cache_get(_search_cache, cache_key, SEARCH_TTL)
        if cached is not None:
            return handler.reply(200, {"ok": True, "restricted": restricted, "results": list(cached)})
        try:
            page = _guest_client(restricted).search(q)
        except (requests.RequestException, youtube.YouTubeError, OSError, ValueError):
            return handler.reply(503, {"ok": False, "result": "YouTube didn't answer. Try again in a moment."})
        results = normalize_search_results(page, limit=MAX_RESULTS)
        _cache_put(_search_cache, cache_key, results, SEARCH_CACHE_MAX)
        return handler.reply(200, {"ok": True, "restricted": restricted, "results": list(results)})

    if path == "/youtube/queue":
        if not youtube_native_enabled():
            return handler.reply(409, {"ok": False, "result": "The queue needs Couchbox YouTube on the TV."})
        try:
            res = appctl.call("yt", {"op": "queueRead"}, timeout=QUEUE_IPC_TIMEOUT)
            if not isinstance(res, dict) or not isinstance(res.get("ok"), bool):
                raise ValueError("invalid queue reply")
        except appctl.NotRunning:
            return handler.reply(200, _empty_queue("Open Couchbox YouTube and play a video on the TV to use the queue."))
        except (OSError, ValueError, RuntimeError):
            return handler.reply(503, {"ok": False, "result": "The TV's YouTube app didn't answer."})
        if not res["ok"] and res.pop("unavailable", False):
            return handler.reply(503, {"ok": False, "result": res.get("result") or "The TV's YouTube app didn't answer."})
        return handler.reply(200 if res["ok"] else 503, res)


def handle_post(handler: Any, path: str) -> None:
    """Handle paired POST /youtube/queue."""
    if path != "/youtube/queue":
        return handler.reply(404, {"ok": False, "result": "Not found."})
    if handler.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
        return handler.reply(415, {"ok": False, "result": "Send JSON for queue changes."})
    try:
        size = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        size = -1
    if size < 0:
        return handler.reply(400, {"ok": False, "result": "Send a valid queue request."})
    if size > QUEUE_BODY:
        return handler.reply(413, {"ok": False, "result": "That queue request is too large."})
    if not _take_rate_slot(_queue_edit_hits, QUEUE_EDIT_LIMIT):
        return handler.reply(429, {"ok": False, "result": "Too many queue changes. Wait a minute."})
    try:
        body = json.loads(handler.rfile.read(size) or b"{}")
    except ValueError:
        return handler.reply(400, {"ok": False, "result": "Send valid JSON for queue changes."})
    req, err = validate_queue_edit(body)
    if err or req is None:
        return handler.reply(400, {"ok": False, "result": err or "Invalid queue change."})
    if not youtube_native_enabled():
        return handler.reply(409, {"ok": False, "result": "Managing the queue needs Couchbox YouTube on the TV."})
    try:
        res = appctl.call("yt", req, timeout=QUEUE_IPC_TIMEOUT)
        if not isinstance(res, dict) or not isinstance(res.get("ok"), bool):
            raise ValueError("invalid queue reply")
    except appctl.NotRunning:
        return handler.reply(
            409,
            _empty_queue("Open Couchbox YouTube and play a video on the TV to use the queue.", ok=False, include_result=True),
        )
    except (OSError, ValueError, RuntimeError):
        return handler.reply(503, {"ok": False, "result": "The TV's YouTube app didn't answer."})
    status = 200 if res["ok"] else 503 if res.pop("unavailable", False) else 409
    print(f"{handler.client_address[0]} /youtube/queue {req['action']} {status}", flush=True)
    return handler.reply(status, res)
