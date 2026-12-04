// A round player control: an icon on a faint circle, white with the focus. plain: no circle of
// its own (it sits in a group's pill). Smooth colour feedback on focus changes.
import QtQuick

Rectangle {
    id: btn
    property string icon: ""
    property bool on: false
    property bool big: false
    property bool plain: false
    property real weight: 1.6                // the icon's stroke: YouTube's 2 px rounded outlines
    property bool marked: false              // on (captions): a short bar under the icon, as YouTube's
    width: (big ? 96 : 72) * Y.u
    height: width
    radius: width / 2
    color: on ? Y.text : plain ? "transparent" : "#1fffffff"   // unfocused: white at 12%
    Behavior on color { ColorAnimation { duration: Y.tFocus; easing.type: Easing.OutCubic } }
    Icon {
        anchors.centerIn: parent
        name: btn.icon
        size: (btn.big ? 44 : 38) * Y.u
        color: btn.on ? Y.ink : Y.text
        weight: btn.weight
    }
    Rectangle {
        visible: btn.marked
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.verticalCenter; topMargin: (btn.big ? 28 : 23) * Y.u }
        width: 26 * Y.u; height: 4 * Y.u; radius: height / 2
        color: btn.on ? Y.ink : Y.text
    }
}
