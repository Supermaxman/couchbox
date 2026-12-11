// Shared state & visual tokens for couchbox-immich: dark zinc palette matching Couchbox's TV apps
// (Option A left sidebar), 10-foot typography, dpr-aware image sizing, and async Python bridge.
pragma Singleton
import QtQuick

QtObject {
    id: app
    readonly property real dpr: Qt.application.screens.length ? Qt.application.screens[0].devicePixelRatio : 1
    function px(n) { return Math.ceil(n * dpr); }
    function sz(w, h) { return Qt.size(px(w), px(h)); }

    property real u: 1

    // ------------------------------------------------------------------ look
    readonly property color bg: "#09090b"
    readonly property color side: "#0f0f12"
    readonly property color panel: "#18181b"
    readonly property color panel2: "#27272a"
    readonly property color line: "#2c2c32"
    readonly property color text: "#fafafa"
    readonly property color text2: "#d4d4d8"
    readonly property color dim: "#a1a1aa"
    readonly property color faint: "#71717a"
    readonly property color accent: "#4285f4"
    readonly property color accentDark: "#1d4ed8"
    readonly property color focus: "#60a5fa"
    readonly property color alert: "#ef4444"
    readonly property color amberBg: "#2e210e"
    readonly property color amberLine: "#92621c"
    readonly property color amberText: "#fde09b"
    readonly property color greenBg: "#11291c"
    readonly property color greenLine: "#227044"
    readonly property color greenText: "#86efac"
    readonly property string font: "Inter"

    readonly property real edge: 56 * u
    readonly property real railW: 330 * u
    readonly property real radius: 14 * u
    readonly property real gap: 24 * u
    readonly property real ring: 4 * u

    readonly property real tTitle: 46 * u
    readonly property real tHead: 30 * u
    readonly property real tBody: 26 * u
    readonly property real tMeta: 22 * u
    readonly property real tSmall: 19 * u

    readonly property var intervals: [5, 8, 15, 30]

    function icon(name) { return Qt.resolvedUrl("icons/" + (name || "photo") + ".svg"); }

    function nextInterval(current) {
        const i = intervals.indexOf(current);
        return intervals[(i + 1) % intervals.length];
    }

    // ------------------------------------------------------------------ state
    property var status: ({})
    property var prefs: ({slideshowSeconds: 8, showInfo: true})
    property int memoryCount: 0

    // ------------------------------------------------------------------ back end (threads)
    property int nextId: 1
    property var waiting: ({})
    function call(op, args, done, fail) {
        const id = nextId++;
        waiting[id] = [done, fail];
        backend.call(id, op, JSON.stringify(args || {}));
    }
    property Connections replies: Connections {
        target: backend
        function onExpired(why) { app.signInNeeded(why); }
        function onReply(id, json) {
            const cb = app.waiting[id];
            delete app.waiting[id];
            if (!cb) return;
            let r = null;
            try { r = JSON.parse(json); } catch (e) { r = {error: "Immich sent something unexpected."}; }
            try {
                if (r && r.error) {
                    if (r.signin) app.signInNeeded(r.error);
                    else if (cb[1]) cb[1](r.error);
                } else if (cb[0]) cb[0](r);
            } catch (e) {}
        }
    }

    signal signInNeeded(string why)
    signal toast(string text)
}
