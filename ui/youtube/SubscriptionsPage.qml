// Subscriptions, as YouTube's TV app has it: the channels down the left (All first, then the most
// relevant, then A-Z; a blue dot for new videos) and, beside them, the feed of the one picked.
// Right goes into the feed; Left from its first card comes back to the channels.
import QtQuick

FocusScope {
    id: page
    property var channels: []
    property var allPage: null
    property int picked: 0
    property bool loaded: false
    property string problem: ""
    property bool foreground: false
    property string signedOutProfile: ""
    property int visit: 0
    property int accountGeneration: 0
    property int pageRequest: 0
    property var local: ({})
    property var cards: []
    property bool checking: false
    property bool channelLoading: false        // a channel's videos on the way into an empty feed
    property bool saving: false
    property bool failed: false
    property bool verified: false
    readonly property bool catching: !!(channels[picked] && channels[picked].catchUp)
    readonly property bool newInGuide: !!(Y.signedIn && local.profile === Y.profile.id && Y.online && verified && local.ready && local.guide &&
                                           (local.items || []).some(it => it.new && cards.some(card => card.id === it.id)))
    function updateCards() {
        const now = Date.now() / 1000;
        const next = (local.items || []).filter(it => !it.live || (verified && Y.online && it.until > now))
            .map(it => Object.assign({}, it, {catchUpProfile: Y.profile ? Y.profile.id : ""}));
        const end = Math.min(...next.filter(it => it.live).map(it => it.until));
        expiry.stop();
        if (isFinite(end)) { expiry.interval = Math.max(1, Math.ceil((end - now) * 1000)); expiry.start(); }
        // Keep the current list delegate and focus when only acknowledgement or a preference changed.
        if (next.length !== cards.length || next.some((it, i) => it.id !== cards[i].id || it.type !== cards[i].type ||
            it.title !== cards[i].title || it.thumb !== cards[i].thumb)) cards = next;
    }
    Timer { id: expiry; onTriggered: page.updateCards() }
    function reset() {
        ++accountGeneration; ++visit; ++pageRequest;
        signedOutProfile = ""; checking = false; saving = false; verified = false; failed = false;
        local = {}; cards = []; channels = []; allPage = null; problem = ""; loaded = false;
        picked = 0; pick.stop(); expiry.stop(); catchPane.choosing = false;
        feed.setPage({shelves: []});
    }
    function signedOut() { reset(); signedOutProfile = Y.profile ? Y.profile.id : ""; }
    function leaveVisit() { checking = false; ++visit; }
    onForegroundChanged: if (!foreground) leaveVisit()
    Connections {
        target: Y
        function onProfileChanged() { page.reset(); }
        function onOnlineChanged() { if (!Y.online) { page.verified = false; page.failed = true; page.leaveVisit(); page.updateCards(); } }
    }
    function applyState(s) {
        if (!Y.profile || s.profile !== Y.profile.id) return;
        local = s; updateCards();
    }
    function act(action, args, callback) {
        if (!Y.profile || signedOutProfile === Y.profile.id || (saving && action !== "read")) return;
        const generation = accountGeneration, id = Y.profile.id;
        if (action !== "read") saving = true;
        Y.call("catchUp", Object.assign({profile: id, action: action}, args || {}), r => {
            if (generation !== accountGeneration || !Y.profile || Y.profile.id !== id) return;
            if (action !== "read") saving = false;
            if (callback) callback(r); else applyState(r);
        }, () => { if (generation === accountGeneration) { saving = false; checking = false; failed = true; } });
    }
    function refresh(seed) {
        if (!Y.profile || signedOutProfile === Y.profile.id || !foreground || checking || saving) return;
        checking = true; failed = false;
        const id = Y.profile.id, serial = ++visit;
        function current() { return serial === visit && foreground && Y.profile && Y.profile.id === id; }
        // Read local choices/uploads even when the network check fails.
        act("read", {}, saved => {
            if (!current()) return;
            applyState(saved);
            Y.call("catchUpScan", {profile: id, seed: seed || "", quiet: true}, r => {
                if (!current()) return;
                if (!r.revision || saving) { checking = false; return; }
                act("apply", {revision: r.revision}, s => {
                    if (!current()) return;
                    checking = false; verified = !s.superseded; applyState(s);
                });
            }, (msg, err) => {
                if (!current()) return;
                checking = false; failed = true; verified = false;
                if (err && err.signedOut) signedOut(); else updateCards();
            });
        });
    }
    function hide(it) {
        if (Y.profile && it.catchUpProfile === Y.profile.id) act("hide", {ids: [it.id]});
    }
    function back() { return catching && catchPane.back(); }
    readonly property string label: "Subscriptions"
    readonly property real feedX: 621 * Y.u
    function focusDetail() { return Object.assign({loaded: loaded, channels: channels.length, picked: picked, rows: feed.count, inFeed: feedFocused,
        catchUp: catching, guideNew: newInGuide, checking: checking, problem: problem}, catching ? catchPane.detail() : {}); }

    function load() {
        problem = "";
        const request = ++pageRequest;
        if (!channels.length) channels = rail([]);
        Y.call("subscriptions", {}, r => {
            if (request !== pageRequest) return;
            loaded = true;
            const keepCatch = catching;
            channels = rail(r.channels || []);
            allPage = r.page;
            picked = keepCatch ? 1 : 0;
            list.currentIndex = picked;
            feed.setPage(r.page);
            if (page.activeFocus && !feed.activeFocus && !catchPane.activeFocus) list.forceActiveFocus();
        }, e => { if (request === pageRequest) { loaded = true; problem = e; } });
    }
    function rail(rows) {
        const all = rows.length ? rows[0] : {title: "All", id: "", all: true};
        return [all, {title: "Catch up", id: "catch-up", catchUp: true}].concat(rows.slice(1));
    }
    onActiveFocusChanged: if (activeFocus && !list.activeFocus && !feed.activeFocus && !catchPane.activeFocus) list.forceActiveFocus()
    Timer {                                    // moving down the channels: show the one the focus rests on
        id: pick
        interval: 350
        onTriggered: page.show(list.currentIndex)
    }
    function show(i) {
        if (i === picked && feed.count) return;
        picked = i;
        const c = channels[i];
        if (!c) return;
        // Catch up hides the feed: empty it, so it never shows the last page again when it comes back
        if (c.catchUp) { feed.setPage({shelves: []}); channelLoading = false; return; }
        if (!c.id || c.all) { channelLoading = false; if (allPage) feed.setPage(allPage); return; }
        const request = pageRequest;
        if (!feed.count) channelLoading = true;
        Y.call("channel", {id: c.id, params: c.params || ""}, r => { if (page.picked === i && request === pageRequest) { channelLoading = false; feed.setPage(r); } },
               e => { if (page.picked === i && request === pageRequest) { channelLoading = false; Y.toast(e); } });
    }
    // Left off the feed's first card comes back to the channels (Main asks: toGuide() is shared)
    readonly property bool feedFocused: feed.activeFocus || catchPane.activeFocus
    function toChannels() { list.forceActiveFocus(); }

    Feed {
        id: feed
        visible: !page.catching
        dimIdle: true                          // its headers grey while the channels have the focus
        x: 0; y: 175 * Y.u
        width: parent.width
        height: parent.height - y
        indent: page.feedX
        perRow: 3
        gridScroll: true
        rowGap: 96 * Y.u                       // YouTube's grid here: rows 591 px apart
        onAtTop: {}
        onOpen: it => Y.open(it)
    }
    LoadingFeed {
        objectName: "channelLoading"
        visible: page.channelLoading && !page.catching
        headers: false
        x: 0; y: 175 * Y.u
        width: parent.width
        height: parent.height - y
        indent: page.feedX
    }
    Rectangle {                                // the feed passes under the channels
        x: 0; y: 0; width: 600 * Y.u; height: parent.height
        color: Y.bg
    }
    Text {                                     // the page's name, level with the guide's picture
        x: 172 * Y.u; y: 68 * Y.u
        height: 72 * Y.u
        verticalAlignment: Text.AlignVCenter
        text: "Subscriptions"
        color: Y.text; font.family: Y.titleFont; font.pixelSize: 41 * Y.titleScale * Y.u; font.weight: Font.Bold
    }
    ListView {
        id: list
        x: 147 * Y.u; y: 192 * Y.u
        width: 420 * Y.u
        height: parent.height - y
        clip: true
        focus: true
        model: page.channels
        spacing: 0
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 180 * Y.u
        highlightMoveDuration: 160
        interactive: false
        keyNavigationEnabled: true
        onCurrentIndexChanged: pick.restart()
        Keys.onLeftPressed: Y.toGuide()
        function enterRow() {
            pick.stop(); page.show(currentIndex);
            if (page.catching) catchPane.enter(); else if (feed.count) feed.forceActiveFocus();
        }
        Keys.onRightPressed: enterRow()
        Keys.onReturnPressed: enterRow()
        Keys.onEnterPressed: enterRow()
        delegate: Item {
            id: row
            required property var modelData
            required property int index
            readonly property bool on: ListView.isCurrentItem && list.activeFocus
            readonly property bool sel: page.picked === index
            readonly property bool all: !!row.modelData.all || !row.modelData.id
            width: list.width
            height: (modelData.section ? 62 : 0) * Y.u + 78 * Y.u
            Text {                             // a heading ("A-Z"): small and grey, not a row
                visible: !!row.modelData.section
                x: 18 * Y.u; y: 18 * Y.u
                text: row.modelData.section || ""
                color: "#aaaaaa"; font.family: Y.font; font.pixelSize: 24 * Y.u; font.weight: Font.Medium
            }
            Rectangle {
                y: row.height - 78 * Y.u
                width: parent.width; height: 78 * Y.u
                radius: 16 * Y.u
                color: row.on ? Y.text : row.sel && !list.activeFocus ? Y.raised : "transparent"
                Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
                Item {
                    id: pic
                    x: 18 * Y.u
                    width: 54 * Y.u; height: width
                    anchors.verticalCenter: parent.verticalCenter
                    Icon { anchors.centerIn: parent; visible: row.all || !!row.modelData.catchUp; name: row.all ? "list" : "subscriptions"; size: 38 * Y.u; color: row.on ? Y.ink : Y.text }
                    RoundImage { anchors.fill: parent; visible: !row.all && !row.modelData.catchUp; source: row.modelData.thumb || ""; fallback: row.modelData.title || "" }
                    Rectangle {                // new videos
                        visible: !!row.modelData.new
                        anchors { right: parent.right; bottom: parent.bottom; margins: -2 * Y.u }
                        width: 16 * Y.u; height: width; radius: width / 2
                        color: "#3ea6ff"
                        border.color: row.on ? Y.text : Y.bg; border.width: 3 * Y.u
                    }
                }
                Text {
                    anchors { left: pic.right; leftMargin: 18 * Y.u; right: parent.right; rightMargin: 18 * Y.u; verticalCenter: parent.verticalCenter }
                    text: row.modelData.title || ""
                    color: row.on ? Y.ink : Y.text
                    Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
                    font.family: Y.font; font.pixelSize: 31 * Y.u; font.weight: Font.Medium
                    elide: Text.ElideRight
                }
            }
        }
    }
    Rectangle { x: 590 * Y.u; y: 192 * Y.u; width: 3 * Y.u; height: parent.height - y; color: "#262626" }
    LoadingFeed {
        visible: !page.catching && !page.loaded && !page.problem
        y: 175 * Y.u
        width: parent.width
        height: parent.height - y
        indent: page.feedX
        cols: 2
    }
    Text {
        visible: !page.catching && !!page.problem
        x: page.feedX; y: 260 * Y.u
        width: parent.width - x - 108 * Y.u
        text: page.problem
        color: Y.dim; font.family: Y.font; font.pixelSize: Y.tMeta
        wrapMode: Text.WordWrap
    }
    CatchUpPane {
        id: catchPane
        visible: page.catching
        x: page.feedX; y: 182 * Y.u
        width: parent.width - x - 72 * Y.u; height: parent.height - y
        catchUpState: page.local; videos: page.cards; busy: page.checking; saving: page.saving; failed: page.failed
        onChoose: (channel, on) => page.act("choose", {channel: channel, on: on}, s => {
            page.applyState(s);
            if (on) page.refresh(channel);
        })
        onGuideToggle: on => page.act("guide", {on: on})
        onAcknowledged: ids => page.act("ack", {ids: ids})
        onRetry: page.refresh()
        onLeave: page.toChannels()
    }
}
