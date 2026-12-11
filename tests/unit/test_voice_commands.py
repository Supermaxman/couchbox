import pytest

from couchbox.voice import commands


@pytest.mark.parametrize(
    "text,want",
    [
        ("Pause.", ("pause", "")),
        ("stop the video", ("pause", "")),
        ("Keep playing", ("play", "")),
        ("go home", ("key", "home")),
        ("Back!", ("key", "back")),
        ("open YouTube", ("open", "youtube")),
        ("launch the twitch app", ("open", "twitch")),
        ("turn it up", ("tv", "volume_up")),
        ("quieter", ("tv", "volume_down")),
        ("turn off the TV", ("tv", "off")),
        ("search for cat videos", ("search", "cat videos")),
        ("youtube lofi beats", ("search", "lofi beats")),
        ("skip ahead 30 seconds", ("media", ("forward", 30))),
        ("rewind 2 minutes", ("media", ("back", 120))),
        ("go back 30 seconds", ("media", ("back", 30))),
        ("start over", ("media", ("restart", 0))),
        ("volume up 3", ("tv", ("volume_up", 3))),
        ("turn it down 4", ("tv", ("volume_down", 4))),
        ("what's the weather like", None),
        ("", None),
    ],
)
def test_parse(text, want):
    assert commands.parse(text) == want


@pytest.mark.parametrize(
    "text,want",
    [
        ("pause", ("pause", "")),
        ("Please pause the video.", ("pause", "")),
        ("stop", ("pause", "")),
        ("hold on", ("pause", "")),
        ("play", ("play", "")),
        ("resume", ("play", "")),
        ("unpause it", ("play", "")),
        ("continue playback", ("play", "")),
        ("restart", ("media", ("restart", 0))),
        ("start over", ("media", ("restart", 0))),
        ("start from the beginning", ("media", ("restart", 0))),
        ("restart the video", ("media", ("restart", 0))),
        ("skip ahead", ("media", ("forward", 30))),
        ("fast forward", ("media", ("forward", 30))),
        ("skip ahead 30 seconds", ("media", ("forward", 30))),
        ("skip forward 45s", ("media", ("forward", 45))),
        ("fast forward 2 minutes", ("media", ("forward", 120))),
        ("jump ahead 1 minute 30 seconds", ("media", ("forward", 90))),
        ("skip ahead half a minute", ("media", ("forward", 30))),
        ("fast forward a minute and a half", ("media", ("forward", 90))),
        ("skip ahead twenty five seconds", ("media", ("forward", 25))),
        ("skip ahead 1.5 minutes", ("media", ("forward", 90))),
        ("forward 15 seconds", ("media", ("forward", 15))),
        ("rewind", ("media", ("back", 10))),
        ("skip back", ("media", ("back", 10))),
        ("rewind 2 minutes", ("media", ("back", 120))),
        ("rewind 30 seconds", ("media", ("back", 30))),
        ("skip back 15s", ("media", ("back", 15))),
        ("go back 30 seconds", ("media", ("back", 30))),
        ("back 10 seconds", ("media", ("back", 10))),
        ("rewind half a minute", ("media", ("back", 30))),
        ("rewind two and a half minutes", ("media", ("back", 150))),
        ("volume up", ("tv", "volume_up")),
        ("turn it up", ("tv", "volume_up")),
        ("turn up the volume", ("tv", "volume_up")),
        ("louder", ("tv", "volume_up")),
        ("volume up 1", ("tv", "volume_up")),
        ("volume up 3", ("tv", ("volume_up", 3))),
        ("volume up by 4", ("tv", ("volume_up", 4))),
        ("turn the volume up three steps", ("tv", ("volume_up", 3))),
        ("turn it down 4", ("tv", ("volume_down", 4))),
        ("volume down two", ("tv", ("volume_down", 2))),
        ("quieter 2", ("tv", ("volume_down", 2))),
        ("softer 5", ("tv", ("volume_down", 5))),
        ("mute", ("tv", "mute")),
        ("unmute the TV", ("tv", "mute")),
        ("mute audio", ("tv", "mute")),
    ],
)
def test_parse_playback_exact(text, want):
    assert commands.parse_playback(text) == want


@pytest.mark.parametrize(
    "text",
    [
        "",
        "skip to where she tastes the bread",
        "skip to 12:30",
        "skip the intro",
        "skip ahead to the kitchen scene",
        "rewind to where they met",
        "pause and tell me who this actor is",
        "pause then rewind 30 seconds",
        "play and turn up the volume",
        "play pet music",
        "play pet music at 30 percent volume",
        "play Crumbs",
        "resume Crumbs",
        "open YouTube",
        "open YouTube and find pancakes",
        "open Jellyfin and play Crumbs",
        "show me the weather tomorrow",
        "show front door camera",
        "what's playing",
        "who is this guy?",
        "what did I miss?",
        "go back",
        "back",
        "go home",
        "turn off the TV",
        "stop the moment",
        "remember this as pet music",
        "volume up 50",
        "volume up 100",
        "set volume to 40 percent",
        "volume up and mute",
        "restart the TV",
        "restart Jellyfin",
        "skip ahead 0 seconds",
        "rewind 5 hours",
        "find where she tastes the bread",
        "search Jellyfin for Crumbs",
    ],
)
def test_parse_playback_never_false_captures(text):
    assert commands.parse_playback(text) is None, f"unexpected fast-path capture for {text!r}"


@pytest.mark.parametrize(
    "text,want",
    [
        ("go home", ("key", "home")),
        ("go back", ("key", "back")),
        ("turn off the TV", ("tv", "off")),
        ("stop the moment", ("stop_moment", "")),
        ("open YouTube", ("open", "youtube")),
        ("open second try", ("open", "second try")),
        ("play pet music", ("moment", "pet music")),
        ("open YouTube and find pancakes", None),
        ("open Jellyfin and play Crumbs", None),
        ("show me the weather tomorrow", None),
        ("play pet music at 30 percent volume", None),
        ("play pet music and dim the screen", None),
        ("find where she tastes the bread", None),
        ("search Jellyfin for Crumbs", None),
        ("who is this guy?", None),
    ],
)
def test_parse_fallback_is_strict(text, want):
    assert commands.parse_fallback(text) == want


@pytest.mark.parametrize(
    "spoken,strict,want",
    [
        ("you tube", False, "YouTube"),
        ("you tube", True, "YouTube"),
        ("second try", False, "2nd Try"),
        ("second try", True, "2nd Try"),
        ("nebula", True, "Nebula"),
        ("netflix", False, None),
        ("netflix", True, None),
        ("youtube and find pancakes", False, "YouTube"),
        ("youtube and find pancakes", True, None),
        ("weather tomorrow", True, None),
    ],
)
def test_match_app(spoken, strict, want):
    assert commands.match_app(spoken, ["YouTube", "2nd Try", "Nebula", "Twitch", "Weather"], strict=strict) == want
