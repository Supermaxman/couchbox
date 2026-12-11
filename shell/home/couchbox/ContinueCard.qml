// couchbox: one card of the Continue watching row: the picture, the app's badge (scaled to
// <=22% of card width), how far along (a bar in the app's colour) or LIVE, and legible title
// and episode details underneath. Static 1.0x size on focus with a dual-contrast focus ring.
// Plain Qt Quick (no Plasma), so couchbox-ontv can draw it off screen for the screenshots.
import QtQuick

Item {
    id: card

    property var item: ({})     // {app, name, title, subtitle, art, fit, progress, left, live, viewers} (couchbox.ontv)
    property var app: null      // its home row entry: {tile, glow} for the badge and the colour
    property bool current: false
    property bool dimmed: false

    readonly property real radius: Math.round(width * 0.045)
    readonly property color tint: app && app.glow ? app.glow : Style.moveAccent

    property bool pressed: false          // OK is down on it
    z: current ? 1 : 0

    // Soft elevation shadow under the focused card (static 1.0x card size)
    Rectangle {
        anchors.fill: frame
        anchors.topMargin: Math.round(8 * Style.u)
        anchors.bottomMargin: -Math.round(8 * Style.u)
        radius: card.radius
        color: "black"
        opacity: card.current ? 0.42 : 0
        Behavior on opacity { NumberAnimation { duration: Style.duration } }
    }

    Rectangle {
        id: frame
        anchors.fill: parent
        radius: card.radius
        color: "#1d2028"
        clip: true

        // No picture (or it didn't load): the app's colour, and the title on it
        Rectangle {
            anchors.fill: parent
            visible: art.status !== Image.Ready
            radius: card.radius
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Qt.darker(card.tint, 2.6) }
                GradientStop { position: 1; color: Qt.darker(card.tint, 4.2) }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - Math.round(28 * Style.u)
                text: card.item.title || ""
                color: Style.text
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                font.family: Style.font
                font.pixelSize: Style.tBody
                font.weight: Font.Bold
            }
        }

        Image {
            id: art
            anchors.fill: parent
            source: card.item.art || ""
            sourceSize: Style.sz(card.width, card.height)
            asynchronous: true
            fillMode: card.item.fit ? Image.PreserveAspectFit : Image.PreserveAspectCrop
            smooth: true
            mipmap: true
            visible: status === Image.Ready
        }

        // How far along
        Rectangle {
            visible: (card.item.progress || 0) > 0 && !card.item.live
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: Math.max(4, Math.round(6 * Style.u))
            color: Qt.rgba(0, 0, 0, 0.62)
            Rectangle {
                width: parent.width * Math.min(1, card.item.progress || 0)
                height: parent.height
                color: Qt.lighter(card.tint, 1.25)
            }
        }

        // Unfocused cards sit back gently while the row has focus
        Rectangle {
            anchors.fill: parent
            radius: card.radius
            color: "black"
            opacity: card.dimmed ? 0.28 : 0
            Behavior on opacity { NumberAnimation { duration: Style.duration } }
        }

        // Crisp subtle press confirmation (no size shift)
        Rectangle {
            anchors.fill: parent
            radius: card.radius
            color: "white"
            opacity: card.pressed ? 0.14 : 0
            Behavior on opacity { NumberAnimation { duration: Style.pressDuration } }
        }
    }

    // The app: its tile scaled cleanly (<=21% of card width at every scale), or its name on a plate
    Rectangle {
        id: badge
        objectName: "continueAppBadge"
        anchors { left: parent.left; top: parent.top; margins: Math.max(5, Math.round(8 * Style.u)) }
        readonly property bool tiled: badgeArt.status === Image.Ready
        readonly property real maxBadgeW: Math.round(card.width * 0.21)
        readonly property real maxBadgeH: Math.round(maxBadgeW * 9 / 16)
        width: tiled ? maxBadgeW : Math.min(card.width * 0.48, badgeName.implicitWidth + Math.round(14 * Style.u))
        height: tiled ? maxBadgeH : Math.max(Math.round(24 * Style.tu), badgeName.implicitHeight + Math.round(6 * Style.u))
        radius: Math.max(4, Math.round(6 * Style.u))
        color: Qt.rgba(0, 0, 0, 0.78)
        border.color: Qt.rgba(1, 1, 1, 0.35)
        border.width: 1
        clip: true
        Image {
            id: badgeArt
            anchors.fill: parent
            anchors.margins: 1
            source: card.app && card.app.tile ? "file://" + card.app.tile : ""
            sourceSize: Style.sz(badge.maxBadgeW, badge.maxBadgeH)
            fillMode: Image.PreserveAspectCrop
            smooth: true
            mipmap: true
            visible: status === Image.Ready
        }
        Text {
            id: badgeName
            anchors.centerIn: parent
            width: Math.min(implicitWidth, parent.width - Math.round(10 * Style.u))
            elide: Text.ElideRight
            visible: !badge.tiled
            text: card.item.name || card.item.app || ""
            color: Style.text
            font.family: Style.font
            font.pixelSize: Style.tBadge
            font.weight: Font.Bold
        }
    }

    // LIVE (Twitch): #dc2626 + #ffffff achieves 4.83:1 WCAG AA contrast
    Rectangle {
        visible: !!card.item.live
        anchors { right: parent.right; top: parent.top; margins: Math.max(5, Math.round(8 * Style.u)) }
        width: liveText.implicitWidth + Math.round(14 * Style.u)
        height: liveText.implicitHeight + Math.round(5 * Style.u)
        radius: Math.max(3, Math.round(5 * Style.u))
        color: "#dc2626"
        Text {
            id: liveText
            anchors.centerIn: parent
            text: "LIVE"
            color: "#ffffff"
            font.family: Style.font
            font.pixelSize: Style.tBadge
            font.weight: Font.Black
        }
    }

    // Dual-contrast focus ring: dark isolation halo + bright outer ring (>=15:1 on snowy/white art too)
    Rectangle {
        anchors.fill: parent
        anchors.margins: -(Style.haloWidth + Style.ringWidth)
        radius: card.radius + Style.haloWidth + Style.ringWidth
        color: "transparent"
        border.color: Style.ring
        border.width: Style.ringWidth
        opacity: card.current ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Style.duration } }
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: -Style.haloWidth
        radius: card.radius + Style.haloWidth
        color: "transparent"
        border.color: Style.ringHalo
        border.width: Style.haloWidth
        opacity: card.current ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Style.duration } }
    }

    Column {
        anchors {
            top: parent.bottom
            topMargin: Style.haloWidth + Style.ringWidth + Math.round(8 * Style.u)
            left: parent.left
            right: parent.right
        }
        spacing: Math.max(1, Math.round(3 * Style.u))
        Text {
            width: parent.width
            text: card.item.title || ""
            elide: Text.ElideRight
            color: Style.text
            font.family: Style.font
            font.pixelSize: Style.tBody
            font.weight: Font.DemiBold
        }
        Text {
            width: parent.width
            text: [card.item.subtitle, card.item.live ? card.item.viewers : card.item.left].filter(x => !!x).join("  ·  ")
            elide: Text.ElideRight
            color: Style.textDim
            font.family: Style.font
            font.pixelSize: Style.tMeta
            font.weight: Font.Medium
        }
    }
}
