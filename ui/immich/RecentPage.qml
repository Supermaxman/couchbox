// Recent photos & videos: lazy-loaded 4-column grid over Immich time-buckets (handles 41k+ assets).
// Preserves exact zone, card index, and scroll offset across fullscreen ViewerPage overlays.
import QtQuick
import CouchKit

FocusScope {
    id: page
    property var items: []
    property int total: 0
    property int nextBucket: 0
    property bool hasMore: false
    property bool loading: true
    property bool loadingMore: false
    property string problem: ""
    readonly property int cols: 4
    property int zone: 1                         // 0 Play slideshow / Refresh / Retry, 1 tiles
    property int ci: 0
    property int req: 0

    signal openViewer(var list, int index, string contextTitle, bool slideshow)
    signal toRail()

    function resetData() {
        req++;
        items = [];
        total = 0;
        nextBucket = 0;
        hasMore = false;
        loading = true;
        loadingMore = false;
        problem = "";
        ci = 0;
        zone = 1;
        flick.contentY = 0;
    }

    function load(refresh) {
        const n = ++req;
        loading = true;
        loadingMore = false;
        problem = "";
        I.call("recent", {bucketIndex: 0, minItems: 48, refresh: !!refresh}, r => {
            if (n !== req) return;
            items = r.items || [];
            total = r.total || items.length;
            nextBucket = r.nextBucket || 0;
            hasMore = !!r.hasMore;
            loading = false;
            if (!items.length) zone = 0;
            else { ci = Math.min(ci, items.length - 1); if (zone === 0) zone = 1; }
        }, e => {
            if (n !== req) return;
            problem = e;
            loading = false;
            if (!items.length) zone = 0;
        });
    }

    function loadMore() {
        if (!hasMore || loadingMore || loading) return;
        const n = req;
        loadingMore = true;
        I.call("recent", {bucketIndex: nextBucket, minItems: 48, refresh: false}, r => {
            if (n !== req) return;
            const added = r.items || [];
            if (added.length) items = items.concat(added);
            nextBucket = r.nextBucket || nextBucket;
            hasMore = !!r.hasMore;
            loadingMore = false;
        }, () => {
            if (n === req) loadingMore = false;
        });
    }

    function maybeLoadMore() {
        if (hasMore && !loadingMore && ci >= Math.max(0, items.length - cols * 3)) loadMore();
    }

    function ensureVisible() {
        if (zone === 0) { flick.contentY = 0; return; }
        const item = grid.children[ci];
        if (!item) return;
        const top = item.y - 30 * I.u;
        const bottom = item.y + item.height + 52 * I.u;
        if (top < flick.contentY) flick.contentY = Math.max(0, top);
        else if (bottom > flick.contentY + flick.height) flick.contentY = bottom - flick.height;
    }
    onCiChanged: { ensureVisible(); maybeLoadMore(); }
    onZoneChanged: ensureVisible()

    Keys.onLeftPressed: {
        if (zone === 0) toRail();
        else if (ci % cols > 0) ci--;
        else toRail();
    }
    Keys.onRightPressed: {
        if (zone === 1 && ci % cols < cols - 1 && ci + 1 < items.length) ci++;
    }
    Keys.onUpPressed: {
        if (zone === 1 && ci >= cols) ci -= cols;
        else zone = 0;
    }
    Keys.onDownPressed: {
        if (zone === 0 && items.length) zone = 1;
        else if (zone === 1) {
            if (ci + cols < items.length) ci += cols;
            else if (Math.floor(ci / cols) < Math.floor((items.length - 1) / cols)) ci = items.length - 1;
        }
    }
    Keys.onReturnPressed: activate()
    Keys.onEnterPressed: activate()

    function activate() {
        if (loading) return;
        if (!items.length) { load(true); return; }
        if (zone === 0) openViewer(items, 0, "Recent photos", true);
        else openViewer(items, ci, "Recent photos", false);
    }

    // Loading spinner
    Column {
        anchors.centerIn: parent
        visible: page.loading && !page.items.length
        spacing: 20 * I.u
        Spinner { anchors.horizontalCenter: parent.horizontalCenter; width: 48 * I.u; height: width; color: I.accent }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Loading recent photos…"
            color: I.dim; font.family: I.font; font.pixelSize: I.tHead
        }
    }

    // Offline or Empty state
    Column {
        anchors.centerIn: parent
        visible: !page.loading && !page.items.length
        width: 820 * I.u
        spacing: 22 * I.u
        Text {
            width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: page.problem ? "Can't reach Immich right now" : "No photos or videos yet"
            color: I.text; font.family: I.font; font.pixelSize: 36 * I.u; font.weight: Font.Bold
        }
        Text {
            width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: page.problem === "Can't reach Immich right now."
                  ? "Check that your Immich server is online and reachable from this TV."
                  : (page.problem || "Photos and videos from your Immich timeline will appear here.")
            color: I.dim; font.family: I.font; font.pixelSize: I.tBody
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: emptyLbl.implicitWidth + 68 * I.u; height: 68 * I.u; radius: height / 2
            readonly property bool cur: page.activeFocus && page.zone === 0
            color: cur ? I.accent : I.panel2
            border.color: cur ? "#ffffff" : I.line; border.width: (cur ? 3 : 1) * I.u
            Text {
                id: emptyLbl; anchors.centerIn: parent
                text: page.problem ? "Retry" : "Refresh"
                color: I.text; font.family: I.font; font.pixelSize: I.tBody; font.weight: Font.DemiBold
            }
        }
    }

    Column {
        id: head
        visible: page.items.length > 0
        x: 56 * I.u; y: 44 * I.u
        width: page.width - 56 * I.u - I.edge
        spacing: 18 * I.u

        Row {
            spacing: 20 * I.u
            Text {
                id: heading
                text: "Recent photos"
                color: I.text; font.family: I.font; font.pixelSize: I.tTitle; font.weight: Font.Bold
            }
            Text {
                anchors.baseline: heading.baseline
                readonly property string curMonth: (page.items[page.ci] || page.items[0] || {}).monthLabel || ""
                text: (curMonth ? curMonth + "  ·  " : "")
                      + (page.total > 0 ? page.total.toLocaleString() + (page.total === 1 ? " item" : " items") : "")
                color: I.dim; font.family: I.font; font.pixelSize: I.tMeta + 2 * I.u
            }
        }

        Rectangle {
            readonly property bool cur: page.activeFocus && page.zone === 0
            width: playRow.implicitWidth + 48 * I.u; height: 54 * I.u; radius: height / 2
            color: cur ? I.accent : I.accentDark
            border.color: cur ? "#ffffff" : "transparent"; border.width: 3 * I.u
            Row {
                id: playRow; anchors.centerIn: parent; spacing: 12 * I.u
                Image { anchors.verticalCenter: parent.verticalCenter; width: 16 * I.u; height: width; sourceSize: I.sz(width, height); source: I.icon("play") }
                Text { anchors.verticalCenter: parent.verticalCenter; text: "Play slideshow"; color: I.text; font.family: I.font; font.pixelSize: 23 * I.u; font.weight: Font.Bold }
            }
        }
    }

    Flickable {
        id: flick
        objectName: "recentFlick"
        visible: page.items.length > 0
        anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; topMargin: 10 * I.u; leftMargin: 26 * I.u; rightMargin: I.edge - 30 * I.u }
        contentHeight: grid.height + (page.loadingMore ? 120 * I.u : 64 * I.u)
        interactive: false
        clip: true
        Behavior on contentY { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

        Grid {
            id: grid
            x: 30 * I.u; y: 26 * I.u
            columns: page.cols
            spacing: I.gap
            readonly property real tw: Math.floor((flick.width - 60 * I.u - (page.cols - 1) * spacing) / page.cols)
            Repeater {
                model: page.items
                delegate: PhotoTile {
                    required property var modelData
                    required property int index
                    width: grid.tw; height: implicitHeight
                    asset: modelData
                    current: page.activeFocus && page.zone === 1 && page.ci === index
                }
            }
        }

        Spinner {
            visible: page.loadingMore
            anchors { horizontalCenter: parent.horizontalCenter; top: grid.bottom; topMargin: 24 * I.u }
            width: 36 * I.u; height: width; color: I.accent
        }
    }
}
