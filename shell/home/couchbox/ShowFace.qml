// couchbox: the morning show's tile face (couchbox.show's tile): yesterday's backyard at midday
// (or a clip's still), and over a shade at the bottom its name and its day and length. Without
// a picture, dawn: deep blue into amber with the sun coming up. Plain Qt Quick, so couchbox-ontv
// can draw it off screen.
import QtQuick

Item {
    id: face
    property var show: null              // couchbox.show's tile: {name, subtitle, art}
    property real radius: 12

    Rectangle {                          // dawn, until (or without) the picture
        anchors.fill: parent
        radius: face.radius
        visible: pic.status !== Image.Ready
        clip: true
        gradient: Gradient {
            GradientStop { position: 0; color: "#1b2547" }
            GradientStop { position: 0.62; color: "#7a3f4a" }
            GradientStop { position: 1; color: "#f2a541" }
        }
        Rectangle {                      // the sun, half up
            width: parent.height * 0.7; height: width; radius: width / 2
            x: parent.width * 0.68 - width / 2
            y: parent.height * 0.86 - height / 2
            gradient: Gradient {
                GradientStop { position: 0; color: "#ffe2a1" }
                GradientStop { position: 1; color: "#f7b955" }
            }
            opacity: 0.9
        }
    }
    Rectangle {                          // the picture (as Continue watching's cards)
        anchors.fill: parent
        radius: face.radius
        color: "transparent"
        clip: true
        Image {
            id: pic
            anchors.fill: parent
            source: face.show && face.show.art ? face.show.art : ""
            sourceSize: Style.sz(face.width, face.height)
            asynchronous: true
            fillMode: Image.PreserveAspectCrop
            smooth: true
            mipmap: true
        }
    }
    Rectangle {                          // stronger shade for 10-foot legibility over bright daytime photos
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: parent.height * 0.78
        radius: face.radius
        gradient: Gradient {
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 0.45; color: Qt.rgba(0, 0, 0, 0.48) }
            GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.90) }
        }
    }
    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Math.round(face.height * 0.08) }
        spacing: Math.max(1, Math.round(face.height * 0.02))
        Text {
            width: parent.width
            text: face.show ? face.show.name : ""
            color: "#ffffff"
            elide: Text.ElideRight
            font.family: Style.font
            font.pixelSize: Math.min(Math.round(face.height * 0.25), Math.max(Style.tBody, Math.round(face.height * 0.19)))
            font.weight: Font.Bold
        }
        Text {
            width: parent.width
            text: face.show ? face.show.subtitle || "" : ""
            color: "#ffe4b5"
            elide: Text.ElideRight
            font.family: Style.font
            font.pixelSize: Math.min(Math.round(face.height * 0.20), Style.tMeta)
            font.weight: Font.DemiBold
        }
    }
}
