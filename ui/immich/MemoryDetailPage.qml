// A single Memory's photos & videos in a 4-column grid, with a Play slideshow button.
// Opening a tile puts ViewerPage on top without touching zone, ci, or flick.contentY, so Back
// from the viewer always returns to the exact same card and scroll offset.
import QtQuick

FocusScope {
    id: page
    property var memory: ({})
    readonly property var items: (memory && memory.assets) ? memory.assets : []
    readonly property int cols: 4
    property int zone: 1                         // 0 Play slideshow, 1 tiles
    property int ci: 0

    signal openViewer(var list, int index, string contextTitle, bool slideshow)
    signal closed()
    signal toRail()

    function show(mem) {
        memory = mem || {};
        zone = items.length ? 1 : 0;
        ci = 0;
        flick.contentY = 0;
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
    onCiChanged: ensureVisible()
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
    Keys.onEscapePressed: closed()
    Keys.onBackPressed: closed()

    function activate() {
        if (!items.length) return;
        if (zone === 0) openViewer(items, 0, memory.title || "Memory", true);
        else openViewer(items, ci, memory.title || "Memory", false);
    }

    Column {
        id: head
        x: 56 * I.u; y: 44 * I.u
        width: page.width - 56 * I.u - I.edge
        spacing: 18 * I.u

        Row {
            spacing: 20 * I.u
            Text {
                id: heading
                text: page.memory.title || "Memory"
                color: I.text; font.family: I.font; font.pixelSize: I.tTitle; font.weight: Font.Bold
            }
            Text {
                anchors.baseline: heading.baseline
                text: (page.memory.subtitle ? page.memory.subtitle + "  ·  " : "")
                      + page.items.length + (page.items.length === 1 ? " item" : " items")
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
        anchors { left: parent.left; right: parent.right; top: head.bottom; bottom: parent.bottom; topMargin: 10 * I.u; leftMargin: 26 * I.u; rightMargin: I.edge - 30 * I.u }
        contentHeight: grid.height + 64 * I.u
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
    }
}
