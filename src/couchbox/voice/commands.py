"""Local voice command parsing: exact playback controls and dictation-mode phrases.

Three layers keep assistant mode free of false captures while giving dictation mode and
offline fallback full local control:

  parse_playback(text) -> (action, argument) or None
    Exact post-transcription playback controls run locally with 0 LLM calls in both
    dictation and assistant modes:
      "pause" / "stop"                    ("pause", "")
      "play" / "resume" / "continue"      ("play", "")
      "skip ahead 30 seconds" / "rewind 2 minutes" / "restart"
                                          ("media", ("forward" | "back" | "restart", seconds))
      "volume up" / "volume up 3" / "turn it down 4" / "mute"
                                          ("tv", "volume_up" | "volume_down" | "mute")
                                          or ("tv", ("volume_up" | "volume_down", steps))

  parse(text, moments=True) -> (action, argument) or None
    Dictation mode (voice.mode = dictation): playback controls plus home/back, TV off,
    open <app>, search for ..., and Moments.

  parse_fallback(text) -> (action, argument) or None
    Strict non-playback single-intent commands safe to run automatically when the
    assistant model is unreachable/in cooldown and zero tools have executed yet.
"""

import re
from typing import Any

_MAX_SEEK_SECONDS = 3600
_MAX_VOLUME_STEPS = 20

_ONES = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_PAUSE = re.compile(r"^(?:please )?(?:pause|stop|hold on)(?: it| that| the video| playback)?$")
_PLAY = re.compile(r"^(?:please )?(?:play|resume|continue|unpause|keep playing)(?: it| that| the video| playback)?$")
_RESTART = re.compile(
    r"^(?:please )?(?:restart|start over|start from the beginning|from the beginning)(?: it| that| the video| playback)?$"
)
_SEEK_FWD_BARE = re.compile(r"^(?:please )?(?:skip ahead|skip forward|fast forward|jump ahead|jump forward)$")
_SEEK_FWD = re.compile(
    r"^(?:please )?(?:skip(?: ahead| forward)?|fast forward|forward|jump(?: ahead| forward)|go forward)(?: by)? (?P<dur>.+)$"
)
_SEEK_BACK_BARE = re.compile(r"^(?:please )?(?:rewind|skip back|skip backward|jump back|jump backward)$")
_SEEK_BACK = re.compile(r"^(?:please )?(?:rewind|skip back(?:ward)?|jump back(?:ward)?|go back(?:ward)?|back)(?: by)? (?P<dur>.+)$")
_MUTE = re.compile(r"^(?:please )?(?:mute|unmute)(?: the tv| it| the volume| audio| sound)?$")
_VOL_UP = re.compile(
    r"^(?:please )?(?:turn (?:it|the volume) up|turn up the volume|volume up|louder)"
    r"(?:(?: by)? (?P<n>[a-z0-9-]+)(?: steps?| clicks?| times?| notches?)?)?$"
)
_VOL_DOWN = re.compile(
    r"^(?:please )?(?:turn (?:it|the volume) down|turn down the volume|volume down|quieter|softer)"
    r"(?:(?: by)? (?P<n>[a-z0-9-]+)(?: steps?| clicks?| times?| notches?)?)?$"
)

_DICTATION_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"^(?:please )?(?:go )?(?:to the )?home(?: screen)?$"), "key", "home"),
    (re.compile(r"^(?:please )?(?:go )?back$"), "key", "back"),
    (re.compile(r"^(?:please )?(?:turn )?(?:off the tv|the tv off|tv off)$"), "tv", "off"),
]
_REMEMBER = re.compile(r"^(please )?(remember|save) (this|that|it|what'?s (on|playing))( one)? as (?P<name>.+)$")
_MOMENT = re.compile(r"^(please )?(play|start|put on) (?P<name>.+)$")
_STOP_MOMENT = re.compile(r"^(stop|end)( the)? moment$")
_OPEN = re.compile(r"^(open|launch|start|go to|switch to|show me)( the)? (?P<app>.+?)( app)?$")
_OPEN_STRICT = re.compile(r"^(?:please )?(?:open|launch|switch to|go to)(?: the)? (?P<app>.+?)(?: app)?$")
_SEARCH = re.compile(r"^(search( youtube)? for|search|find|look up|youtube) (?P<q>.+)$")

_CLAUSE_WORDS = re.compile(
    r"\b(?:and|then|but|also|because|for|about|with|from|to|at|tomorrow|today|yesterday|"
    r"alerts?|timeline|volume|percent|dark|repeat|loop|quiet|loud|dim|who|what|where|when|why)\b"
)
_DUR_UNIT_SEC = r"(?:s|sec|secs|second|seconds)"
_DUR_UNIT_MIN = r"(?:m|min|mins|minute|minutes)"
_DUR_UNIT_HR = r"(?:h|hr|hrs|hour|hours)"
_DUR_HALF_MIN = re.compile(r"^half(?: a)? minute$")
_DUR_AND_HALF = re.compile(rf"^(?P<n>[a-z0-9 -]+?) and a half {_DUR_UNIT_MIN}$")
_DUR_A_AND_HALF = re.compile(rf"^(?:a|one) {_DUR_UNIT_MIN} and a half$")
_DUR_MIN_SEC = re.compile(rf"^(?P<m>[a-z0-9 -]+?)\s*{_DUR_UNIT_MIN}(?: and)? (?P<s>[a-z0-9 -]+?)\s*{_DUR_UNIT_SEC}$")
_DUR_SINGLE = re.compile(rf"^(?P<n>[a-z0-9 .-]+?)\s*(?P<u>{_DUR_UNIT_SEC}|{_DUR_UNIT_MIN}|{_DUR_UNIT_HR})$")

_APP_ALIASES = {
    "youtube": "youtube",
    "secondtry": "2ndtry",
    "2ndtry": "2ndtry",
    "jellyfin": "jellyfin",
    "moviestv": "moviestv",
    "moviesandtv": "moviestv",
}


def normalize(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"[.!?,;:]+$", "", t)
    return re.sub(r"\s+", " ", t)


def _parse_number(raw: str, *, allow_float: bool = False) -> float | None:
    s = raw.strip().replace("-", " ")
    if not s:
        return None
    if re.fullmatch(r"\d+", s):
        return float(int(s))
    if allow_float and re.fullmatch(r"\d+\.\d+", s):
        return float(s)
    parts = s.split()
    if len(parts) == 1:
        if parts[0] in _ONES:
            return float(_ONES[parts[0]])
        if parts[0] in _TENS:
            return float(_TENS[parts[0]])
        return None
    if len(parts) == 2 and parts[0] in _TENS and parts[1] in _ONES and parts[1] not in ("a", "an"):
        return float(_TENS[parts[0]] + _ONES[parts[1]])
    return None


def _parse_duration(raw: str) -> int | None:
    """Parse an exact spoken duration ("30 seconds", "2 minutes", "half a minute") into seconds."""
    s = raw.strip()
    if not s:
        return None
    if _DUR_HALF_MIN.match(s):
        return 30
    if _DUR_A_AND_HALF.match(s):
        return 90
    m = _DUR_AND_HALF.match(s)
    if m:
        n = _parse_number(m.group("n"))
        if n is None or n < 1:
            return None
        secs = int(round(n * 60 + 30))
        return secs if 1 <= secs <= _MAX_SEEK_SECONDS else None
    m = _DUR_MIN_SEC.match(s)
    if m:
        mins = _parse_number(m.group("m"))
        secs_part = _parse_number(m.group("s"))
        if mins is None or secs_part is None or mins < 0 or secs_part < 0 or secs_part >= 60:
            return None
        secs = int(round(mins * 60 + secs_part))
        return secs if 1 <= secs <= _MAX_SEEK_SECONDS else None
    m = _DUR_SINGLE.match(s)
    if not m:
        return None
    n = _parse_number(m.group("n"), allow_float=True)
    if n is None or n <= 0:
        return None
    unit = m.group("u")
    mult = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
    secs = int(round(n * mult))
    return secs if 1 <= secs <= _MAX_SEEK_SECONDS else None


def _parse_volume_steps(raw: str | None) -> int | None:
    if raw is None:
        return 1
    n = _parse_number(raw)
    if n is None or n != int(n):
        return None
    k = int(n)
    return k if 1 <= k <= _MAX_VOLUME_STEPS else None


def parse_playback(text: str) -> tuple[str, Any] | None:
    """Exact post-transcription playback controls safe to run locally in assistant mode."""
    t = normalize(text)
    if not t:
        return None
    if _PAUSE.match(t):
        return "pause", ""
    if _PLAY.match(t):
        return "play", ""
    if _RESTART.match(t):
        return "media", ("restart", 0)
    if _SEEK_FWD_BARE.match(t):
        return "media", ("forward", 30)
    m = _SEEK_FWD.match(t)
    if m:
        secs = _parse_duration(m.group("dur"))
        if secs is not None:
            return "media", ("forward", secs)
    if _SEEK_BACK_BARE.match(t):
        return "media", ("back", 10)
    m = _SEEK_BACK.match(t)
    if m:
        secs = _parse_duration(m.group("dur"))
        if secs is not None:
            return "media", ("back", secs)
    if _MUTE.match(t):
        return "tv", "mute"
    for rx, action in ((_VOL_UP, "volume_up"), (_VOL_DOWN, "volume_down")):
        m = rx.match(t)
        if m:
            steps = _parse_volume_steps(m.group("n"))
            if steps is None:
                return None
            return ("tv", action) if steps == 1 else ("tv", (action, steps))
    return None


def parse(text: str, moments: bool = True) -> tuple[str, Any] | None:
    """Dictation-mode parser: exact playback controls plus home/back, TV off, open, search, Moments."""
    t = normalize(text)
    if not t:
        return None
    m = _REMEMBER.match(t)
    if m:
        return "remember", m.group("name").strip()
    if _STOP_MOMENT.match(t):
        return "stop_moment", ""
    pb = parse_playback(t)
    if pb:
        return pb
    m = _MOMENT.match(t)
    if moments and m and m.group("name") not in ("it", "that", "the video", "playback"):
        return "moment", m.group("name").strip()
    for rx, action, arg in _DICTATION_RULES:
        if rx.match(t):
            return action, arg
    m = _SEARCH.match(t)
    if m:
        return "search", m.group("q").strip()
    m = _OPEN.match(t)
    if m:
        return "open", m.group("app").strip()
    return None


def parse_fallback(text: str) -> tuple[str, Any] | None:
    """Strict non-playback single-intent commands safe for automatic offline fallback in assistant mode.

    Rejects multi-clause or modifier-bearing utterances so compound queries never execute partially.
    """
    t = normalize(text)
    if not t:
        return None
    if _STOP_MOMENT.match(t):
        return "stop_moment", ""
    for rx, action, arg in _DICTATION_RULES:
        if rx.match(t):
            return action, arg
    m = _OPEN_STRICT.match(t)
    if m:
        app = m.group("app").strip()
        if app and not _CLAUSE_WORDS.search(app):
            return "open", app
    m = _MOMENT.match(t)
    if m:
        name = m.group("name").strip()
        if name not in ("it", "that", "the video", "playback") and not _CLAUSE_WORDS.search(name):
            return "moment", name
    return None


def _app_key(name: str) -> str:
    s = re.sub(r"[^a-z0-9]", "", name.lower().replace("second", "2nd"))
    return _APP_ALIASES.get(s, s)


def match_app(spoken: str, names: list[str], *, strict: bool = False) -> str | None:
    """The app name the user meant ("you tube", "second try" -> "2nd Try").

    With strict=True, only exact normalized names (or known phonetic aliases) match;
    substring containment is disabled so compound phrases never hijack app opening.
    """
    s = _app_key(spoken)
    if not s:
        return None
    for n in names:
        if _app_key(n) == s:
            return n
    if strict:
        return None
    for n in names:
        k = _app_key(n)
        if k and (k in s or s in k):
            return n
    return None
