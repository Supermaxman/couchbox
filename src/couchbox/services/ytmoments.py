"""Source captions for the native player's Find a moment panel. Times stay on the TV."""

import html
import ipaddress
import math
import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

MAX_TRACK_BYTES = 4 * 1024 * 1024
MAX_QUERY = 160
MAX_CUES = 24
MAX_CHARS = 4000
STAMP = r"(?:(\d{2,6}):)?([0-5]\d):([0-5]\d)\.(\d{3})"
TIMING = re.compile(rf"^({STAMP})\s+-->\s+({STAMP})(?:\s|$)")
TAGS = re.compile(r"<[^>]*>")
WORDS = re.compile(r"[^\W_]+", re.UNICODE)
STOP = frozenset(
    "a an and are as at be by did do does for from he how i in is it of on or she that the they to was what when where which who why with".split()
)


@dataclass(frozen=True)
class Cue:
    start: int  # milliseconds in the original track
    end: int
    text: str


def _ms(parts):
    hours, minutes, seconds, millis = parts
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(millis)


def parse(source: str, automatic=False) -> list[Cue]:
    source = source.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not re.match(r"^WEBVTT(?:[ \t\n]|$)", source):
        return []
    cues = []
    previous = []
    previous_end = -1
    previous_had_words = False
    for block in re.split(r"\n{2,}", source):
        rows = block.strip("\n").split("\n")
        if not rows[0].strip() or rows[0].split(maxsplit=1)[0] in {"NOTE", "STYLE", "REGION", "WEBVTT"}:
            continue
        index = 0 if "-->" in rows[0] else 1  # optional cue identifier
        if len(rows) <= index or not (match := TIMING.match(rows[index].strip())):
            continue
        start, end = _ms(match.groups()[1:5]), _ms(match.groups()[6:10])
        if end <= start:
            continue
        lines = [" ".join(html.unescape(TAGS.sub("", row)).split()) for row in rows[index + 1 :]]
        lines = [line for line in lines if line]
        fresh = lines
        # YouTube's ASR puts the previous line above the new one and inserts short hold cues.
        # Ignore the carried lines only across touching/overlapping cues of this same track.
        word_timed = any(re.search(r"<(?:\d+:)?\d{2}:\d{2}\.\d{3}>", row) for row in rows[index + 1 :])
        carried = previous_end > start or word_timed or previous_had_words or len(lines) > 1 or end - start <= 20
        if automatic and previous_end >= start and previous and carried:
            for n in range(min(len(previous), len(lines)), 0, -1):
                if previous[-n:] == lines[:n]:
                    fresh = lines[n:]
                    break
        previous, previous_end, previous_had_words = lines, end, word_timed
        quote = " ".join(fresh)
        if WORDS.search(re.sub(r"\[[^\]]*\]|\([^)]*\)|[♪♫].*?[♪♫]", "", quote)):
            cues.append(Cue(start, end, quote))
    return sorted(cues, key=lambda c: c.start)


def literal(cues, query):
    needle = " ".join(query.split()).casefold()
    return [cue for cue in cues if needle in cue.text.casefold()] if needle else []


def shortlist(cues, query):
    """Search the full track. For small tracks the model can consider every caption."""
    if len(cues) <= MAX_CUES and sum(len(c.text) for c in cues) <= MAX_CHARS:
        return list(cues)
    terms = set(WORDS.findall(query.casefold()))
    terms = terms - STOP or terms
    hits = [terms.intersection(WORDS.findall(c.text.casefold())) for c in cues]
    frequency = Counter(t for words in hits for t in words)
    weights = {t: math.log1p(len(cues) / count) for t, count in frequency.items()}
    ranked = sorted((i for i, words in enumerate(hits) if words), key=lambda i: -sum(weights[t] for t in sorted(hits[i])))
    chosen = []
    remaining = MAX_CHARS
    for i in ranked:
        if len(cues[i].text) <= remaining:
            chosen.append(i)
            remaining -= len(cues[i].text)
            if len(chosen) == MAX_CUES:
                break
    return [cues[i] for i in sorted(chosen)]


def clock(ms):
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    prefix = f"{hours}:{minutes:02}" if hours else str(minutes)
    return f"{prefix}:{seconds:02}.{millis:03}"


SHARED_V4 = ipaddress.IPv4Network("100.64.0.0/10")
UNIQUE_LOCAL_V6 = ipaddress.IPv6Network("fc00::/7")


def home_address(value):
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address):
        return address == ipaddress.IPv6Address("::1") or address in UNIQUE_LOCAL_V6
    # RFC 1918 assigns private use by the first one or two octets. is_private
    # also includes documentation and special-purpose networks unsuitable for a model endpoint.
    first, second = address.packed[:2]
    private_use = first == 10 or (first == 172 and 16 <= second <= 31) or (first, second) == (192, 168)
    return private_use or address.is_loopback or address in SHARED_V4


def destination(config):
    try:
        url = urlsplit(config["voice.llm.url"])
        if not config["voice.llm.model"] or url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
            return ""
        if url.query or url.fragment or "%" in url.netloc or "\\" in url.netloc:
            return ""
        _ = url.port  # invalid configured port
        try:
            ipaddress.ip_address(url.hostname)
        except ValueError:
            # Match the HTTP connector's literal/hostname distinction before DNS. Its
            # resolver is bypassed for numeric and colon-containing names.
            hostname = url.hostname
            if not re.fullmatch(r"[A-Za-z0-9.-]+", hostname) or hostname.replace(".", "").isdigit():
                return ""
            return url.netloc
        return url.netloc if home_address(url.hostname) else ""
    except (ValueError, KeyError):
        return ""
