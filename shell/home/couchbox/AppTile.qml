// couchbox: one tile of the home row: the app's artwork (rendered by couchbox-home from
// shell/theme/tiles), or its icon and name on a plain card when it has none. A Moment's tile
// (app.moment: Settings → Moments) shows what it plays, its name and its app; OK starts it.
// The morning show's (app.show: couchbox.show) shows its picture and day (ShowFace); OK opens it.
// Static 1.0x size on focus (zero expansion or layout shift), high-contrast dual focus ring,
// and unmistakable Move-mode state ("Moving" badge + directional swap chevrons).
import QtQuick
import QtQuick.Effects

import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
import org.kde.bigscreen as Bigscreen

Item {
    id: tile

    property var app            // {id (desktop file), app, name, icon, tile, glow, hideable} from HomeData
                                // (a Moment: {moment, name, title, art, plays, badge, glow})
    property bool playing: false        // a Moment's: it's the one playing now
    property bool current: false
    property bool dimmed: false
    property bool lifted: false         // being moved along the row
    property bool canMoveLeft: false
    property bool canMoveRight: false
    signal options(bool held)           // held: OK is still down (it opened them)
    signal dropped()
    signal startMoment()
    signal startShow()
    readonly property bool isMoment: !!(app && app.moment)
    readonly property bool isShow: !!(app && app.show)

    readonly property real radius: Math.round(width * 0.045)

    // Press confirmation without changing tile size
    property bool pressed: false
    onCurrentChanged: if (!current) pressed = false

    z: lifted ? 2 : current ? 1 : 0

    function launch() {
        if (isShow) { startShow(); return; }       // (Home.qml opens it, with the sound)
        Bigscreen.NavigationSoundEffects.playClickedSound();
        if (isMoment) { startMoment(); return; }
        const list = Plasmoid.applicationListModel;
        if (list.isApplicationRunning(app.id)) {
            list.maximizeApplication(app.id);
        } else {
            Plasmoid.showAppLaunchScreen(app.name, app.tile || app.icon);
            list.runApplication(app.id);
        }
    }

    // OK launches; held for half a second it opens the tile's options (as does Menu).
    // While the tile is being moved, OK drops it instead.
    property bool held: false
    Timer { id: hold; interval: 550; onTriggered: { tile.pressed = false; tile.held = true; tile.options(true); } }
    function press(event) {
        if (event.isAutoRepeat) return;
        if (tile.lifted) { tile.dropped(); return; }
        tile.held = false;
        tile.pressed = true;
        hold.restart();
    }
    function release(event) {
        if (event.isAutoRepeat || tile.lifted) return;
        tile.pressed = false;
        if (hold.running) { hold.stop(); launch(); }
    }
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Select) { press(event); event.accepted = true; }
        else if (event.key === Qt.Key_Menu && !tile.lifted) { tile.options(false); event.accepted = true; }
    }
    Keys.onReleased: (event) => {
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Select) { release(event); event.accepted = true; }
    }

    // Soft elevation shadow under the focused or carried tile
    MultiEffect {
        anchors.fill: card
        source: card
        shadowEnabled: true
        shadowColor: "black"
        shadowBlur: 0.95
        shadowVerticalOffset: Math.round(10 * Style.u)
        shadowOpacity: tile.lifted ? 0.8 : tile.current ? 0.65 : 0
        Behavior on shadowOpacity { NumberAnimation { duration: Style.duration } }
        visible: shadowOpacity > 0
    }

    Rectangle {
        id: card
        anchors.fill: parent
        radius: tile.radius
        color: "#1d2028"

        Image {
            id: art
            anchors.fill: parent
            source: tile.app && tile.app.tile ? "file://" + tile.app.tile : ""
            sourceSize: Style.sz(tile.width, tile.height)
            fillMode: Image.PreserveAspectCrop
            smooth: true
            mipmap: true
            visible: status === Image.Ready
        }

        Column {
            anchors.centerIn: parent
            width: parent.width - Math.round(24 * Style.u)
            spacing: Math.round(8 * Style.u)
            visible: !art.visible && !tile.isMoment && !tile.isShow
            Kirigami.Icon {
                anchors.horizontalCenter: parent.horizontalCenter
                width: tile.height * 0.42
                height: width
                source: tile.app ? tile.app.icon : ""
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                text: tile.app ? tile.app.name : ""
                color: Style.text
                font.family: Style.font
                font.pixelSize: Style.tBody
                font.weight: Font.DemiBold
            }
        }

        Loader {
            anchors.fill: parent
            active: tile.isMoment
            sourceComponent: momentFace
        }
        ShowFace {
            anchors.fill: parent
            visible: tile.isShow
            show: tile.isShow ? tile.app : null
            radius: tile.radius
        }

        // Unfocused tiles sit back gently while the row has focus
        Rectangle {
            anchors.fill: parent
            radius: tile.radius
            color: "black"
            opacity: tile.dimmed ? 0.28 : 0
            Behavior on opacity { NumberAnimation { duration: Style.duration } }
        }

        // Crisp subtle press confirmation (no size shift)
        Rectangle {
            anchors.fill: parent
            radius: tile.radius
            color: "white"
            opacity: tile.pressed ? 0.14 : 0
            Behavior on opacity { NumberAnimation { duration: Style.pressDuration } }
        }
    }

    // Dual-contrast focus ring: dark isolation halo + bright outer ring (>=15:1 on both #000 and #fff)
    Rectangle {
        anchors.fill: parent
        anchors.margins: -(Style.haloWidth + Style.ringWidth)
        radius: tile.radius + Style.haloWidth + Style.ringWidth
        color: "transparent"
        border.color: tile.lifted ? Style.moveAccent : Style.ring
        border.width: Style.ringWidth
        opacity: (tile.current || tile.lifted) ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Style.duration } }
        Behavior on border.color { ColorAnimation { duration: Style.duration } }
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: -Style.haloWidth
        radius: tile.radius + Style.haloWidth
        color: "transparent"
        border.color: Style.ringHalo
        border.width: Style.haloWidth
        opacity: (tile.current || tile.lifted) ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Style.duration } }
    }

    // Move-mode state: compact "Moving" badge above ring + directional ‹ / › swap cues inside tile edges
    Rectangle {
        id: moveBadge
        objectName: "moveBadge"
        anchors {
            bottom: parent.top
            bottomMargin: Style.haloWidth + Style.ringWidth + Math.round(6 * Style.u)
            horizontalCenter: parent.horizontalCenter
        }
        width: moveLabel.implicitWidth + Math.round(20 * Style.u)
        height: moveLabel.implicitHeight + Math.round(8 * Style.u)
        radius: height / 2
        color: Style.moveAccent
        visible: tile.lifted
        Text {
            id: moveLabel
            anchors.centerIn: parent
            text: "Moving"
            color: Style.moveInk
            font.family: Style.font
            font.pixelSize: Style.tBadge
            font.weight: Font.Bold
        }
    }

    Rectangle {
        objectName: "moveLeftCue"
        visible: tile.lifted && tile.canMoveLeft
        anchors { left: parent.left; leftMargin: Math.round(6 * Style.u); verticalCenter: parent.verticalCenter }
        width: Math.max(18, Math.round(28 * Style.u))
        height: Math.max(26, Math.round(40 * Style.u))
        radius: width / 2
        color: Style.moveAccent
        border.color: Style.ringHalo
        border.width: Math.max(1, Math.round(2 * Style.u))
        Text {
            anchors.centerIn: parent
            anchors.horizontalCenterOffset: -1
            text: "‹"
            color: Style.moveInk
            font.family: Style.font
            font.pixelSize: Math.max(16, Math.round(26 * Style.u))
            font.weight: Font.Bold
        }
    }
    Rectangle {
        objectName: "moveRightCue"
        visible: tile.lifted && tile.canMoveRight
        anchors { right: parent.right; rightMargin: Math.round(6 * Style.u); verticalCenter: parent.verticalCenter }
        width: Math.max(18, Math.round(28 * Style.u))
        height: Math.max(26, Math.round(40 * Style.u))
        radius: width / 2
        color: Style.moveAccent
        border.color: Style.ringHalo
        border.width: Math.max(1, Math.round(2 * Style.u))
        Text {
            anchors.centerIn: parent
            anchors.horizontalCenterOffset: 1
            text: "›"
            color: Style.moveInk
            font.family: Style.font
            font.pixelSize: Math.max(16, Math.round(26 * Style.u))
            font.weight: Font.Bold
        }
    }

    Text {
        anchors {
            top: parent.bottom
            topMargin: Style.haloWidth + Style.ringWidth + Math.round(8 * Style.u)
            horizontalCenter: parent.horizontalCenter
        }
        width: Math.min(implicitWidth, tile.width)
        elide: Text.ElideRight
        text: tile.app ? (tile.isMoment ? (tile.app.title || "") : tile.app.name) : ""
        color: Style.text
        font.family: Style.font
        font.pixelSize: Style.tBody
        font.weight: Font.DemiBold
        opacity: (tile.current || tile.lifted) && !tile.isShow ? 1 : 0        // (the show's face says it)
        Behavior on opacity { NumberAnimation { duration: Style.duration } }
    }

    MouseArea {
        anchors.fill: parent
        onClicked: {
            tile.ListView.view.currentIndex = index;
            tile.ListView.view.forceActiveFocus();
            tile.launch();
        }
    }

    // A Moment: its picture (or its app's colour), its name, its app's tile small, and Playing
    Component {
        id: momentFace
        Item {
            readonly property color tint: tile.app && tile.app.glow ? tile.app.glow : Style.moveAccent
            readonly property color pillBg: Style.pillColor(tint)
            Rectangle {
                anchors.fill: parent
                radius: tile.radius
                visible: pic.status !== Image.Ready
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Qt.darker(tint, 2.2) }
                    GradientStop { position: 1; color: Qt.darker(tint, 4.0) }
                }
            }
            Image {
                id: pic
                anchors.fill: parent
                source: tile.app && tile.app.art ? tile.app.art : ""
                sourceSize: Style.sz(tile.width, tile.height)
                asynchronous: true
                fillMode: Image.PreserveAspectCrop
                smooth: true
                mipmap: true
                visible: false
            }
            // rounded like the card, with a shade at the bottom for the name
            Rectangle { id: picMask; anchors.fill: parent; radius: tile.radius; visible: false; layer.enabled: true }
            MultiEffect {
                anchors.fill: parent
                source: pic
                maskEnabled: true
                maskSource: picMask
                visible: pic.status === Image.Ready
            }
            Rectangle {
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                height: parent.height * 0.68
                radius: tile.radius
                gradient: Gradient {
                    GradientStop { position: 0; color: "transparent" }
                    GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.88) }
                }
            }
            Text {
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Math.round(parent.height * 0.09) }
                text: tile.app ? tile.app.name : ""
                color: "#ffffff"
                elide: Text.ElideRight
                maximumLineCount: 2
                wrapMode: Text.WordWrap
                font.family: Style.font
                font.pixelSize: Math.min(Math.round(parent.height * 0.24), Style.tBody)
                font.weight: Font.Bold
            }
            Rectangle {                     // the app it plays in: its tile, scaled proportionally
                anchors { left: parent.left; top: parent.top; margins: Math.round(8 * Style.u) }
                width: Math.max(24, Math.round(52 * Style.u))
                height: Math.max(14, Math.round(30 * Style.u))
                radius: Math.max(3, Math.round(5 * Style.u))
                color: Qt.rgba(0, 0, 0, 0.78)
                border.color: Qt.rgba(1, 1, 1, 0.32)
                border.width: 1
                clip: true
                visible: badgeArt.status === Image.Ready
                Image {
                    id: badgeArt
                    anchors.fill: parent
                    anchors.margins: 1
                    source: tile.app && tile.app.badge ? "file://" + tile.app.badge : ""
                    sourceSize: Style.sz(width, height)
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    mipmap: true
                }
            }
            Rectangle {                     // the one playing now (WCAG AA >= 4.5:1 guaranteed)
                anchors { right: parent.right; top: parent.top; margins: Math.round(8 * Style.u) }
                visible: tile.playing
                width: playingText.implicitWidth + Math.round(16 * Style.u)
                height: playingText.implicitHeight + Math.round(6 * Style.u)
                radius: height / 2
                color: pillBg
                Text {
                    id: playingText
                    anchors.centerIn: parent
                    text: "Playing"
                    color: Style.inkFor(pillBg)
                    font.family: Style.font
                    font.pixelSize: Style.tBadge
                    font.weight: Font.Bold
                }
            }
        }
    }
}
