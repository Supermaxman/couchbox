// Memories landing page (Option A): Memories horizontal row on top + Recent photos preview grid
// underneath, with "Play slideshow" action. Preserves exact zone, card index, and scroll position
// whenever MemoryDetailPage or ViewerPage closes with Back.
import QtQuick
import CouchKit

FocusScope {
    id: page
    property var memories: []
    property var recentItems: []
    property int todayCount: 0
    property bool loading: true
    property string problem: ""
    readonly property int cols: 4
    property int zone: 1                         // 0 Play slideshow / Retry / Browse Recent, 1 Memories row, 2 Recent preview
    property bool moved: false
    property int mi: 0
    property int ri: 0
    readonly property real cardW: Math.floor((page.width - 56 * I.u - I.edge - 2 * 28 * I.u) / 3)
    readonly property real cardH: Math.round(cardW * 0.64)
    readonly property bool hasMemories: memories.length > 0
    readonly property bool hasRecent: recentItems.length > 0

    signal openMemory(var mem)
    signal openViewer(var list, int index, string contextTitle, bool slideshow)
    signal goRecent()
    signal retry()
    signal toRail()

    function resetData() {
        memories = [];
        recentItems = [];
        todayCount = 0;
        problem = "";
        loading = true;
        moved = false;
        zone = 1;
        mi = 0;
        ri = 0;
        flick.contentY = 0;
    }

    function syncFocusZone() {
        if (loading) return;
        if (problem && !hasMemories && !hasRecent) { zone = 0; return; }
        if (!hasMemories) {
            if (zone === 1) zone = 0;
            ri = Math.min(ri, Math.max(0, recentItems.length - 1));
            return;
        }
        if (!moved && zone === 0) zone = 1;
        mi = Math.min(mi, Math.max(0, memories.length - 1));
        ri = Math.min(ri, Math.max(0, recentItems.length - 1));
    }
    onLoadingChanged: syncFocusZone()
    onMemoriesChanged: syncFocusZone()
    onRecentItemsChanged: syncFocusZone()
    onProblemChanged: syncFocusZone()

    function ensureVisible() {
        if (zone === 0 || zone === 1) {
            flick.contentY = 0;
            return;
        }
        const item = recentGrid.children[ri];
        if (!item) return;
        const top = recentWrap.y + item.y - 36 * I.u;
        const bottom = recentWrap.y + item.y + item.height + 52 * I.u;
        if (top < flick.contentY) flick.contentY = Math.max(0, top);
        else if (bottom > flick.contentY + flick.height) flick.contentY = bottom - flick.height;
    }
    onZoneChanged: ensureVisible()
    onRiChanged: ensureVisible()

    function startDefaultSlideshow() {
        if (hasMemories) {
            const m = memories[mi] || memories[0];
            if (m && m.assets && m.assets.length)
                openViewer(m.assets, 0, m.title, true);
        } else if (hasRecent) {
            openViewer(recentItems, 0, "Recent photos", true);
        }
    }

    Keys.onLeftPressed: {
        moved = true;
        if (zone === 0) toRail();
        else if (zone === 1) { if (mi > 0) mi--; else toRail(); }
        else if (zone === 2) { if (ri % cols > 0) ri--; else toRail(); }
    }
    Keys.onRightPressed: {
        moved = true;
        if (zone === 1 && mi + 1 < memories.length) mi++;
        else if (zone === 2 && ri % cols < cols - 1 && ri + 1 < recentItems.length) ri++;
    }
    Keys.onUpPressed: {
        moved = true;
        if (zone === 1) zone = 0;
        else if (zone === 2) {
            if (ri >= cols) ri -= cols;
            else zone = hasMemories ? 1 : 0;
        }
    }
    Keys.onDownPressed: {
        moved = true;
        if (zone === 0) {
            if (hasMemories) zone = 1;
            else if (hasRecent) zone = 2;
        } else if (zone === 1 && hasRecent) {
            zone = 2;
        } else if (zone === 2) {
            if (ri + cols < recentItems.length) ri += cols;
            else if (Math.floor(ri / cols) < Math.floor((recentItems.length - 1) / cols)) ri = recentItems.length - 1;
        }
    }
    Keys.onReturnPressed: activate()
    Keys.onEnterPressed: activate()

    function activate() {
        if (loading) return;
        if (problem && !hasMemories && !hasRecent) { retry(); return; }
        if (zone === 0) {
            if (!hasMemories) goRecent();
            else startDefaultSlideshow();
        } else if (zone === 1 && memories[mi]) {
            openMemory(memories[mi]);
        } else if (zone === 2 && recentItems[ri]) {
            openViewer(recentItems, ri, "Recent photos", false);
        }
    }

    // Loading state
    Column {
        anchors.centerIn: parent
        visible: page.loading && !page.hasMemories && !page.hasRecent
        spacing: 20 * I.u
        Spinner { anchors.horizontalCenter: parent.horizontalCenter; width: 48 * I.u; height: width; color: I.accent }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Loading memories…"
            color: I.dim; font.family: I.font; font.pixelSize: I.tHead
        }
    }

    // Offline / error state
    Column {
        anchors.centerIn: parent
        visible: !page.loading && !!page.problem && !page.hasMemories && !page.hasRecent
        width: 760 * I.u
        spacing: 22 * I.u
        Text {
            width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: "Can't reach Immich right now"
            color: I.text; font.family: I.font; font.pixelSize: 36 * I.u; font.weight: Font.Bold
        }
        Text {
            width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: page.problem === "Can't reach Immich right now."
                  ? "Check that your Immich server is online and reachable from this TV."
                  : page.problem
            color: I.dim; font.family: I.font; font.pixelSize: I.tBody
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: retryLbl.implicitWidth + 68 * I.u; height: 68 * I.u; radius: height / 2
            readonly property bool cur: page.activeFocus && page.zone === 0
            color: cur ? I.accent : I.panel2
            border.color: cur ? "#ffffff" : I.line; border.width: (cur ? 3 : 1) * I.u
            Text {
                id: retryLbl; anchors.centerIn: parent
                text: "Retry"
                color: I.text; font.family: I.font; font.pixelSize: I.tBody; font.weight: Font.DemiBold
            }
        }
    }

    Flickable {
        id: flick
        anchors.fill: parent
        visible: !page.loading && (!page.problem || page.hasMemories || page.hasRecent)
        contentHeight: content.height + 72 * I.u
        interactive: false
        clip: true
        Behavior on contentY { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

        Column {
            id: content
            x: 56 * I.u
            width: page.width - 56 * I.u - I.edge
            topPadding: 44 * I.u
            spacing: 24 * I.u

            // Header row
            Row {
                spacing: 20 * I.u
                Text {
                    id: heading
                    text: "Memories"
                    color: I.text; font.family: I.font; font.pixelSize: I.tTitle; font.weight: Font.Bold
                }
                Text {
                    anchors.baseline: heading.baseline
                    visible: page.hasMemories
                    text: page.memories.length + (page.memories.length === 1 ? " memory" : " memories")
                          + (page.todayCount > 0 ? "  ·  On this day & recent" : "  ·  Recent")
                    color: I.dim; font.family: I.font; font.pixelSize: I.tMeta + 2 * I.u
                }
            }

            // Primary action pill (Play slideshow, or Browse Recent photos when 0 memories)
            Rectangle {
                id: actionPill
                readonly property bool cur: page.activeFocus && page.zone === 0
                width: actionRow.implicitWidth + 48 * I.u
                height: 54 * I.u
                radius: height / 2
                color: cur ? I.accent : page.hasMemories ? I.accentDark : I.panel2
                border.color: cur ? "#ffffff" : "transparent"; border.width: 3 * I.u
                Row {
                    id: actionRow
                    anchors.centerIn: parent
                    spacing: 12 * I.u
                    Image {
                        visible: page.hasMemories
                        anchors.verticalCenter: parent.verticalCenter
                        width: 16 * I.u; height: width; sourceSize: I.sz(width, height)
                        source: I.icon("play")
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.hasMemories ? "Play slideshow" : "Browse Recent photos"
                        color: I.text; font.family: I.font; font.pixelSize: 23 * I.u; font.weight: Font.Bold
                    }
                }
            }

            // Empty memories banner when library has 0 memories
            Rectangle {
                visible: !page.hasMemories
                width: parent.width; height: 112 * I.u; radius: 16 * I.u
                color: I.panel; border.color: I.line; border.width: 1
                Column {
                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 28 * I.u }
                    spacing: 6 * I.u
                    Text {
                        text: "No memories yet on this server"
                        color: I.text; font.family: I.font; font.pixelSize: 26 * I.u; font.weight: Font.DemiBold
                    }
                    Text {
                        text: "Immich builds “On this day” memories automatically from past years. Browse Recent photos below or in the sidebar."
                        color: I.dim; font.family: I.font; font.pixelSize: 21 * I.u; elide: Text.ElideRight; width: parent.width
                    }
                }
            }

            // Horizontal Memories cards row (padded so 1.05x focus lift never clips)
            Item {
                visible: page.hasMemories
                width: parent.width
                height: page.cardH
                ListView {
                    id: strip
                    readonly property real pad: 24 * I.u
                    x: -pad; y: -pad
                    width: parent.width + 2 * pad
                    height: parent.height + 2 * pad
                    orientation: ListView.Horizontal
                    spacing: 28 * I.u
                    clip: true
                    interactive: false
                    model: page.memories
                    currentIndex: page.mi
                    header: Item { width: strip.pad; height: 1 }
                    footer: Item { width: strip.pad; height: 1 }
                    highlightRangeMode: ListView.ApplyRange
                    preferredHighlightBegin: pad
                    preferredHighlightEnd: width - pad - page.cardW
                    highlightMoveDuration: 180
                    delegate: Item {
                        id: memItem
                        required property var modelData
                        required property int index
                        width: page.cardW; height: strip.height
                        MemoryCard {
                            y: strip.pad
                            width: page.cardW; height: page.cardH
                            memory: memItem.modelData
                            current: page.activeFocus && page.zone === 1 && page.mi === memItem.index
                        }
                    }
                }
            }

            // Recent photos preview section underneath Memories
            Column {
                id: recentWrap
                visible: page.hasRecent
                width: parent.width
                topPadding: 18 * I.u
                spacing: 22 * I.u

                Row {
                    spacing: 18 * I.u
                    Text {
                        id: recentHead
                        text: "Recent photos"
                        color: I.text; font.family: I.font; font.pixelSize: I.tHead; font.weight: Font.Bold
                    }
                    Text {
                        anchors.baseline: recentHead.baseline
                        text: (page.recentItems[page.zone === 2 ? page.ri : 0] || {}).monthLabel || ""
                        color: I.dim; font.family: I.font; font.pixelSize: I.tMeta
                    }
                }

                Grid {
                    id: recentGrid
                    columns: page.cols
                    spacing: I.gap
                    readonly property real tw: Math.floor((recentWrap.width - (page.cols - 1) * spacing) / page.cols)
                    Repeater {
                        model: page.recentItems
                        delegate: PhotoTile {
                            required property var modelData
                            required property int index
                            width: recentGrid.tw; height: implicitHeight
                            asset: modelData
                            current: page.activeFocus && page.zone === 2 && page.ri === index
                        }
                    }
                }
            }
        }
    }
}
