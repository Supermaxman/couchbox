// YouTube TV's checkbox (Repeat, Autoplay, Stats for nerds; Catch up's channels): an outlined
// square in the row's ink, filled and ticked when on.
import QtQuick

Rectangle {
    id: box
    property bool checked: false
    property color ink: Y.text                 // the row's words
    property color tick: Y.ink                 // the row's background, for the tick on the filled square
    width: 32 * Y.u; height: width; radius: 6 * Y.u
    color: checked ? ink : "transparent"
    border.color: ink
    border.width: 3 * Y.u
    Icon {
        visible: box.checked
        anchors.centerIn: parent
        name: "check"; size: 24 * Y.u; weight: 2.6
        color: box.tick
    }
}
