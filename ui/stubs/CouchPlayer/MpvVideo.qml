// Stand-in for the libmpv video item when there's no GPU (off-screen screenshots): a gray
// frame whose position advances, with the same properties and functions.
import QtQuick

Rectangle {
    color: "#2a2a2a"
    property real position: 0
    property real duration: 0
    readonly property bool seekable: duration > 0 && hasFrame
    property bool paused: false
    property bool buffering: false
    property bool ended: false
    property var subtitles: [{id: 1, title: "English", lang: "en"}]
    property int subtitle: 0
    property string subTextValue: subtitle > 0 ? "And as we look closer at how it works,\nevery part clicks into place." : ""
    property string error: ""
    property bool hasFrame: false                 // the file's first picture drawn (a moment after it opens)
    function load(url, start) { ready = ""; previewing = false; position = start; duration = 3600; paused = false; ended = false; hasFrame = false; firstFrame.restart(); }
    function loadWith(url, start, opts) { load(url, start); }
    function loadLive(url) { position = 0; duration = 86400; paused = false; }
    function addSubtitle(url) {}
    function addSubtitleTrack(url, title) { subtitles = subtitles.concat([{id: subtitles.length + 1, title: title, lang: ""}]); subtitle = subtitles.length; }
    function setSpeed(s) {}
    function togglePause() { paused = !paused; }
    function setPaused(p) { paused = p; }
    property bool muted: false
    function toggleMute() { muted = !muted; return muted; }
    function seek(d) { position = Math.max(0, Math.min(duration, position + d)); if (position < duration) ended = false; }
    function seekToCue(p) { if (!seekable || p < 0 || p >= duration) return false; seekTo(p); return true; }
    function seekTo(p) { position = p; if (position < duration) ended = false; }
    function setSubtitle(s) { subtitle = s; }
    function stop() { hasFrame = false; firstFrame.stop(); position = 0; duration = 0; ended = false; }   // (nothing plays on)
    Timer { id: firstFrame; interval: 400; onTriggered: parent.hasFrame = true }
    function warmUp() {}
    property string ready: ""                      // preload()'s file, and whether preview() moves it
    property bool previewing: false
    property real readyAt: 0
    function preload(url, start, opts) { if (ready === url) return; ready = url; readyAt = start; previewing = false; position = start; duration = 3600; paused = true; hasFrame = false; }
    function preview(url) { if (!url || ready !== url) return false; previewing = true; paused = false; hasFrame = false; firstFrame.restart(); return true; }
    function endPreview() { if (previewing) { previewing = false; paused = true; position = readyAt; } }
    function cancelPreload() { ready = ""; previewing = false; }
    function videoInfo() { return "1920x1080@30 avc1"; }
    function subText() { return subTextValue; }
    function setLoop(on) {}
    function stats() { return {videoInfo: "1920x1080@30 avc1", vcodec: "h264", acodec: "aac", width: 1920, height: 1080, fps: 30, dropped: 0, cacheSec: 42.5, cacheMb: 18.4, speed: 1}; }
    function setRatePolicy(p) {}
    function setRateHold(on) {}
    function setSubtitleShown(on) {}
    function cacheTime() { return 0; }
    function setSubtitlePosition(p) {}
    function shutdown() {}
    Timer {
        interval: 1000; repeat: true; running: !parent.paused && parent.duration > 0 && !parent.ended
        onTriggered: { parent.position += 1; if (parent.position >= parent.duration) { parent.position = parent.duration; parent.ended = true; } }
    }
    Text { anchors.centerIn: parent; text: "video"; color: "#555"; font.pixelSize: 60 }
}
