// A menu's rows (the card menu's, the player's side panels'): grey pills, and the focus a white
// one that glides from row to row, the row's icon and words turning dark as it arrives.
// options: [{label, sub?, icon?, value?, checked?, toggle?, on?, chevron?, swatch?, trailing?, section?}]:
// a section's heading (Audio track's "Auto-dubbed") sits above its first row in small grey words.
import QtQuick
import CouchKit 1.0

Item {
    id: rows
    property var options: []
    property int index: 0
    property bool focused: true               // the focus is on the menu (else no white row)
    property real rowH: 84 * Y.u
    property real subRowH: 102 * Y.u          // two-line rows (label + subtitle, YouTube TV settings style)
    property real gap: 14 * Y.u
    property real iconX: 28 * Y.u
    property real iconSize: 36 * Y.u
    property real textX: 90 * Y.u             // the words, with an icon
    property real plainX: iconX               // ... and without one
    property real textSize: 30 * Y.u
    property int weight: Font.Medium
    property real trailSize: 36 * Y.u
    property real sectionH: 62 * Y.u          // a section's heading, above its row

    function rowHeight(i) {
        const o = options[i];
        return o && (o.sub || o.reserveSub) ? Math.max(rowH, subRowH) : rowH;
    }
    // Save to playlist can have hundreds of equal rows. Don't walk all the
    // preceding rows again for every label, background and focus movement.
    readonly property bool uniform: options.every(o => !o.section && !o.sub && !o.reserveSub)
    function rowY(i) {
        if (uniform) return i * (rowH + gap);
        let y = 0;
        for (let j = 0; j < i && j < options.length; j++) {
            if (options[j].section) y += sectionH;
            y += rowHeight(j) + gap;
        }
        if (i < options.length && options[i].section) y += sectionH;
        return y;
    }
    // the white row moves (not jumps) only for a key: a new list or a menu opening puts it there
    property bool settled: false
    onOptionsChanged: { settled = false; Qt.callLater(() => { if (rows) rows.settled = true; }); }
    onVisibleChanged: if (!visible) settled = false; else Qt.callLater(() => { if (rows) rows.settled = true; })
    implicitHeight: options.length ? rowY(options.length - 1) + rowHeight(options.length - 1) : 0
    height: implicitHeight

    Repeater {
        model: rows.options
        Rectangle {
            required property int index
            required property var modelData
            y: rows.rowY(index)
            width: rows.width; height: rows.rowHeight(index); radius: 16 * Y.u
            color: Y.raised
            Text {
                visible: !!parent.modelData.section
                x: 0; y: -rows.sectionH + 8 * Y.u
                height: rows.sectionH - 8 * Y.u - rows.gap; verticalAlignment: Text.AlignVCenter
                text: parent.modelData.section || ""
                color: Y.dim; font.family: Y.font; font.pixelSize: 24 * Y.u; font.weight: Font.Medium
            }
        }
    }
    Rectangle {
        id: hl
        visible: rows.focused && rows.options.length > 0
        readonly property int safeIdx: Math.max(0, Math.min(rows.index, rows.options.length - 1))
        y: rows.options.length ? rows.rowY(safeIdx) : 0
        width: rows.width
        height: rows.options.length ? rows.rowHeight(safeIdx) : rows.rowH
        radius: 16 * Y.u
        color: Y.text
        Behavior on y { enabled: rows.settled; NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
        Behavior on height { enabled: rows.settled; NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
    }
    Repeater {
        model: rows.options
        Item {
            id: r
            required property var modelData
            required property int index
            readonly property bool on: rows.focused && rows.index === index
            property color ink: on ? Y.ink : Y.text
            property color subInk: on ? "#555555" : Y.dim
            Behavior on ink { enabled: rows.settled; ColorAnimation { duration: Y.tFocus } }
            Behavior on subInk { enabled: rows.settled; ColorAnimation { duration: Y.tFocus } }
            readonly property bool hasLeftMark: !!r.modelData.icon || (!!r.modelData.swatch && !r.modelData.chevron)
            readonly property bool hasRightIcon: !!r.modelData.checked || !!r.modelData.trailing || !!r.modelData.chevron || !!r.modelData.toggle
            y: rows.rowY(index)
            width: rows.width; height: rows.rowHeight(index)
            Icon {
                visible: !!r.modelData.icon && !r.modelData.busy
                x: rows.iconX; anchors.verticalCenter: parent.verticalCenter
                name: r.modelData.icon || ""; size: rows.iconSize; color: r.ink
            }
            Loader {
                active: !!r.modelData.busy
                x: rows.iconX; anchors.verticalCenter: parent.verticalCenter
                width: rows.iconSize; height: width
                sourceComponent: Spinner { color: r.ink }
            }
            Rectangle {                        // colour swatch (Caption style colour pickers)
                visible: !!r.modelData.swatch && !r.modelData.icon && !r.modelData.chevron
                x: rows.iconX + 4 * Y.u; anchors.verticalCenter: parent.verticalCenter
                width: 30 * Y.u; height: width; radius: width / 2
                color: r.modelData.swatch || "transparent"
                border.color: r.on ? "#40000000" : "#66ffffff"
                border.width: 2 * Y.u
            }
            Column {
                anchors {
                    left: parent.left
                    leftMargin: r.hasLeftMark ? rows.textX : rows.plainX
                    right: parent.right
                    rightMargin: (r.hasRightIcon ? 84 : r.modelData.value ? 180 : 28) * Y.u
                    verticalCenter: parent.verticalCenter
                }
                spacing: 4 * Y.u
                Text {
                    width: parent.width
                    text: r.modelData.label; elide: Text.ElideRight
                    color: r.ink; font.family: Y.font; font.pixelSize: rows.textSize; font.weight: rows.weight
                }
                Text {
                    visible: !!r.modelData.sub
                    width: parent.width
                    text: r.modelData.sub || ""
                    textFormat: r.modelData.reserveSub ? Text.PlainText : Text.AutoText
                    elide: r.modelData.reserveSub ? Text.ElideMiddle : Text.ElideRight
                    color: r.subInk; font.family: Y.font; font.pixelSize: 22 * Y.u
                }
            }
            Text {
                visible: !!r.modelData.value && !r.modelData.sub
                anchors { right: parent.right; rightMargin: (r.hasRightIcon ? 74 : 28) * Y.u; verticalCenter: parent.verticalCenter }
                text: r.modelData.value || ""
                color: r.subInk
                font.family: Y.font; font.pixelSize: 26 * Y.u
            }
            Rectangle {                        // swatch on right for summary rows (Font color / Background color)
                visible: !!r.modelData.swatch && !!r.modelData.chevron
                anchors { right: parent.right; rightMargin: 76 * Y.u; verticalCenter: parent.verticalCenter }
                width: 24 * Y.u; height: width; radius: width / 2
                color: r.modelData.swatch || "transparent"
                border.color: r.on ? "#50000000" : "#66ffffff"
                border.width: 2 * Y.u
            }
            Rectangle {                        // YouTube TV checkbox (Repeat, Autoplay, Stats for nerds)
                visible: !!r.modelData.toggle
                anchors { right: parent.right; rightMargin: 30 * Y.u; verticalCenter: parent.verticalCenter }
                width: 32 * Y.u; height: width; radius: 6 * Y.u
                color: r.modelData.on ? r.ink : "transparent"
                border.color: r.ink
                border.width: 3 * Y.u
                Icon {
                    visible: !!r.modelData.on
                    anchors.centerIn: parent
                    name: "check"; size: 24 * Y.u; weight: 2.6
                    color: r.on ? Y.text : Y.ink
                }
            }
            Icon {
                visible: !r.modelData.toggle && (!!r.modelData.checked || !!r.modelData.trailing || !!r.modelData.chevron)
                anchors { right: parent.right; rightMargin: 28 * Y.u; verticalCenter: parent.verticalCenter }
                name: r.modelData.trailing || (r.modelData.chevron ? "chevron" : "check")
                size: r.modelData.chevron ? 32 * Y.u : rows.trailSize
                color: r.ink
            }
        }
    }
}
