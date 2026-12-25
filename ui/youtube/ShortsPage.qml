// Shorts, as YouTube's TV app plays them: the vertical video in the middle (on its own colours),
// with a thin progress bar along its foot, and on the right its title, the next Short, the
// channel, Subscribe, and working Like, Dislike, Comments (opening the real comments panel beside
// the Short) and Go to channel. Down plays the next Short with a smooth vertical transition, Up
// the one before; OK pauses; Right goes to the buttons; Back leaves.
import QtQuick
import QtQuick.Controls.Basic
import CouchKit

FocusScope {
    id: page
    objectName: "shorts"
    property string startId: ""                // opened from a card: that Short first
    property bool fromGuide: false             // Back returns to the guide
    property bool behind: false                // beside the guide, which has the focus: the Short waits, still
    onBehindChanged: if (s && ownsPlayback) video.setPaused(behind)
    property var items: []                     // [{id, thumb, color}]
    property string more: ""
    property int index: 0
    property string problem: ""                // nothing to play: why
    property int emptyTries: 0                 // batches in a row with no new Shorts
    property var info: ({})                    // the current Short's title, channel... (short)
    property var nextInfo: ({})
    property var s: null                       // its stream
    property string area: "video"              // video | side | comments
    property int side: 0                       // 0 Subscribe, 1 like, 2 dislike, 3 comments, 4 channel
    property real shiftY: 0                    // smooth vertical slide when moving Up / Down between Shorts
    property real pos: 0
    readonly property var video: Y.video
    readonly property bool ownsPlayback: Y.playbackOwner === page
    property var returnPlayback: null
    property bool resumeOnReturn: false
    readonly property var cur: items[index] || ({})
    readonly property string label: info.title || "Shorts"
    readonly property bool watching: !!s && !video.paused
    readonly property bool commentsOpen: area === "comments"
    property real videoX: (commentsOpen ? 280 : 592) * Y.u
    Behavior on videoX { enabled: !Y.shot; NumberAnimation { duration: Y.tPanel; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
    readonly property rect place: Qt.rect(videoX, 8 * Y.u, 609 * Y.u, 1064 * Y.u)
    readonly property string videoId: cur.id || ""
    function focusDetail() { return {videoId: videoId, index: index, area: area, side: side, behind: behind, position: Math.round(video.position), paused: video.paused}; }
    signal closed()

    function suspendPlayback() {
        returnPlayback = {position: s ? video.position : 0, paused: !!s && video.paused && !resumeOnReturn};
        resumeOnReturn = false;
        releasePlayback();
    }
    function releasePlayback() {
        Y.playbackOwner = null;
        Y.videoRect = Qt.rect(0, 0, 0, 0);
        video.stop();
    }
    function loadCurrent() {
        const saved = returnPlayback;
        returnPlayback = null;
        const wait = behind || !!(saved && saved.paused);
        const options = ["loop-file=inf", saved && saved.position > 0 ? "hr-seek=yes" : "", wait ? "pause=yes" : ""].filter(Boolean).join(",");
        video.loadWith(s.url, saved ? saved.position : 0, options);
        if (wait) video.setPaused(true);
    }
    StackView.onActivated: {
        if (returnPlayback) {
            Y.playbackOwner = page;
            Y.videoRect = place;
            if (s) loadCurrent();              // a pending stream opens when it returns
        } else if (ownsPlayback && resumeOnReturn) {
            resumeOnReturn = false;
            video.setPaused(false);
        }
    }
    onPlaceChanged: if (ownsPlayback) Y.videoRect = place
    Component.onCompleted: {
        Y.playbackOwner = page;
        Y.videoRect = place;
        if (startId) { items = [{type: "short", id: startId, thumb: "", color: ""}]; play(0, 0); }
        loadMore();
    }
    Component.onDestruction: if (ownsPlayback) releasePlayback()
    StackView.onRemoved: if (ownsPlayback) releasePlayback()
    Timer { interval: 200; repeat: true; running: page.ownsPlayback && page.visible && !!page.s; onTriggered: page.pos = video.position }

    function loadMore() {
        Y.call("shorts", {token: more}, r => {
            if (!page) return;
            const add = (r.items || []).filter(x => !items.some(y => y.id === x.id));
            items = items.concat(add);
            more = r.more || "";
            emptyTries = add.length ? 0 : emptyTries + 1;
            if (ownsPlayback && !s && items.length) play(0, 0);
            else if (!items.length && more && emptyTries < 4) loadMore();
            else if (!items.length) problem = "No Shorts to show right now.";
            fetchNext();
        }, e => { if (page && !items.length) problem = e; });
    }
    function play(i, dir) {
        if (i < 0 || i >= items.length) return;
        index = i;
        if (s) video.stop();
        s = null; pos = 0;
        info = {};
        if (dir && !Y.shot) { shiftY = dir * 56 * Y.u; slideAnim.restart(); }
        const id = items[i].id;
        Y.call("stream", {id: id}, r => { if (!page || page.videoId !== id) return; page.s = r; if (page.ownsPlayback) page.loadCurrent(); });
        Y.call("short", {id: id}, r => { if (page && page.videoId === id) page.info = r; }, () => {});
        fetchNext();
        if (items.length - i < 4 && more) loadMore();
    }
    NumberAnimation { id: slideAnim; target: page; property: "shiftY"; to: 0; duration: Y.tPanel; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve }

    function fetchNext() {
        const n = items[index + 1];
        nextInfo = {};
        if (n) Y.call("prefetch", {id: n.id}, () => {}, () => {});
        if (n) Y.call("short", {id: n.id}, r => { if (page && page.items[page.index + 1] && page.items[page.index + 1].id === n.id) page.nextInfo = r; }, () => {});
    }
    function openComments() {
        const id = videoId;
        if (!id) return;
        area = "comments";
        commentsPanel.forceActiveFocus();
        if (info.commentsToken) {
            commentsPanel.token = info.commentsToken;
            commentsPanel.count = info.comments || "";
            commentsPanel.load();
            return;
        }
        commentsPanel.token = "";
        commentsPanel.count = "";
        commentsPanel.loading = true;
        Y.call("watch", {id: id}, r => {
            if (!page || page.videoId !== id || page.area !== "comments") return;
            const d = (r && r.details) || {};
            commentsPanel.token = d.commentsToken || "";
            commentsPanel.count = d.comments || "";
            commentsPanel.load();
        }, e => { if (page && page.area === "comments") { commentsPanel.loading = false; commentsPanel.problem = e; } });
    }
    function closeComments() {
        area = "side";
        page.forceActiveFocus();
    }

    Keys.onPressed: e => {
        const k = e.key;
        if (area === "comments") return;
        if (k === Qt.Key_Escape || k === Qt.Key_Back) {
            if (!e.isAutoRepeat) { if (area === "side") area = "video"; else closed(); }
        } else if (k === Qt.Key_MediaTogglePlayPause || k === Qt.Key_MediaPlay || k === Qt.Key_MediaPause || k === Qt.Key_Space) {
            if (!e.isAutoRepeat) video.togglePause();
        } else if (area === "video") {
            if (k === Qt.Key_Down) play(index + 1, 1);
            else if (k === Qt.Key_Up) play(index - 1, -1);
            else if (k === Qt.Key_Right) { area = "side"; side = Y.signedIn && !info.subscribed ? 0 : 1; }
            else if (k === Qt.Key_Return || k === Qt.Key_Enter) { if (!e.isAutoRepeat) video.togglePause(); }
            else return;
        } else {
            if (k === Qt.Key_Left) { if (side <= 1) area = "video"; else side--; }
            else if (k === Qt.Key_Right) side = Math.min(4, side + 1);
            else if (k === Qt.Key_Up) side = 0;
            else if (k === Qt.Key_Down) side = Math.max(1, side);
            else if (k === Qt.Key_Return || k === Qt.Key_Enter) { if (!e.isAutoRepeat) act(); }
            else return;
        }
        e.accepted = true;
    }
    function rate(status) {
        if (!Y.signedIn) return Y.toast("Sign in to rate Shorts.");
        const now = info.like === status ? "none" : status;
        Y.call("like", {id: videoId, status: now}, () => { if (page) page.info = Object.assign({}, page.info, {like: now}); });
    }
    function act() {
        if (side === 0) {
            if (!Y.signedIn) return Y.toast("Sign in to subscribe: the guide's picture, then Add account.");
            const on = !info.subscribed;
            Y.call("subscribe", {id: info.channelId, on: on}, () => { if (page) page.info = Object.assign({}, page.info, {subscribed: on}); });
        } else if (side === 1) {
            rate("like");
        } else if (side === 2) {
            rate("dislike");
        } else if (side === 3) {
            openComments();
        } else if (side === 4) {
            if (info.channelId) {
                resumeOnReturn = !video.paused;
                video.setPaused(true);
                Y.open({type: "channel", id: info.channelId});
            }
            else Y.toast("Channel info isn't available for this Short.");
        }
    }

    // ------------------------------------------------------------------ the look
    property color tint: page.cur.color || "#3b2f29"
    Behavior on tint { ColorAnimation { duration: 300; easing.type: Easing.OutCubic } }
    Repeater {
        model: [Qt.rect(0, 0, page.place.x - 8 * Y.u, page.height),
                Qt.rect(page.place.x + page.place.width + 8 * Y.u, 0, page.width - page.place.x - page.place.width - 8 * Y.u, page.height),
                Qt.rect(page.place.x - 8 * Y.u, 0, page.place.width + 16 * Y.u, page.place.y - 8 * Y.u),
                Qt.rect(page.place.x - 8 * Y.u, page.place.y + page.place.height + 8 * Y.u, page.place.width + 16 * Y.u, page.height)]
        Rectangle {
            required property rect modelData
            required property int index
            x: modelData.x; y: modelData.y; width: Math.max(0, modelData.width); height: Math.max(0, modelData.height)
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: index === 1 ? Qt.lighter(page.tint, 1.07) : index === 0 ? Qt.darker(page.tint, 1.5) : Qt.lighter(page.tint, 1.07) }
                GradientStop { position: 1; color: index === 0 ? Qt.lighter(page.tint, 1.07) : index === 1 ? Qt.darker(page.tint, 1.5) : Qt.lighter(page.tint, 1.07) }
            }
        }
    }
    Corners {
        x: page.place.x - 8 * Y.u; y: page.place.y - 8 * Y.u
        width: page.place.width + 16 * Y.u; height: page.place.height + 16 * Y.u
        r: 36 * Y.u
        color: Qt.lighter(page.tint, 1.07)
    }
    Rectangle {
        id: frame
        x: page.place.x - 8 * Y.u; y: page.place.y - 8 * Y.u
        width: page.place.width + 16 * Y.u; height: page.place.height + 16 * Y.u
        radius: 36 * Y.u
        color: "transparent"
        border.width: 8 * Y.u
        border.color: page.behind ? Qt.lighter(page.tint, 1.07) : page.area === "video" && page.activeFocus ? Y.text : "#717171"
        Behavior on border.color { ColorAnimation { duration: Y.tFocus } }
    }
    Rectangle {
        id: shortCover
        x: page.place.x; y: page.place.y + page.shiftY; width: page.place.width; height: page.place.height
        readonly property bool want: !(page.s && hasVideo && video.hasFrame)
        visible: opacity > 0
        onWantChanged: { coverFade.stop(); if (want) opacity = 1; else coverFade.start(); }
        NumberAnimation { id: coverFade; target: shortCover; property: "opacity"; to: 0; duration: 200; easing.type: Easing.OutCubic }
        gradient: Gradient {
            GradientStop { position: 0; color: page.videoId ? Qt.hsla(Y.hue(page.info.title || page.cur.id), 0.4, 0.3, 1) : Qt.lighter(page.tint, 1.3) }
            GradientStop { position: 1; color: page.videoId ? Qt.hsla((Y.hue(page.info.title || page.cur.id) + 0.2) % 1, 0.5, 0.1, 1) : page.tint }
        }
        Image {
            anchors.fill: parent
            source: page.cur.thumb || ""
            fillMode: Image.PreserveAspectCrop
            sourceSize: Y.sz(width, height)
            asynchronous: true
        }
        Spinner {
            visible: !page.s && !page.problem
            anchors.centerIn: parent
            color: Y.text
            implicitWidth: 56 * Y.u
        }
        Text {
            anchors.centerIn: parent
            visible: !!page.problem
            text: page.problem
            color: Y.dim; font.family: Y.font; font.pixelSize: 30 * Y.u
        }
    }
    // Subtle bottom scrim + legible progress bar along the foot of the Short
    Rectangle {
        visible: !!page.s && (video.duration || 0) > 0
        x: page.place.x; y: page.place.y + page.place.height - 64 * Y.u
        width: page.place.width; height: 64 * Y.u
        z: 1
        gradient: Gradient {
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 1; color: "#b8000000" }
        }
    }
    Rectangle {
        visible: !!page.s && (video.duration || 0) > 0
        x: page.place.x + 28 * Y.u; y: page.place.y + page.place.height - 16 * Y.u
        width: page.place.width - 56 * Y.u; height: 6 * Y.u; radius: height / 2
        color: "#66ffffff"
        z: 2
        Rectangle {
            width: parent.width * Math.min(1, page.pos / Math.max(1, video.duration || 1))
            height: parent.height; radius: height / 2
            color: Y.red
        }
    }
    Corners {
        x: page.place.x; y: page.place.y; width: page.place.width; height: page.place.height
        r: 28 * Y.u
        color: frame.border.color
        z: 1
    }

    Column {                                   // the right: title, next, channel, Subscribe, buttons
        x: 1278 * Y.u
        width: 580 * Y.u
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 96 * Y.u
        spacing: 0
        opacity: page.commentsOpen || (page.behind && !page.info.title) ? 0 : 1    // (beside the guide: once there's something to say)
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        transform: Translate { y: page.shiftY * 0.5 }
        Text {
            width: parent.width
            text: page.info.title || ""
            color: Y.text; font.family: Y.font; font.pixelSize: 32 * Y.u; font.weight: Font.Bold
            lineHeightMode: Text.FixedHeight; lineHeight: 48 * Y.u
            wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
        }
        Item { width: 1; height: 34 * Y.u }
        Row {
            visible: !!page.nextInfo.title
            height: 40 * Y.u
            x: 7 * Y.u
            spacing: 22 * Y.u
            Icon { name: "play"; size: 40 * Y.u; color: Y.text; anchors.verticalCenter: parent.verticalCenter }
            Text { width: 500 * Y.u; text: page.nextInfo.title || ""; color: Y.text; font.family: Y.font; font.pixelSize: 30 * Y.u; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter }
        }
        Item { width: 1; height: 55 * Y.u }
        Row {
            height: 54 * Y.u
            spacing: 18 * Y.u
            RoundImage { width: 54 * Y.u; height: width; source: page.info.avatar || ""; fallback: page.info.handle ? page.info.handle.slice(1) : ""; anchors.verticalCenter: parent.verticalCenter }
            Text { text: page.info.handle || ""; color: Y.text; font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Medium; anchors.verticalCenter: parent.verticalCenter }
        }
        Item { width: 1; height: 39 * Y.u }
        Rectangle {                            // Subscribe / Subscribed
            readonly property bool on: page.area === "side" && page.side === 0 && page.activeFocus
            width: subRow.implicitWidth + 44 * Y.u; height: 72 * Y.u; radius: height / 2
            x: -13 * Y.u
            color: on ? Y.text : "transparent"
            Behavior on color { ColorAnimation { duration: Y.tFocus } }
            Row {
                id: subRow
                anchors.centerIn: parent
                spacing: 26 * Y.u
                Icon { name: page.info.subscribed ? "check" : "plus"; size: 38 * Y.u; color: parent.parent.on ? Y.ink : Y.text; anchors.verticalCenter: parent.verticalCenter }
                Text { text: page.info.subscribed ? "Subscribed" : "Subscribe"; color: parent.parent.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Medium; anchors.verticalCenter: parent.verticalCenter }
            }
        }
        Item { width: 1; height: 22 * Y.u }
        Row {
            x: -8 * Y.u
            spacing: 24 * Y.u
            Repeater {
                model: [
                    page.info.like === "like" ? "like-filled" : "like",
                    page.info.like === "dislike" ? "dislike-filled" : "dislike",
                    "comments-round",
                    "person"
                ]
                CtlButton {
                    required property string modelData
                    required property int index
                    icon: modelData
                    plain: true
                    on: page.area === "side" && page.side === index + 1 && page.activeFocus
                }
            }
        }
        Item { width: 1; height: 14 * Y.u }
        Item {                                 // focused button tooltip aligned under the focused button
            width: parent.width; height: 30 * Y.u
            readonly property string tip: page.area === "side" && page.side >= 1 ? (["", "Like", "Dislike", "Comments", "Channel"])[page.side] || "" : ""
            Text {
                id: shortTip
                text: parent.tip
                x: Math.max(-8 * Y.u, -8 * Y.u + Math.max(0, page.side - 1) * 96 * Y.u + 36 * Y.u - implicitWidth / 2)
                Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                opacity: parent.tip ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: 140 } }
                color: Y.text; font.family: Y.font; font.pixelSize: 22 * Y.u; font.weight: Font.Medium
            }
        }
    }

    CommentsPanel {
        id: commentsPanel
        objectName: "shortsComments"
        x: 960 * Y.u
        width: 680 * Y.u
        open: page.commentsOpen
        skipHandoff: true
        onClosed: page.closeComments()
    }
}
