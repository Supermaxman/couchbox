"""Trailer lookup only uses one complete Seerr search and exact video keys on movie details."""

import time

import pytest

from couchbox.services import ytmovie

VIDEO = "ExampleTrl2"


@pytest.mark.parametrize(
    ("title", "query"),
    [
        ("Marcel the Shell with Shoes On | Official Trailer HD | A24", "Marcel the Shell with Shoes On"),
        ("The Fabelmans - Official Trailer [HD]", "The Fabelmans"),
        ("Dune: Part Two (2024) — Official Teaser", "Dune: Part Two"),
        ("Arrival Trailer #2", "Arrival"),
        ("Trailer Park Boys: The Movie – Official Teaser Trailer", "Trailer Park Boys: The Movie"),
        ("Boat Trailer Repair", ""),
        ("Official Trailer", ""),
        ("Arrival | An interview", ""),
    ],
)
def test_only_the_movie_name_from_the_original_title(title, query):
    assert ytmovie.search_title(title, VIDEO) == query
    assert ytmovie.search_title(title, "incomplete") == ""


@pytest.fixture
def catalog(monkeypatch):
    calls = []
    search = "/search?query=Arrival&page=1"
    rows = [{"mediaType": "movie", "id": tid} for tid in (10547, 329865, 329865)]
    rows += [{"mediaType": "tv", "id": 9}, {"mediaType": "movie", "adult": True, "id": 12}]
    data = {
        search: {"results": rows, "totalPages": 1, "totalResults": len(rows)},
        "/movie/10547": {"id": 10547, "relatedVideos": []},
        "/movie/329865": {
            "id": 329865,
            "title": "Arrival",
            "releaseDate": "2016-11-10",
            "relatedVideos": [
                {"site": "YouTube", "type": "Trailer", "key": "ExampleTrl1"},
                {"site": "YouTube", "type": "Teaser", "key": VIDEO},
                {"site": "YouTube", "type": "Trailer", "key": VIDEO},
            ],
        },
    }

    def proxy(prefix, timeout):
        assert prefix == "/seerr" and 0 < timeout <= 3

        def get(path):
            calls.append(path)
            return data[path]

        return get

    monkeypatch.setattr(ytmovie.movies, "proxy_get", proxy)
    return data, calls, search


def lookup(key=VIDEO):
    return ytmovie.match("Arrival", key, lambda: True, time.monotonic() + 8)


def test_unique_film_even_with_multiple_exact_videos(catalog):
    data, calls, search = catalog
    data["/movie/10547"]["relatedVideos"] = [
        {"site": "YouTube", "type": "Clip", "key": VIDEO},
        {"site": "Vimeo", "type": "Trailer", "key": VIDEO},
    ]
    assert lookup() == {"id": 329865, "title": "Arrival", "year": "2016"}
    assert calls == [search, "/movie/10547", "/movie/329865"]
    assert lookup(VIDEO.lower()) is None
    assert lookup("ExampleFan3") is None
    data["/movie/10547"].update(title="The Arrival", releaseDate="1996-05-31", relatedVideos=data["/movie/329865"]["relatedVideos"])
    assert lookup() is None


def test_unchecked_candidates_never_allow_an_open(catalog):
    data, calls, search = catalog
    data[search]["totalPages"] = 2
    assert lookup() is None and calls == [search]
    data[search]["totalPages"] = 1
    data[search]["results"] += [{"id": n, "mediaType": "movie"} for n in range(1, 5)]
    data[search]["totalResults"] = len(data[search]["results"])
    assert lookup() is None and calls == [search, search]
    data[search]["results"] = [{"mediaType": "movie", "id": 329865}, {"mediaType": "movie", "id": 400000}]
    data[search]["totalResults"] = 2
    with pytest.raises(KeyError):  # candidate after the exact match is missing
        lookup()
    data["/movie/400000"] = {"id": 123, "relatedVideos": []}
    with pytest.raises(ValueError, match="movie detail"):
        lookup()


def test_cancel_or_deadline_stops_before_next_read(catalog, monkeypatch):
    _, calls, search = catalog
    with pytest.raises(TimeoutError):
        ytmovie.match("Arrival", VIDEO, lambda: not calls, time.monotonic() + 8)
    assert calls == [search]
    calls.clear()
    monkeypatch.setattr(ytmovie.time, "monotonic", lambda: 9 if calls else 0)
    with pytest.raises(TimeoutError):
        ytmovie.match("Arrival", VIDEO, lambda: True, 8)
    assert calls == [search]
