// YouTube's shared state: the look (YouTube's TV app: near-black, white focus, red progress,
// Roboto), the back end (couchbox.services.youtube / ytstream, on threads) and small helpers.
// Sizes are the TV app's at 1920x1080, times u (Main sets height / 1080).
pragma Singleton
import QtQuick

QtObject {
    id: y
    // Image sizes in real pixels: the TV may run scaled (QT_SCALE_FACTOR 1.5), and Qt decodes an
    // Image at its sourceSize as given, so logical sizes come out soft. sourceSize: Y.sz(width, height)
    readonly property real dpr: Qt.application.screens.length ? Qt.application.screens[0].devicePixelRatio : 1
    function px(n) { return Math.ceil(n * dpr); }
    function sz(w, h) { return Qt.size(px(w), px(h)); }

    property real u: 1
    property var video: null                  // the one MpvVideo (Main): it lives as long as the app
    property Item playbackOwner: null         // only this page controls or observes the shared mpv stream
    property var profile: null                // who's watching: {id, account, name, handle, photo, premium}, null: a guest
    readonly property bool signedIn: !!profile
    readonly property string viewerId: profile ? profile.id : ""
    onViewerIdChanged: clearViewerQueues()
    property bool videoSide: false            // the player's side panel is open: the video sits to its left
    property real openedW: bigW               // the width of the card a video was opened from (its picture's size)
    readonly property rect sideRect: Qt.rect(54 * u, 219 * u, 1146 * u, 1146 * u * 9 / 16)   // ... there
    // motion: one set of timings and YouTube TV's deceleration curve for the whole app
    readonly property int tFocus: 150         // the focus moving between rows, a row's colours
    readonly property int tPanel: 240         // a panel opening beside the video, the video moving
    readonly property int tMenu: 200          // the card menu opening, guide opening
    readonly property int tPage: 180          // page and section transitions
    readonly property int tOut: 140           // anything closing (faster than it opened)
    readonly property var curve: [0.2, 0, 0, 1, 1, 1]   // YouTube TV's deceleration bezier
    property rect videoRect: Qt.rect(0, 0, 0, 0)   // somewhere else entirely (Shorts: upright, mid-screen)
    property Item previewCard: null           // Home's card whose video moves in its picture now
    property var queue: []                    // the viewer's manual additions, kept when a playlist closes
    readonly property string playQueueLabel: queue.length ? "Play queue (" + queue.length + ")" : ""
    signal playQueue()
    property var playlist: null               // remaining playlist videos; [] while its last video plays
    readonly property bool queueAuto: playlist !== null
    signal clearViewerQueues()
    onClearViewerQueues: { queue = []; playlist = null; }
    // a video from a playlist: the playlist's next videos play after it, in order
    function playList(after, it) {
        playlist = (after || []).filter(x => x.type === "video" || x.type === "live");
        open(it);
    }
    property bool shot: false                 // --shot: still (no blinking caret)
    // the TV's settings (ytextras.Settings: SponsorBlock, DeArrow, dislikes, Hide Shorts, H.264 only, caption_style)
    property var settings: ({sponsorblock: true, skip: {sponsor: true}, dearrow: false, dislikes: false, hide_shorts: false, h264: true,
                             caption_style: captionStyleDefaults})
    readonly property var captionStyleDefaults: ({font: "proportional_sans", color: "white", size: "100", text_opacity: "100",
                                                  edge: "none", bg_color: "black", bg_opacity: "75", window_color: "black", window_opacity: "0"})
    readonly property var captionFonts: [
        ["proportional_sans", "Proportional Sans-Serif"],
        ["monospaced_sans", "Monospaced Sans-Serif"],
        ["proportional_serif", "Proportional Serif"],
        ["monospaced_serif", "Monospaced Serif"],
        ["casual", "Casual"],
        ["cursive", "Cursive"],
        ["small_caps", "Small Capitals"]
    ]
    readonly property var captionTextColors: [
        ["white", "White", "#ffffff"], ["yellow", "Yellow", "#ffff00"], ["green", "Green", "#00ff00"], ["cyan", "Cyan", "#00ffff"],
        ["blue", "Blue", "#2b7bff"], ["magenta", "Magenta", "#ff00ff"], ["red", "Red", "#ff2a2a"], ["black", "Black", "#000000"]
    ]
    readonly property var captionBoxColors: [
        ["black", "Black", "#000000"], ["white", "White", "#ffffff"], ["yellow", "Yellow", "#ffff00"], ["green", "Green", "#00ff00"],
        ["cyan", "Cyan", "#00ffff"], ["blue", "Blue", "#2b7bff"], ["magenta", "Magenta", "#ff00ff"], ["red", "Red", "#ff2a2a"]
    ]
    readonly property var captionSizes: [["50", "50%"], ["75", "75%"], ["100", "100%"], ["150", "150%"], ["200", "200%"], ["300", "300%"]]
    readonly property var captionTextOpacities: [["25", "25%"], ["50", "50%"], ["75", "75%"], ["100", "100%"]]
    readonly property var captionOpacities: [["0", "0%"], ["25", "25%"], ["50", "50%"], ["75", "75%"], ["100", "100%"]]
    readonly property var captionEdges: [["none", "None"], ["drop_shadow", "Drop Shadow"], ["raised", "Raised"], ["depressed", "Depressed"], ["uniform", "Uniform"]]
    readonly property var translateLanguages: [
        ["en", "English"], ["es", "Spanish"], ["fr", "French"], ["de", "German"], ["it", "Italian"],
        ["pt", "Portuguese"], ["ja", "Japanese"], ["ko", "Korean"], ["zh-Hans", "Chinese (Simplified)"],
        ["zh-Hant", "Chinese (Traditional)"], ["ar", "Arabic"], ["ru", "Russian"], ["hi", "Hindi"],
        ["nl", "Dutch"], ["pl", "Polish"], ["tr", "Turkish"], ["vi", "Vietnamese"], ["th", "Thai"],
        ["id", "Indonesian"], ["uk", "Ukrainian"], ["sv", "Swedish"]
    ]
    function captionStyle() { return Object.assign({}, captionStyleDefaults, (settings && settings.caption_style) || {}); }
    function captionChoiceList(field) {
        if (field === "font") return captionFonts;
        if (field === "color") return captionTextColors;
        if (field === "size") return captionSizes;
        if (field === "text_opacity") return captionTextOpacities;
        if (field === "edge") return captionEdges;
        if (field === "bg_color" || field === "window_color") return captionBoxColors;
        if (field === "bg_opacity" || field === "window_opacity") return captionOpacities;
        return [];
    }
    function captionLabel(field, val) {
        const hit = captionChoiceList(field).find(c => c[0] === String(val));
        return hit ? hit[1] : String(val || "");
    }
    function captionColorHex(name) {
        const hit = captionTextColors.find(c => c[0] === String(name));
        return hit ? hit[2] : "#ffffff";
    }
    function pickFont(candidates) {
        const have = Qt.fontFamilies();
        for (const f of candidates) if (have.indexOf(f) >= 0) return f;
        return font;
    }
    readonly property string monoSansFont: pickFont(["Ubuntu Sans Mono", "Noto Sans Mono", "DejaVu Sans Mono", "Ubuntu Mono", "Roboto"])
    readonly property string serifFont: pickFont(["Noto Serif", "DejaVu Serif", "Liberation Serif", "Roboto"])
    readonly property string monoSerifFont: pickFont(["DejaVu Sans Mono", "Noto Mono", "Ubuntu Mono", "Roboto"])
    readonly property string casualFont: pickFont(["Ubuntu", "Inter", "Roboto"])
    readonly property int viewerEpoch: settings.viewer_epoch || 0
    readonly property int feedEpoch: settings.feed_epoch || 0
    function setting(key, value, code, done) {
        call("setting", {key: key, value: value, code: code || ""}, s => { y.settings = s; if (done) done(true); },
             e => { y.toast(e); if (done) done(false); });
    }
    // SponsorBlock's colours for its kinds of segment (its own defaults; Endcards lighter, to show on
    // the dark bar), for the progress bar
    readonly property var segmentColors: ({sponsor: "#00d400", selfpromo: "#ffff00", interaction: "#cc00ff", intro: "#00ffff",
                                           outro: "#4a5cff", preview: "#008fd6", hook: "#395699", filler: "#7300ff", music_offtopic: "#ff9900"})
    property bool dimmed: false               // the guide has the focus: the rows' names behind it grey
    property real lastKey: Date.now()         // the last key pressed (couchbox-yt's key filter)
    property bool homeShown: false            // (the app's start: timing)
    // how far each video was watched in this run (the cards' red bars, up to date on the way back
    // from the player, before YouTube's pages say so): {id: fraction}
    property var seen: ({})
    // A video's missing details from its watch page, asked for once per session.
    property var stats: ({})
    function wantStats(id) {
        if (!id || stats[id] !== undefined) return;
        const m = Object.assign({}, stats); m[id] = null; stats = m;
        call("cardStats", {id: id}, r => { const n = Object.assign({}, y.stats); n[id] = r; y.stats = n; }, () => {});
    }
    property int historyRevision: 0
    function reportWatch(args) {
        call("report", args, r => {
            if (r.ok && y.profile && y.profile.id === args.profile)
                y.historyRevision++;
        }, () => {});
    }
    function noteSeen(id, frac) { if (id && frac >= 0) { const m = Object.assign({}, seen); m[id] = Math.min(1, frac); seen = m; } }
    function progressOf(it) { return it ? (seen[it.id] !== undefined ? seen[it.id] : it.progress || 0) : 0; }
    // where a part-watched card starts: a few seconds before its red bar ends (0: from the start)
    function resumeAt(progress, duration) {
        const p = progress || 0, d = typeof duration === "string" ? String(duration).split(":").reduce((n, x) => n * 60 + (parseInt(x) || 0), 0) : duration || 0;
        return p > 0.02 && p < 0.95 && d > 0 ? Math.max(0, Math.floor(p * d - 3)) : 0;
    }
    property Connections keyWatch: Connections { target: typeof keyfilter !== "undefined" ? keyfilter : null; ignoreUnknownSignals: true
                                             function onPressed() { y.lastKey = Date.now(); } }
    property bool pushed: false               // the guide is open: the page is pushed right

    // ------------------------------------------------------------------ look
    readonly property color bg: "#0f0f0f"
    readonly property color raised: "#272727"         // the search pill, badges, buttons
    readonly property color raised2: "#3f3f3f"        // dividers, chip outlines
    readonly property color text: "#f1f1f1"           // white text; the focus ring and focused rows
    readonly property color dim: "#aaaaaa"            // grey text: channels, views, unfocused titles
    readonly property color faint: "#717171"
    readonly property color soft: "#cccccc"           // shelf subtitles, the seek strip's other chapters
    readonly property color glass: "#1affffff"        // pills on the page: white at 10%
    readonly property color ink: "#0f0f0f"            // text on a focused (white) row
    readonly property color red: "#ff0033"            // progress, the logo
    readonly property color magenta: "#ff2791"        // the progress's other end (red to magenta, as YouTube's)
    readonly property Gradient progress: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: y.red }
        GradientStop { position: 1; color: y.magenta }
    }
    readonly property color sponsor: "#00d400"
    readonly property color phone: "#121a2e"          // the "Type on your phone" card
    readonly property string font: "Roboto"
    // page titles (Subscriptions, Settings and its panes', a list's): YouTube's are YouTube Sans
    // (not ours to ship); Ubuntu's font is its closest (fonts-ubuntu), else Roboto
    readonly property string titleFont: Qt.fontFamilies().indexOf("Ubuntu") >= 0 ? "Ubuntu" : font
    readonly property real titleScale: titleFont === "Ubuntu" ? 1.04 : 1

    readonly property real left: 156 * u              // where pages start, right of the collapsed guide
    readonly property real guideOpen: 534 * u         // ... and with the guide open
    readonly property real ring: 8 * u                // focus ring around cards
    readonly property real radius: 16 * u             // cards' corners
    readonly property real gap: 36 * u                // between cards

    // Leanback's card sizes: a focused home shelf grows its cards; search, channel and the
    // player's related rows keep one size
    readonly property real bigW: 720 * u
    readonly property real cardW: 528 * u
    readonly property real tTitle: 34 * u           // a card's title: semibold, lines 48 apart
    readonly property real tTitleLine: 48 * u
    readonly property real tShelf: 30 * u
    readonly property real tMeta: 24 * u
    readonly property real tSmall: 22 * u

    // ------------------------------------------------------------------ formatting
    function clock(s) {                      // 3956 -> "1:05:56", 76 -> "1:16"
        s = Math.max(0, Math.floor(s || 0));
        const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = s % 60;
        const two = n => (n < 10 ? "0" : "") + n;
        return h ? h + ":" + two(m) + ":" + two(sec) : m + ":" + two(sec);
    }
    function count(n) {                      // 2134567 -> "2.1M"
        if (!n) return "";
        if (n >= 1e9) return (n / 1e9).toFixed(n >= 1e10 ? 0 : 1).replace(/\.0$/, "") + "B";
        if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace(/\.0$/, "") + "M";
        if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1).replace(/\.0$/, "") + "K";
        return String(n);
    }
    function html(t) { return String(t || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
    // a made-up thumbnail for cards without one (the demo): two colours from the title
    function hue(s) { let h = 0; for (let i = 0; i < (s || "").length; i++) h = (h * 31 + s.charCodeAt(i)) % 360; return h / 360; }
    // the chapter at a position (chapters: [{start, title}], in order)
    function chapterAt(chapters, pos) {
        let c = -1;
        for (let i = 0; i < (chapters || []).length; i++) if (chapters[i].start <= pos + 0.5) c = i;
        return c;
    }

    // ------------------------------------------------------------------ back end (threads)
    property int nextId: 1
    property var waiting: ({})
    // the TV's connection (couchbox-yt's "network" event): offline, YouTube's "No internet
    // connection" panel (Main); back online, pictures that didn't come are asked for again (retry)
    property bool online: true
    property int retry: 0
    onOnlineChanged: if (online) retry++
    signal offline(real asked)                // something the viewer asked for failed for want of a connection (asked: when)
    // (not "more": a page's next rows load by themselves, and one of those failing reopened the
    // panel right after Back had closed it)
    readonly property var asked: ({home: 1, browse: 1, channel: 1, search: 1, subscriptions: 1, library: 1,
                                   stream: 1, shorts: 1, short: 1, mix: 1, comments: 1})
    function call(op, args, done, fail) {
        const id = nextId++;
        if (op === "setting" || op === "settings" || op === "signOut" || op === "use")
            args = Object.assign({}, args, {viewer_epoch: viewerEpoch});
        const feedCall = ["home", "homeCached", "browse", "more", "channel", "search", "suggest", "subscriptions", "catchUp", "catchUpScan", "library"].includes(op);
        if (feedCall) args = Object.assign({}, args, {feed_epoch: feedEpoch});
        waiting[id] = [done, fail, op, Date.now(), !!(args && args.quiet), viewerEpoch, feedCall ? feedEpoch : -1];
        backend.call(id, op, JSON.stringify(args || {}));
    }
    property Connections replies: Connections {
        target: backend
        function onReply(id, json) {
            const cb = y.waiting[id];
            delete y.waiting[id];
            if (!cb || cb[5] !== viewerEpoch || (cb[6] >= 0 && cb[6] !== feedEpoch)) return;
            let r = null;
            try { r = JSON.parse(json); } catch (e) { r = {error: "Something unexpected came back."}; }
            if (r && r.offline) { y.online = false; if (y.asked[cb[2]] && !cb[4]) y.offline(cb[3]); }
            try {
                if (r && r.error) { if (cb[1]) cb[1](r.error, r); else y.toast(r.error); }
                else if (cb[0]) cb[0](r);
            } catch (e) {                     // which answer, and where (QV4's stack: function@file:line)
                console.log("youtube:", e, "| in the answer to", cb[2], "|", String(e.stack || "").split("\n").slice(0, 4).join(" < "));
            }
        }
    }

    // what the pages ask Main for
    signal open(var item)                     // a card: {type: video | short | live | channel | playlist | browse | search, id, ...}
    signal toast(string text)
    signal toGuide()                          // Left off a page's first column, Back from a page
    signal search(string query)               // a shortcut, a chip, or a cluster's search pill
    signal searchFromHeader(Item button)
    signal whoIsWatching()                    // the guide's picture: the profiles
    signal signIn()                           // Add account, a "Sign in" button
    signal openList(string title, string browseId)   // Library's tiles: History, Watch later, a playlist
    signal cardMenu(var item, var focusItem)  // OK held (or Menu) on a card: Play next, Add to queue...

    // a card menu's Not interested / Don't recommend channel when YouTube sends them as a panel of
    // their own (menuPanel): asked for as OK goes down on the card (the menu opens 650 ms later,
    // whole), kept for the card after: {id: [{kind, label, token}]}
    property var menuFeedback: ({})
    property var menuWaiting: ({})            // {id: [callbacks]} while it's on its way
    signal menuFeedbackReady(string id)
    function menuFeedbackPending(it) { return !!it && !!it.menuPanel && !it.feedback && signedIn && menuFeedback[it.id] === undefined; }
    function warmMenu(it, done) {
        if (!it || !it.menuPanel || it.feedback || !signedIn) { if (done) done([]); return; }
        if (menuFeedback[it.id] !== undefined) { if (done) done(menuFeedback[it.id]); return; }
        const id = it.id, first = !menuWaiting[id];
        if (first) menuWaiting[id] = [];
        if (done) menuWaiting[id].push(done);
        if (!first) return;
        const settle = fb => {
            const m = Object.assign({}, y.menuFeedback); m[id] = fb; y.menuFeedback = m;
            const cbs = y.menuWaiting[id] || [];
            delete y.menuWaiting[id];
            y.menuFeedbackReady(id);
            for (const cb of cbs) cb(fb);
        };
        call("cardFeedback", {params: it.menuPanel}, r => settle(r.feedback || []), () => settle([]));   // (didn't come: the menu without them)
    }
    onProfileChanged: { seen = {}; menuFeedback = {}; menuWaiting = {}; }
}
