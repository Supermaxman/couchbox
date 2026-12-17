// Breathing placeholder shelves while a page loads its first batch of videos (never a blank dark
// screen). One shared pulse clock drives every placeholder card.
import QtQuick

Item {
    id: skel
    property real indent: Y.left
    property real cardW: Y.cardW
    property int rows: 2
    property int cols: 3
    property bool tiles: false                 // Library: coloured tile row at the top
    property bool headers: true                // a bar for each row's title (Subscriptions' channel rows have none)
    clip: true

    property real pulse: 1
    SequentialAnimation on pulse {
        running: skel.visible && !Y.shot
        loops: Animation.Infinite
        NumberAnimation { to: 0.45; duration: 750; easing.type: Easing.InOutSine }
        NumberAnimation { to: 1.0; duration: 750; easing.type: Easing.InOutSine }
        onRunningChanged: if (!running) skel.pulse = 1
    }

    Column {
        x: skel.indent
        y: 12 * Y.u
        spacing: 52 * Y.u
        opacity: skel.pulse

        Row {
            visible: skel.tiles
            spacing: Y.gap
            Repeater {
                model: 5
                Rectangle {
                    width: 300 * Y.u; height: 168 * Y.u; radius: Y.radius
                    color: Y.raised
                }
            }
        }

        Repeater {
            model: skel.rows
            Column {
                id: rowCol
                required property int index
                readonly property real w: index === 0 && !skel.tiles ? skel.cardW : Y.cardW
                readonly property real h: Math.round(w * 9 / 16)
                spacing: 24 * Y.u
                Rectangle { visible: skel.headers; width: 220 * Y.u; height: 28 * Y.u; radius: height / 2; color: Y.raised }
                Row {
                    spacing: Y.gap
                    Repeater {
                        model: skel.cols
                        Column {
                            spacing: 14 * Y.u
                            Rectangle { width: rowCol.w; height: rowCol.h; radius: Y.radius; color: Y.raised }
                            Rectangle { width: rowCol.w * 0.78; height: 24 * Y.u; radius: height / 2; color: Y.raised }
                            Rectangle { width: rowCol.w * 0.44; height: 20 * Y.u; radius: height / 2; color: "#1c1c1c" }
                        }
                    }
                }
            }
        }
    }
}
