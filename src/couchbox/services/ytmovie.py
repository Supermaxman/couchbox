"""Match an explicitly selected native YouTube trailer using the TV's configured Seerr proxy."""

import re
import time
from urllib.parse import quote

from couchbox.services import movies

MAX_MOVIES = 5
DEADLINE = 8  # seconds from the viewer's press, including time waiting for a worker
UNAVAILABLE = "Couldn't reach the movie catalog. Try again later."
UNVERIFIED = "Couldn't verify this trailer in Movies & TV."
TRAILER = re.compile(
    r"(?:\s*[|:–—]\s*|\s+-\s+|\s+)(?:(?:official|international|final|first|new|red[ -]band)\s+)*"
    r"(?:teaser(?:\s+trailer)?|trailer)\b(?=\s*(?:$|[|–—(\[]|-\s|#?\d+\b|HD\b|4K\b))",
    re.I,
)


def search_title(title, video_id):
    """Use the movie name from 'Movie (year) | Official Trailer | Studio'. The key stays on the TV."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return ""
    marker = TRAILER.search(title)
    if not marker:
        return ""
    name = re.sub(r"\s*\((?:19|20)\d\d\)\s*$", "", title[: marker.start()].strip()).strip()
    if name.casefold() in {"official", "first", "final", "international", "new", "red band"}:
        return ""
    return name if 0 < len(name) <= 160 and name.isprintable() else ""


def match(query, video_id, current, deadline):
    """Return just the confirmed film, or None. An incomplete read cannot establish uniqueness."""

    def get(path):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not current():
            raise TimeoutError
        return movies.proxy_get("/seerr", timeout=min(3, remaining))(path)

    page = get("/search?query=" + quote(query, safe="") + "&page=1")
    rows = page["results"]
    pages = page["totalPages"]
    if not isinstance(rows, list) or type(pages) is not int or (rows and pages < 1) or pages < 0:
        raise ValueError("incomplete catalog search")
    if pages > 1 or page.get("totalResults", len(rows)) != len(rows):
        return None
    ids = set()
    for row in rows:
        if row["mediaType"] == "movie" and not row.get("adult"):
            tid = row["id"]
            if type(tid) is not int or not 0 < tid <= 2_147_483_647:  # Movies TitlePage's QML int
                raise ValueError("invalid movie ID")
            ids.add(tid)
    if len(ids) > MAX_MOVIES:
        return None

    found = None
    for tid in sorted(ids):
        detail = get(f"/movie/{tid}")
        if type(detail.get("id")) is not int or detail["id"] != tid:
            raise ValueError("incomplete movie detail")
        if detail.get("adult"):
            continue
        videos = detail["relatedVideos"]
        if not isinstance(videos, list):
            raise ValueError("incomplete movie videos")
        if any(v["site"] == "YouTube" and v["type"] in ("Trailer", "Teaser") and v["key"] == video_id for v in videos):
            title = detail["title"].strip()
            year = movies.year(detail["releaseDate"])
            if found or not title or not re.fullmatch(r"[0-9]{4}", year):
                return None
            found = {"id": tid, "title": title, "year": year}
    if time.monotonic() >= deadline or not current():
        raise TimeoutError
    return found
