// couchbox-immich: Immich photo & video viewer for Couchbox (Option A: left sidebar rail).
// Sections: Memories, Recent, Sign out. Fullscreen slideshow/video overlay with exact Back
// focus & scroll restoration. All media flows through immich.py's 127.0.0.1 authenticated relay.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import CouchKit
import CouchPlayer

ApplicationWindow {
    id: win
    width: 1920
    height: 1080
    visible: true
    visibility: shot ? Window.Windowed : Window.FullScreen
    title: "Immich"
    color: I.bg
    font.family: I.font

    readonly property var args: Qt.application.arguments
    function arg(name) { const i = args.indexOf(name); return i >= 0 ? args[i + 1] || "" : ""; }
    readonly property string shot: arg("--shot")
    readonly property real u: height / 1080
    onUChanged: I.u = u

    property string mode: "starting"             // starting | signin | app
    property int section: 0                      // 0 memories, 1 recent
    property bool detailOpen: false
    property bool viewerOpen: false
    property string viewerFrom: "memories"       // memories | detail | recent
    property var typed: null
    readonly property bool front: win.active || noVideo
    property bool openedArgs: false

    Component.onCompleted: { I.u = u; start(); }

    function start() {
        I.call("prefs", {}, p => { I.prefs = p; });
        I.call("status", {}, s => {
            I.status = s;
            const forceSignIn = win.args.indexOf("--signin") >= 0 || win.args.indexOf("--signin-apikey") >= 0;
            if (!s.configured || !s.signedIn || forceSignIn) {
                mode = "signin";
                if (win.args.indexOf("--signin-apikey") >= 0) signin.useApiKey = true;
                signin.checkServer();
                signin.forceActiveFocus();
            } else {
                load();
            }
            updateState();
        }, e => toast.show(e));
    }

    function load() {
        mode = "app";
        section = 0;
        detailOpen = false;
        viewerOpen = false;
        openedArgs = false;
        memoriesPage.resetData();
        recentPage.resetData();
        loadMemoriesAndPreview();
        recentPage.load(true);
        focusActive();
        updateState();
    }

    function loadMemoriesAndPreview() {
        memoriesPage.loading = true;
        memoriesPage.problem = "";
        I.call("memories", {}, r => {
            memoriesPage.memories = r.items || [];
            memoriesPage.todayCount = r.todayCount || 0;
            I.memoryCount = memoriesPage.memories.length;
            memoriesPage.loading = false;
            if (!openedArgs) { openedArgs = true; openFromArgs(); }
        }, e => {
            memoriesPage.problem = e;
            memoriesPage.loading = false;
            if (!openedArgs) { openedArgs = true; openFromArgs(); }
        });
        I.call("recent", {bucketIndex: 0, minItems: 12, refresh: false}, r => {
            memoriesPage.recentItems = (r.items || []).slice(0, 12);
        }, () => {});
    }

    Connections {
        target: I
        function onSignInNeeded(why) {
            if (win.mode !== "app") return;
            win.clearLibrary();
            I.call("status", {}, s => {
                I.status = s;
                signin.problem = why;
                signin.busy = false;
                signin.checkServer();
                signin.forceActiveFocus();
                win.updateState();
            });
        }
        function onToast(text) { toast.show(text); }
    }

    // ------------------------------------------------------------------ navigation
    function focusActive() {
        if (viewerOpen) viewer.forceActiveFocus();
        else if (detailOpen) memoryDetail.forceActiveFocus();
        else if (section === 1) recentPage.forceActiveFocus();
        else memoriesPage.forceActiveFocus();
    }

    function chooseRail(e) {
        if (e.kind === "memories") {
            detailOpen = false;
            section = 0;
            memoriesPage.forceActiveFocus();
        } else if (e.kind === "recent") {
            detailOpen = false;
            section = 1;
            if (!recentPage.items.length && !recentPage.loading) recentPage.load(false);
            recentPage.forceActiveFocus();
        } else if (e.kind === "signout") {
            signOutNow();
        }
        updateState();
    }

    function clearLibrary() {
        I.waiting = ({});
        mode = "signin";
        viewer.stop();
        viewerOpen = false;
        viewer.list = [];
        viewer.index = 0;
        viewer.contextTitle = "";
        detailOpen = false;
        memoryDetail.show(null);
        memoriesPage.resetData();
        recentPage.resetData();
        I.memoryCount = 0;
        signin.email = "";
        signin.password = "";
        signin.apiKey = "";
        signin.problem = "";
        signin.notice = "";
        signin.idx = 0;
        signin.busy = true;
        signin.forceActiveFocus();
        updateState();
    }

    function signOutNow() {
        clearLibrary();
        I.call("signout", {}, s => {
            I.status = s;
            signin.busy = false;
            signin.notice = s.revokedHint || "Signed out.";
            signin.checkServer();
        }, e => {
            signin.busy = false;
            signin.problem = e;
        });
    }

    function openMemory(mem) {
        memoryDetail.show(mem);
        detailOpen = true;
        memoryDetail.forceActiveFocus();
        updateState();
    }

    function closeMemoryDetail() {
        detailOpen = false;
        memoriesPage.forceActiveFocus();
        updateState();
    }

    function openViewer(list, idx, title, autoPlay, from, showHud) {
        if (!list || !list.length) return;
        viewerFrom = from;
        viewerOpen = true;
        viewer.open(list, idx, title, autoPlay, showHud);
        viewer.forceActiveFocus();
        updateState();
    }

    function closeViewer() {
        viewer.stop();
        viewerOpen = false;
        // Exact spot restoration: underlying page's zone, index, and scrollY were never reset
        if (viewerFrom === "detail") memoryDetail.forceActiveFocus();
        else if (viewerFrom === "recent") recentPage.forceActiveFocus();
        else memoriesPage.forceActiveFocus();
        updateState();
    }

    function openFromArgs() {
        const o = arg("--open");
        if (o) openTarget(o);
    }

    function openTarget(o) {
        if (mode !== "app") return;
        if (o === "recent" || o === "empty-recent") {
            viewer.stop(); viewerOpen = false; detailOpen = false; section = 1;
            recentPage.forceActiveFocus();
        } else if (o === "memories" || o === "empty-memories" || o === "offline") {
            viewer.stop(); viewerOpen = false; detailOpen = false; section = 0;
            memoriesPage.forceActiveFocus();
        } else if (o.startsWith("memory:")) {
            const mid = o.slice(7);
            const m = memoriesPage.memories.find(x => x.id === mid) || memoriesPage.memories[0];
            if (m) openMemory(m);
        } else if (o === "viewer" || o === "slideshow") {
            const m = memoriesPage.memories[0];
            if (m && m.assets && m.assets.length)
                openViewer(m.assets, 0, m.title, true, "memories", true);
            else if (recentPage.items.length)
                openViewer(recentPage.items, 0, "Recent photos", true, "recent", true);
        }
        updateState();
    }

    function updateState() {
        const st = {
            page: mode !== "app" ? mode : viewerOpen ? "viewer" : detailOpen ? "memory" : section === 1 ? "recent" : "memories"
        };
        if (viewerOpen && viewer.item && viewer.item.dateLabel) st.item = viewer.item.dateLabel;
        control.setState(JSON.stringify(st));
        if (mpris) {
            const on = viewerOpen && (viewer.isVideo || viewer.slideshow) && front;
            const paused = viewer.isVideo ? video.paused : !viewer.slideshow;
            mpris.update(on, on && paused, viewer.contextTitle || "Immich", "Immich",
                         viewer.isVideo ? video.duration : 0, viewer.isVideo ? video.position : 0);
        }
    }

    Connections {
        target: control
        function onCommand(js) {
            const c = JSON.parse(js);
            if (c.op === "open") { if (c.target) win.openTarget(c.target); win.raise(); win.requestActivate(); }
            else if (c.op === "media") viewer.media(c.action, c.seconds || 0);
        }
    }
    Connections {
        target: mpris
        ignoreUnknownSignals: true
        function onCommand(action, seconds) { viewer.media(action, seconds); win.updateState(); }
    }

    // ------------------------------------------------------------------ layout
    MpvVideo {
        id: video
        anchors.fill: parent
        visible: win.viewerOpen && viewer.isVideo
        onPausedChanged: win.updateState()
    }

    Item {
        id: main
        anchors.fill: parent
        visible: win.mode === "app" && !win.viewerOpen

        Rail {
            id: rail
            width: I.railW
            anchors { top: parent.top; bottom: parent.bottom }
            section: win.section
            memoryCount: I.memoryCount
            onChosen: e => win.chooseRail(e)
            onToPage: win.focusActive()
            Keys.onEscapePressed: Qt.quit()
            Keys.onBackPressed: Qt.quit()
        }

        MemoriesPage {
            id: memoriesPage
            objectName: "memoriesPage"
            anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom }
            visible: win.section === 0 && !win.detailOpen
            onOpenMemory: mem => win.openMemory(mem)
            onOpenViewer: (list, idx, title, autoPlay) => win.openViewer(list, idx, title, autoPlay, "memories", true)
            onGoRecent: { win.section = 1; recentPage.forceActiveFocus(); win.updateState(); }
            onRetry: win.loadMemoriesAndPreview()
            onToRail: rail.forceActiveFocus()
            Keys.onEscapePressed: Qt.quit()
            Keys.onBackPressed: Qt.quit()
        }

        MemoryDetailPage {
            id: memoryDetail
            objectName: "memoryDetail"
            anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom }
            visible: win.section === 0 && win.detailOpen
            onOpenViewer: (list, idx, title, autoPlay) => win.openViewer(list, idx, title, autoPlay, "detail", true)
            onClosed: win.closeMemoryDetail()
            onToRail: rail.forceActiveFocus()
        }

        RecentPage {
            id: recentPage
            objectName: "recentPage"
            anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom }
            visible: win.section === 1
            onOpenViewer: (list, idx, title, autoPlay) => win.openViewer(list, idx, title, autoPlay, "recent", true)
            onToRail: rail.forceActiveFocus()
            Keys.onEscapePressed: { win.section = 0; memoriesPage.forceActiveFocus(); win.updateState(); }
            Keys.onBackPressed: { win.section = 0; memoriesPage.forceActiveFocus(); win.updateState(); }
        }
    }

    ViewerPage {
        id: viewer
        objectName: "viewer"
        anchors.fill: parent
        visible: win.viewerOpen
        video: video
        away: !win.front
        onClosed: win.closeViewer()
        onSlideshowChanged: win.updateState()
    }

    SignInPage {
        id: signin
        anchors.fill: parent
        visible: win.mode === "signin"
        onAsk: (what, current, secret, field) => {
            keyboard.title = what;
            keyboard.doneLabel = "Done";
            keyboard.password = secret;
            win.typed = t => {
                if (field === "email") { signin.email = t.trim(); signin.idx = 1; }
                else if (field === "password") { signin.password = t; signin.idx = 2; }
                else if (field === "apiKey") { signin.apiKey = t.trim(); signin.idx = 1; }
            };
            keyboard.open(current, signin);
        }
        onSignedIn: { toast.show("Signed in as " + I.status.user + " (read-only)."); win.load(); }
        Keys.onEscapePressed: Qt.quit()
        Keys.onBackPressed: Qt.quit()
    }

    Text {
        anchors.centerIn: parent
        visible: win.mode === "starting"
        text: "Immich"
        color: I.faint; font.family: I.font; font.pixelSize: 40 * I.u
    }

    TextEntry {
        id: keyboard
        anchors.fill: parent
        title: "Email"
        accent: I.accent; bg: I.bg; panel: I.panel; keyColor: I.panel2; line: I.line; ink: I.text; dim: I.dim
        onAccepted: t => { if (win.typed) { const done = win.typed; win.typed = null; done(t); } }
        onCanceled: win.typed = null
    }

    Rectangle {
        id: toast
        function show(t) { toastText.text = t; opacity = 1; toastTimer.restart(); }
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 48 * win.u }
        width: toastText.implicitWidth + 56 * win.u
        height: 72 * win.u
        radius: 14 * win.u
        color: I.panel2
        border.color: I.line
        opacity: 0
        z: 200
        Behavior on opacity { NumberAnimation { duration: 200 } }
        Text { id: toastText; anchors.centerIn: parent; color: I.text; font.family: I.font; font.pixelSize: 24 * win.u }
        Timer { id: toastTimer; interval: 3500; onTriggered: toast.opacity = 0 }
    }

    // Idle auto-exit after 60 min when not actively playing a slideshow or video
    onActiveFocusItemChanged: idle.restart()
    Timer {
        id: idle
        interval: 60 * 60 * 1000
        running: !win.viewerOpen || (!viewer.slideshow && !viewer.isVideo) || !win.front
        onTriggered: Qt.quit()
    }

    // --shot FILE [--open ...] [--signin] [--keys k1,wait:N,k2,...]
    property var shotKeys: []
    function nextKey() {
        while (shotKeys.length) {
            const k = shotKeys.shift();
            if (k.startsWith("wait:")) { keyWait.interval = parseFloat(k.slice(5)) * 1000; keyWait.start(); return; }
            shooter.press(k);
        }
        shotTimer.start();
    }
    Timer {
        running: !!win.shot
        interval: 2200
        onTriggered: { win.shotKeys = win.arg("--keys").split(",").filter(k => !!k); win.nextKey(); }
    }
    Timer { id: keyWait; onTriggered: win.nextKey() }
    Timer { id: shotTimer; interval: 2200; onTriggered: { shooter.save(win.shot); Qt.quit(); } }
}
