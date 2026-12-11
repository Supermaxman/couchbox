// The top of Home and the guide's tabs: the search pill (OK: Search) and the YouTube mark.
import QtQuick

FocusScope {
    id: header
    objectName: "searchButton"
    property string query: ""
    property real pillW: 720 * Y.u
    property bool logo: true                  // (a channel page: the pill alone)
    property color idle: Y.raised             // the pill without the focus (over a banner: see-through)
    signal down()
    width: parent ? parent.width : 0
    height: 170 * Y.u
    Rectangle {
        id: pill
        y: 66 * Y.u
        width: header.pillW
        height: 72 * Y.u
        radius: height / 2
        color: header.activeFocus ? Y.text : header.idle
        Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
        Text {
            anchors { left: parent.left; leftMargin: 34 * Y.u; right: parent.right; rightMargin: 34 * Y.u; verticalCenter: parent.verticalCenter }
            text: header.query || "Search"
            color: header.activeFocus ? Y.ink : header.query ? Y.text : "#bfbfbf"
            Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
            font.family: Y.font; font.pixelSize: 34 * Y.u; font.weight: Font.Medium
            elide: Text.ElideRight
        }
    }
    Logo {                                    // it stays put while the open guide pushes the page right
        visible: header.logo
        premium: !!(Y.profile && Y.profile.premium)
        anchors { right: parent.right; rightMargin: 110 * Y.u + (Y.pushed ? Y.guideOpen - Y.left : 0) }
        y: 81 * Y.u
        h: 43 * Y.u
    }
    Keys.onReturnPressed: Y.searchFromHeader(header)
    Keys.onEnterPressed: Y.searchFromHeader(header)
    Keys.onDownPressed: down()
    Keys.onLeftPressed: Y.toGuide()
}
