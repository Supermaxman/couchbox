// Fullscreen photo & video viewer and ambient slideshow.
// Photos: dark edge-to-edge canvas, prefetch of next photo, configurable interval (5/8/15/30 s),
// toggleable bottom-left Info overlay, auto-hiding translucent HUD pill bar (Prev | Pause/Play |
// Next | Interval | Info). Videos: MpvVideo + CouchKit PlayerControls with Prev/Next stepping.
// Back: hides HUD first, then exits cleanly to the exact card & scroll offset underneath.
import QtQuick
import CouchKit

FocusScope {
    id: view
    property var video: null
    property var list: []
    property int index: 0
    property string contextTitle: ""
    property bool slideshow: false
    property bool away: false                    // window not in front: pause slideshow & video
    property bool hudVisible: true
    property int hudIdx: 1                       // 0 Prev, 1 Pause/Play, 2 Next, 3 Interval, 4 Info
    property int intervalSec: I.prefs.slideshowSeconds || 8
    property bool showInfo: I.prefs.showInfo !== false
    property real progress: 0
    property string videoProblem: ""

    readonly property var item: list[index] || ({})
    readonly property bool isVideo: item.kind === "video"
    readonly property var nextItem: list.length > 1 ? list[(index + 1) % list.length] : ({})
    readonly property bool playingSlideshow: slideshow && !away && visible && !isVideo && list.length > 1

    signal closed()

    function open(items, startIndex, title, autoPlay, showHud) {
        list = items || [];
        index = Math.max(0, Math.min(startIndex || 0, Math.max(0, list.length - 1)));
        contextTitle = title || "";
        slideshow = !!autoPlay;
        hudVisible = showHud !== undefined ? !!showHud : true;
        hudIdx = 1;
        intervalSec = I.prefs.slideshowSeconds || 8;
        showInfo = I.prefs.showInfo !== false;
        progress = 0;
        videoProblem = "";
        loadCurrent();
        if (hudVisible) hudHide.restart();
    }

    function stop() {
        slideshow = false;
        hudHide.stop();
        slideTick.stop();
        if (video) video.stop();
    }

    function loadCurrent() {
        progress = 0;
        videoProblem = "";
        if (!item || !item.id) return;
        if (isVideo) {
            hudHide.stop();
            videoControls.reset();
            videoControls.forceActiveFocus();
            if (video && item.video) video.load(item.video, 0);
        } else {
            if (video) video.stop();
            photoKeys.forceActiveFocus();
            if (hudVisible && slideshow) hudHide.restart();
        }
    }

    function step(delta) {
        if (list.length <= 1) return;
        index = (index + delta + list.length) % list.length;
        loadCurrent();
    }

    function toggleSlideshow() {
        slideshow = !slideshow;
        progress = 0;
        if (slideshow) hudHide.restart();
        else { hudVisible = true; hudHide.stop(); }
    }

    function cycleInterval() {
        intervalSec = I.nextInterval(intervalSec);
        progress = 0;
        I.prefs = Object.assign({}, I.prefs, {slideshowSeconds: intervalSec});
        I.call("setPrefs", {slideshowSeconds: intervalSec});
        if (slideshow) hudHide.restart();
    }

    function toggleInfo() {
        showInfo = !showInfo;
        I.prefs = Object.assign({}, I.prefs, {showInfo: showInfo});
        I.call("setPrefs", {showInfo: showInfo});
        if (slideshow) hudHide.restart();
    }

    function showHudNow() {
        hudVisible = true;
        hudIdx = 1;
        if (slideshow) hudHide.restart();
        else hudHide.stop();
    }

    function media(action, seconds) {
        if (!visible) return;
        if (isVideo) {
            if (action === "playpause") videoControls.media("toggle");
            else if (action === "pause" || action === "stop") videoControls.media("pause");
            else if (action === "play") videoControls.media("play");
            else if (action === "next") step(1);
            else if (action === "previous") step(-1);
            else if (action === "seek") videoControls.media("seek", seconds || 10);
            else if (action === "seekto") videoControls.media("seekTo", seconds || 0);
            return;
        }
        if (action === "playpause") { toggleSlideshow(); showHudNow(); }
        else if (action === "pause" || action === "stop") { slideshow = false; showHudNow(); }
        else if (action === "play") { slideshow = true; showHudNow(); }
        else if (action === "next") step(1);
        else if (action === "previous") step(-1);
    }

    onAwayChanged: {
        if (away && isVideo && video) video.setPaused(true);
    }

    // Slideshow timer (ticks at 100 ms for smooth bottom bar)
    Timer {
        id: slideTick
        interval: 100
        repeat: true
        running: view.playingSlideshow && photo.status === Image.Ready
        onTriggered: {
            view.progress += 0.1 / Math.max(1, view.intervalSec);
            if (view.progress >= 1.0) {
                view.progress = 0;
                view.step(1);
            }
        }
    }

    Timer {
        id: hudHide
        interval: 5000
        onTriggered: if (view.slideshow && !view.isVideo) view.hudVisible = false
    }

    // Delayed spinner so fast cached photos never flicker a spinner
    Timer {
        id: spinDelay
        interval: 350
        running: view.visible && !view.isVideo && photo.status === Image.Loading
    }

    Connections {
        target: view.video
        enabled: view.visible && view.isVideo
        function onEndedChanged() {
            if (view.video.ended && view.slideshow && view.list.length > 1) view.step(1);
        }
        function onErrorChanged() {
            if (view.video.error) view.videoProblem = "This video couldn't be played.";
        }
    }

    // ------------------------------------------------------------------ photo view
    Rectangle {
        anchors.fill: parent
        visible: !view.isVideo
        color: "#050507"

        // Hidden prefetcher for the next slide
        Image {
            width: 1; height: 1; opacity: 0
            source: (!view.isVideo && view.nextItem && view.nextItem.kind === "image") ? (view.nextItem.preview || "") : ""
            sourceSize: I.sz(view.width, view.height)
            asynchronous: true
        }

        Image {
            id: photo
            anchors.fill: parent
            source: !view.isVideo ? (view.item.preview || "") : ""
            sourceSize: I.sz(view.width, view.height)
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            smooth: true
        }

        Spinner {
            anchors.centerIn: parent
            visible: !view.isVideo && photo.status === Image.Loading && !spinDelay.running
            width: 52 * I.u; height: width; color: I.accent
        }

        Text {
            anchors.centerIn: parent
            visible: !view.isVideo && photo.status === Image.Error
            text: "This photo couldn't be loaded."
            color: I.dim; font.family: I.font; font.pixelSize: I.tHead
        }

        // Bottom gradient scrim whenever Info or HUD is visible
        Rectangle {
            visible: view.showInfo || view.hudVisible
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 360 * I.u
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#00050507" }
                GradientStop { position: 0.5; color: "#8c050507" }
                GradientStop { position: 1.0; color: "#e0050507" }
            }
        }

        // Bottom-left subtle Info overlay
        Column {
            visible: view.showInfo
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: 64 * I.u; bottomMargin: view.hudVisible ? 156 * I.u : 56 * I.u }
            spacing: 6 * I.u
            Behavior on anchors.bottomMargin { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
            Text {
                readonly property string headLine: {
                    const parts = [];
                    if (view.contextTitle && view.contextTitle !== "Recent photos") parts.push(view.contextTitle);
                    if (view.item.dateLabel) parts.push(view.item.dateLabel);
                    if (view.item.timeLabel) parts.push(view.item.timeLabel);
                    return parts.join("  ·  ");
                }
                text: headLine
                color: I.text; font.family: I.font; font.pixelSize: 32 * I.u; font.weight: Font.Bold
            }
            Text {
                readonly property string subLine: {
                    const parts = [];
                    if (view.item.location) parts.push(view.item.location);
                    if (view.list.length > 0) parts.push((view.index + 1) + " of " + view.list.length);
                    return parts.join("   ·   ");
                }
                text: subLine
                color: I.text2; font.family: I.font; font.pixelSize: 24 * I.u
            }
        }

        // Centered translucent Slideshow HUD pill bar
        Rectangle {
            id: hudBar
            visible: view.hudVisible
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 42 * I.u }
            width: hudRow.implicitWidth + 44 * I.u
            height: 80 * I.u
            radius: height / 2
            color: "#eb121216"
            border.color: "#40404a"; border.width: 1

            Row {
                id: hudRow
                anchors.centerIn: parent
                spacing: 14 * I.u

                // 0: Prev
                Rectangle {
                    readonly property bool cur: view.activeFocus && view.hudVisible && view.hudIdx === 0
                    width: prevR.implicitWidth + 40 * I.u; height: 54 * I.u; radius: height / 2
                    color: cur ? I.accent : I.panel2
                    border.color: cur ? "#ffffff" : "transparent"; border.width: 3 * I.u
                    Row {
                        id: prevR; anchors.centerIn: parent; spacing: 8 * I.u
                        Image { anchors.verticalCenter: parent.verticalCenter; width: 14 * I.u; height: width; sourceSize: I.sz(width, height); source: I.icon("prev") }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: "Prev"; color: I.text; font.family: I.font; font.pixelSize: 22 * I.u; font.weight: Font.Bold }
                    }
                }

                // 1: Pause / Play
                Rectangle {
                    readonly property bool cur: view.activeFocus && view.hudVisible && view.hudIdx === 1
                    width: playR.implicitWidth + 52 * I.u; height: 54 * I.u; radius: height / 2
                    color: cur ? I.accent : I.accentDark
                    border.color: cur ? "#ffffff" : "transparent"; border.width: 3 * I.u
                    Row {
                        id: playR; anchors.centerIn: parent; spacing: 10 * I.u
                        Image { anchors.verticalCenter: parent.verticalCenter; width: 15 * I.u; height: width; sourceSize: I.sz(width, height); source: I.icon(view.slideshow ? "pause" : "play") }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.slideshow ? "Pause" : "Play"; color: I.text; font.family: I.font; font.pixelSize: 23 * I.u; font.weight: Font.Bold }
                    }
                }

                // 2: Next
                Rectangle {
                    readonly property bool cur: view.activeFocus && view.hudVisible && view.hudIdx === 2
                    width: nextR.implicitWidth + 40 * I.u; height: 54 * I.u; radius: height / 2
                    color: cur ? I.accent : I.panel2
                    border.color: cur ? "#ffffff" : "transparent"; border.width: 3 * I.u
                    Row {
                        id: nextR; anchors.centerIn: parent; spacing: 8 * I.u
                        Text { anchors.verticalCenter: parent.verticalCenter; text: "Next"; color: I.text; font.family: I.font; font.pixelSize: 22 * I.u; font.weight: Font.Bold }
                        Image { anchors.verticalCenter: parent.verticalCenter; width: 14 * I.u; height: width; sourceSize: I.sz(width, height); source: I.icon("next") }
                    }
                }

                Item { width: 8 * I.u; height: 1 }

                // 3: Interval cycle
                Rectangle {
                    readonly property bool cur: view.activeFocus && view.hudVisible && view.hudIdx === 3
                    width: intR.implicitWidth + 36 * I.u; height: 54 * I.u; radius: height / 2
                    color: cur ? I.panel2 : I.panel
                    border.color: cur ? I.focus : I.line; border.width: (cur ? 3 : 1) * I.u
                    Row {
                        id: intR; anchors.centerIn: parent; spacing: 8 * I.u
                        Image { anchors.verticalCenter: parent.verticalCenter; width: 18 * I.u; height: width; sourceSize: I.sz(width, height); source: I.icon("clock"); opacity: 0.85 }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.intervalSec + " s"; color: I.text2; font.family: I.font; font.pixelSize: 21 * I.u; font.weight: Font.DemiBold }
                    }
                }

                // 4: Info toggle
                Rectangle {
                    readonly property bool cur: view.activeFocus && view.hudVisible && view.hudIdx === 4
                    width: infoR.implicitWidth + 36 * I.u; height: 54 * I.u; radius: height / 2
                    color: cur ? I.panel2 : I.panel
                    border.color: cur ? I.focus : I.line; border.width: (cur ? 3 : 1) * I.u
                    Row {
                        id: infoR; anchors.centerIn: parent; spacing: 8 * I.u
                        Image { anchors.verticalCenter: parent.verticalCenter; width: 18 * I.u; height: width; sourceSize: I.sz(width, height); source: I.icon("info"); opacity: 0.85 }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.showInfo ? "Info: On" : "Info: Off"; color: I.text2; font.family: I.font; font.pixelSize: 21 * I.u; font.weight: Font.DemiBold }
                    }
                }
            }
        }

        // Subtle slideshow progress bar along the bottom edge
        Rectangle {
            visible: view.slideshow && view.list.length > 1
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 5 * I.u
            color: "#22ffffff"
            Rectangle {
                height: parent.height
                width: Math.round(parent.width * Math.min(1, Math.max(0, view.progress)))
                color: I.accent
            }
        }

        Item {
            id: photoKeys
            focus: !view.isVideo
            Keys.onPressed: e => {
                if (view.isVideo) return;
                const k = e.key;
                if (k === Qt.Key_Escape || k === Qt.Key_Back) {
                    if (view.hudVisible) { view.hudVisible = false; hudHide.stop(); }
                    else view.closed();
                } else if (k === Qt.Key_MediaTogglePlayPause || k === Qt.Key_Space) {
                    view.toggleSlideshow();
                    view.showHudNow();
                } else if (k === Qt.Key_MediaPlay) {
                    view.slideshow = true; view.showHudNow();
                } else if (k === Qt.Key_MediaPause) {
                    view.slideshow = false; view.showHudNow();
                } else if (k === Qt.Key_MediaNext) {
                    view.step(1);
                } else if (k === Qt.Key_MediaPrevious) {
                    view.step(-1);
                } else if (!view.hudVisible) {
                    if (k === Qt.Key_Left) view.step(-1);
                    else if (k === Qt.Key_Right) view.step(1);
                    else if (k === Qt.Key_Return || k === Qt.Key_Enter || k === Qt.Key_Select || k === Qt.Key_Up || k === Qt.Key_Down) view.showHudNow();
                    else return;
                } else {
                    if (view.slideshow) hudHide.restart();
                    if (k === Qt.Key_Left) view.hudIdx = Math.max(0, view.hudIdx - 1);
                    else if (k === Qt.Key_Right) view.hudIdx = Math.min(4, view.hudIdx + 1);
                    else if (k === Qt.Key_Return || k === Qt.Key_Enter || k === Qt.Key_Select) {
                        if (view.hudIdx === 0) view.step(-1);
                        else if (view.hudIdx === 1) view.toggleSlideshow();
                        else if (view.hudIdx === 2) view.step(1);
                        else if (view.hudIdx === 3) view.cycleInterval();
                        else if (view.hudIdx === 4) view.toggleInfo();
                    } else if (k === Qt.Key_Up || k === Qt.Key_Down) {
                        // keep HUD shown
                    } else return;
                }
                e.accepted = true;
            }
        }
    }

    // ------------------------------------------------------------------ video view (MpvVideo + CouchKit PlayerControls)
    PlayerControls {
        id: videoControls
        anchors.fill: parent
        visible: view.isVideo
        focus: view.isVideo
        video: view.video
        loading: false
        message: view.videoProblem
        poster: view.item.preview || ""
        u: I.u
        edge: 60 * I.u
        font: I.font; text: I.text; dim: I.text2; ink: I.text
        accent: I.accent; focusFill: I.accent; focusInk: "#ffffff"; focusRing: I.focus; scrim: "#000000"
        title: (view.contextTitle && view.contextTitle !== "Recent photos" ? view.contextTitle + "  ·  " : "")
               + (view.item.dateLabel || "Video")
               + (view.item.timeLabel ? "  ·  " + view.item.timeLabel : "")
        subtitle: (view.item.location ? view.item.location + "   ·   " : "")
                  + (view.list.length > 0 ? (view.index + 1) + " of " + view.list.length : "")
        buttons: [
            {key: "prev", icon: "prev", label: "Previous", visible: view.list.length > 1},
            {key: "play"},
            {key: "next", icon: "next", label: "Next", visible: view.list.length > 1}
        ]
        onAction: key => view.step(key === "prev" ? -1 : 1)
        onLeave: view.closed()
    }
}
