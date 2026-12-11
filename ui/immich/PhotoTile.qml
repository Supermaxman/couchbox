// A photo or video tile in a gallery grid: crisp thumbnail, subtle date tag, video duration badge.
import QtQuick

Item {
    id: tile
    property var asset: ({})
    property bool current: false
    implicitHeight: Math.round(width * 0.64)

    Rectangle {
        id: box
        anchors.fill: parent
        radius: I.radius
        color: I.panel
        clip: true

        Rectangle { anchors.fill: parent; color: "#141418" }

        Image {
            anchors.centerIn: parent
            visible: pic.status !== Image.Ready
            width: 48 * I.u; height: width; sourceSize: I.sz(width, height)
            source: I.icon("photo")
            opacity: 0.18
        }

        Image {
            id: pic
            anchors.fill: parent
            source: tile.asset.thumb || ""
            sourceSize: I.sz(tile.width, tile.height)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }

        Rectangle {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: parent.height * 0.38
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#0009090b" }
                GradientStop { position: 1.0; color: "#bf09090b" }
            }
        }

        Text {
            visible: !!tile.asset.shortDate
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: 14 * I.u; bottomMargin: 10 * I.u }
            text: tile.asset.shortDate || ""
            color: I.text2; font.family: I.font; font.pixelSize: 18 * I.u; font.weight: Font.Medium
        }

        // Video duration pill bottom-right
        Rectangle {
            visible: tile.asset.kind === "video"
            anchors { right: parent.right; bottom: parent.bottom; rightMargin: 12 * I.u; bottomMargin: 10 * I.u }
            width: durRow.implicitWidth + 20 * I.u; height: durRow.implicitHeight + 10 * I.u; radius: 8 * I.u
            color: "#cc0a0a0e"
            Row {
                id: durRow
                anchors.centerIn: parent
                spacing: 6 * I.u
                Image {
                    anchors.verticalCenter: parent.verticalCenter
                    width: 12 * I.u; height: width; sourceSize: I.sz(width, height)
                    source: I.icon("play")
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: tile.asset.durationLabel || "Video"
                    color: I.text; font.family: I.font; font.pixelSize: 17 * I.u; font.weight: Font.DemiBold
                }
            }
        }
    }

    Rectangle {
        anchors.fill: parent; anchors.margins: -I.ring
        radius: I.radius + I.ring
        color: "transparent"
        border.color: I.focus; border.width: I.ring
        visible: tile.current
    }

    scale: current ? I.lift : 1
    z: current ? 2 : 1
    Behavior on scale { NumberAnimation { duration: 120 } }
}
