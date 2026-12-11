// Remote-focusable button / form field row (OK activates it).
import QtQuick

Rectangle {
    id: b
    property string text: ""
    property string sub: ""
    property bool primary: false
    property bool focused: activeFocus
    signal pressed()
    height: (sub ? 88 : 72) * I.u
    radius: 12 * I.u
    color: primary ? (focused ? I.accent : I.accentDark) : focused ? I.panel2 : I.bg
    border.color: primary ? (focused ? "#ffffff" : "transparent") : (focused ? I.focus : I.line)
    border.width: (focused ? 3 : 1) * I.u
    Keys.onReturnPressed: pressed()
    Keys.onEnterPressed: pressed()
    Column {
        anchors { left: parent.left; right: parent.right; leftMargin: 28 * I.u; rightMargin: 28 * I.u; verticalCenter: parent.verticalCenter }
        spacing: 4 * I.u
        Text {
            width: parent.width
            text: b.text
            color: I.text
            font.family: I.font
            font.pixelSize: (b.primary ? 27 : 26) * I.u
            font.weight: Font.DemiBold
            elide: Text.ElideRight
            horizontalAlignment: b.primary ? Text.AlignHCenter : Text.AlignLeft
        }
        Text {
            width: parent.width
            visible: !!b.sub
            text: b.sub
            color: I.dim
            font.family: I.font
            font.pixelSize: 20 * I.u
            elide: Text.ElideRight
            horizontalAlignment: b.primary ? Text.AlignHCenter : Text.AlignLeft
        }
    }
}
