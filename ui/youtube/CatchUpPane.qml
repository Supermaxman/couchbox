// Catch up shares the Subscriptions rail. Its local actions never send YouTube feedback.
import QtQuick
import CouchKit

FocusScope {
    id: pane
    property var catchUpState: ({})
    property var videos: []
    property bool busy: false
    property bool saving: false
    property bool failed: false
    property bool choosing: false
    readonly property bool inVideos: grid.activeFocus
    signal choose(string channel, bool on)
    signal guideToggle(bool on)
    signal acknowledged(var ids)
    signal retry()
    signal leave()
    readonly property var choices: {
        const list = (catchUpState.available || []).slice(), ids = new Set(list.map(c => c.id));
        for (const [id, title] of Object.entries(catchUpState.chosen || {}))
            if (!ids.has(id)) list.push({id: id, title: title});
        return [{id: "", title: "Show new items in guide"}].concat(list);
    }
    function enter() {
        if (videos.length && !busy) { grid.forceActiveFocus(); acknowledge(); }
        else manage.forceActiveFocus();
    }
    function back() {
        if (choosing) { choosing = false; manage.forceActiveFocus(); return true; }
        if (activeFocus) { leave(); return true; }
        return false;
    }
    function acknowledge() {
        if (!grid.activeFocus || busy || failed || !catchUpState.ready) return;
        const ids = [];
        for (let i = 0; i < videos.length; ++i) {
            const tile = grid.itemAtIndex(i);
            if (tile && tile.y >= grid.contentY - 1 && tile.y + tile.height <= grid.contentY + grid.height + 1 &&
                catchUpState.items.some(it => it.id === videos[i].id && it.new))
                ids.push(videos[i].id);
        }
        if (ids.length) acknowledged(ids);
    }
    function detail() {
        return {choosing: choosing, inItems: grid.activeFocus, items: videos.length,
                choice: choosing ? (choices[picker.currentIndex] || {}).title : "", videoId: grid.activeFocus ? (videos[grid.currentIndex] || {}).id || "" : ""};
    }
    // Replacing the choices model on a toggle would send the remote back to its first row.
    property var pickerRows: []
    onChoicesChanged: {
        if (choices.length !== pickerRows.length || choices.some((c, i) => c.id !== pickerRows[i].id || c.title !== pickerRows[i].title))
            pickerRows = choices;
    }
    Text {
        id: heading
        x: 0; y: 0
        text: choosing ? "Choose channels" : "Catch up"
        color: Y.text; font.family: Y.titleFont; font.pixelSize: 38 * Y.u; font.weight: Font.Bold
    }
    Spinner {
        anchors.left: heading.right; anchors.leftMargin: 18 * Y.u
        anchors.verticalCenter: heading.verticalCenter
        width: 32 * Y.u; height: width
        color: Y.dim; visible: pane.busy
    }
    Row {
        anchors.right: parent.right
        spacing: 14 * Y.u
        visible: !pane.choosing
        Pill {
            id: refresh
            visible: (pane.busy && activeFocus) || pane.failed || (pane.catchUpState.unavailable || []).length > 0 || (!pane.catchUpState.ready && Object.keys(pane.catchUpState.chosen || {}).length > 0)
            onVisibleChanged: if (!visible && activeFocus && pane.visible && !pane.choosing) manage.forceActiveFocus()
            label: "Retry"
            onPressed: if (!pane.busy) pane.retry()
            Keys.onRightPressed: manage.forceActiveFocus()
            Keys.onLeftPressed: pane.leave()
            Keys.onDownPressed: if (pane.videos.length) pane.enter()
        }
        Pill {
            id: manage
            label: "Choose channels"
            onPressed: { pane.choosing = true; picker.forceActiveFocus(); }
            Keys.onLeftPressed: if (refresh.visible) refresh.forceActiveFocus(); else pane.leave()
            Keys.onDownPressed: if (pane.videos.length) pane.enter()
        }
    }
    Text {
        y: 99 * Y.u; width: parent.width
        visible: !pane.choosing
        text: pane.busy ? "Checking channels…" : pane.failed ? "Couldn’t check channels." :
              (pane.catchUpState.unavailable || []).length ? "Couldn’t check " + pane.catchUpState.unavailable.join(", ") + "." :
              !Object.keys(pane.catchUpState.chosen || {}).length ? "Choose channels to catch up on their videos." :
              !pane.videos.length ? "No new videos." : ""
        color: Y.dim; font.family: Y.font; font.pixelSize: Y.tMeta
        maximumLineCount: 1; elide: Text.ElideRight
    }
    GridView {
        id: grid
        visible: !pane.choosing && count > 0
        x: -12 * Y.u; y: 160 * Y.u; width: parent.width + 16 * Y.u; height: parent.height - y
        cellWidth: Math.floor(width / 2)
        readonly property real cardWidth: cellWidth - 32 * Y.u
        // Match the native shelf's room for a wrapped title, channel and stats, then leave a row gap.
        cellHeight: Math.round(cardWidth * 9 / 16) + 198 * Y.u + Y.gap
        clip: true; interactive: false; keyNavigationEnabled: true
        model: pane.videos
        onCurrentIndexChanged: Qt.callLater(pane.acknowledge)
        onMovementEnded: pane.acknowledge()
        onContentYChanged: ackTimer.restart()
        Timer { id: ackTimer; interval: 140; onTriggered: pane.acknowledge() }
        Keys.onUpPressed: if (currentIndex < 2) manage.forceActiveFocus(); else moveCurrentIndexUp()
        Keys.onLeftPressed: if (currentIndex % 2 === 0) pane.leave(); else moveCurrentIndexLeft()
        Keys.onPressed: e => {
            const it = pane.videos[currentIndex];
            if (!it) return;
            if (e.key === Qt.Key_Menu) { Y.cardMenu(it, grid); e.accepted = true; }
            else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { if (!e.isAutoRepeat) hold.restart(); e.accepted = true; }
        }
        Keys.onReleased: e => {
            if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) {
                if (!e.isAutoRepeat && hold.running) { hold.stop(); const it = pane.videos[currentIndex]; if (it) Y.open(it); }
                e.accepted = true;
            }
        }
        onActiveFocusChanged: if (!activeFocus) hold.stop()
        Timer { id: hold; interval: 650; onTriggered: { const it = pane.videos[grid.currentIndex]; if (it) Y.cardMenu(it, grid); } }
        delegate: Item {
            required property var modelData
            required property int index
            width: grid.cellWidth; height: grid.cellHeight
            VideoCard {
                x: 12 * Y.u; y: 12 * Y.u; w: grid.cardWidth
                width: w; item: parent.modelData; on: grid.activeFocus && grid.currentIndex === parent.index
            }
        }
    }
    ListView {
        id: picker
        y: 105 * Y.u; width: Math.min(790 * Y.u, parent.width); height: parent.height - y
        visible: pane.choosing; clip: true; interactive: false; keyNavigationEnabled: true
        model: pane.pickerRows
        // A long subscription list scrolls with a row's room below the focus, never flush with the screen's edge.
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 78 * Y.u
        bottomMargin: 78 * Y.u
        highlightMoveDuration: 180
        function toggle() {
            if (pane.saving) return;
            const row = pane.choices[currentIndex];
            if (!row) return;
            if (!row.id) pane.guideToggle(!pane.catchUpState.guide);
            else pane.choose(row.id, !(pane.catchUpState.chosen || {})[row.id]);
        }
        Keys.onReturnPressed: e => { if (!e.isAutoRepeat) toggle(); }
        Keys.onEnterPressed: e => { if (!e.isAutoRepeat) toggle(); }
        Keys.onLeftPressed: pane.back()
        delegate: Rectangle {
            required property var modelData
            required property int index
            readonly property bool selected: picker.activeFocus && picker.currentIndex === index
            width: picker.width; height: 78 * Y.u; radius: 16 * Y.u
            color: selected ? Y.text : "transparent"
            Text {
                x: 24 * Y.u; width: parent.width - 130 * Y.u; anchors.verticalCenter: parent.verticalCenter
                text: parent.modelData.title; elide: Text.ElideRight
                font.family: Y.font; font.pixelSize: 30 * Y.u; color: parent.selected ? Y.ink : Y.text
            }
            Text {
                anchors { right: parent.right; rightMargin: 25 * Y.u; verticalCenter: parent.verticalCenter }
                text: (parent.modelData.id ? !!(pane.catchUpState.chosen || {})[parent.modelData.id] : pane.catchUpState.guide) ? "On" : "Off"
                font.family: Y.font; font.pixelSize: 26 * Y.u; color: parent.selected ? Y.ink : Y.dim
            }
        }
    }
    Text {
        x: 24 * Y.u; y: 210 * Y.u
        visible: pane.choosing && !pane.busy && pane.pickerRows.length === 1
        text: pane.failed ? "Couldn’t check subscriptions. Go back and retry." : "No channels available."
        font.family: Y.font; font.pixelSize: Y.tMeta; color: Y.dim
    }
    onVideosChanged: if (!videos.length && grid.activeFocus) manage.forceActiveFocus()
}
