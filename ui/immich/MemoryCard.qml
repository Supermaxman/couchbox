// A Memory card (Memories landing row): scenic cover, item count pill, title and date/location.
import QtQuick

Item {
    id: card
    property var memory: ({})
    property bool current: false
    implicitHeight: Math.round(width * 0.64)

    Rectangle {
        id: box
        anchors.fill: parent
        radius: 18 * I.u
        color: I.panel
        clip: true

        Rectangle { anchors.fill: parent; color: "#141418" }

        Image {
            anchors.centerIn: parent
            visible: pic.status !== Image.Ready
            width: 58 * I.u; height: width; sourceSize: I.sz(width, height)
            source: I.icon("photo")
            opacity: 0.2
        }

        Image {
            id: pic
            anchors.fill: parent
            source: card.memory.cover || ""
            sourceSize: I.sz(card.width, card.height)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }

        // Bottom gradient scrim for legible white text over any photo
        Rectangle {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: parent.height * 0.58
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#0009090b" }
                GradientStop { position: 0.55; color: "#a609090b" }
                GradientStop { position: 1.0; color: "#e609090b" }
            }
        }

        // Item count pill top-right
        Rectangle {
            visible: (card.memory.count || 0) > 0
            anchors { right: parent.right; top: parent.top; margins: 16 * I.u }
            width: cntText.implicitWidth + 24 * I.u; height: cntText.implicitHeight + 12 * I.u; radius: height / 2
            color: "#cc0a0a0e"
            Text {
                id: cntText; anchors.centerIn: parent
                text: (card.memory.count || 0) + ((card.memory.count || 0) === 1 ? " item" : " items")
                color: I.text2; font.family: I.font; font.pixelSize: 19 * I.u; font.weight: Font.DemiBold
            }
        }

        Column {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 22 * I.u }
            spacing: 4 * I.u
            Text {
                width: parent.width
                text: card.memory.title || "Memory"
                color: I.text; font.family: I.font; font.pixelSize: 28 * I.u; font.weight: Font.Bold
                elide: Text.ElideRight; maximumLineCount: 1
            }
            Text {
                width: parent.width
                visible: !!card.memory.subtitle
                text: card.memory.subtitle || ""
                color: I.text2; font.family: I.font; font.pixelSize: 20 * I.u
                elide: Text.ElideRight; maximumLineCount: 1
            }
        }
    }

    Rectangle {
        anchors.fill: parent; anchors.margins: -I.ring
        radius: 18 * I.u + I.ring
        color: "transparent"
        border.color: I.focus; border.width: I.ring
        visible: card.current
    }

    scale: current ? I.lift : 1
    z: current ? 2 : 1
    Behavior on scale { NumberAnimation { duration: 120 } }
}
