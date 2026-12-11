// Couchbox: the app row of the home screen, in the order chosen in Settings (HomeData, from
// couchboxd). Hold OK (or press Menu) on an app for its options; "Move" carries it cleanly
// inside the rail: Left and Right swap it, OK drops it, Back puts it back, and Up/Down stay
// locked while moving. A calm glow in the focused app's colour sits behind.
// The morning show's tile (couchbox.show, mornings until noon) comes first, then Moments
// (Settings → Moments), each a tile that starts it; the first app has the focus when the row
// appears, so Left reaches them. OK on the show's tile opens the Morning show app.
// Under it, Continue watching (ContinueRow, when there's something to continue): Down reaches it,
// OK plays the card in its app (couchbox-ontv --open), holding OK (or Menu) opens its options
// (TileMenu: Remove, Don't show the app here), Up or Back return to the apps.
import QtQuick
import QtQuick.Shapes
import QtQuick.Window

import org.kde.plasma.plasmoid
import org.kde.plasma.plasma5support as P5Support
import org.kde.bigscreen as Bigscreen


FocusScope {
    id: root

    property Item navigationUp

    readonly property bool handlesBack: tileMenu.visible || root.moving || continueRow.activeFocus
    function handleBack() {
        if (tileMenu.visible) { tileMenu.close(); return true; }
        if (root.moving) { root.drop(false); return true; }
        if (continueRow.activeFocus) { continueRow.leave(); return true; }
        return false;
    }

    // Moving a tile: a local copy of the row while it's carried
    property bool moving: false
    property var order: []
    property int movedFrom: -1
    function startMove() {
        const cur = HomeData.rowApps[row.currentIndex];
        if (!cur || cur.hideable === false || cur.moment || cur.show) return;
        order = HomeData.rowApps.slice();
        movedFrom = row.currentIndex;
        moving = true;
        row.forceActiveFocus();
    }
    function carry(d) {
        const i = row.currentIndex, j = i + d;
        if (i < 0 || i >= order.length || order[i].hideable === false) return;
        if (j < 0 || j >= order.length || order[j].hideable === false) return;
        const o = order.slice(); const t = o[i]; o[i] = o[j]; o[j] = t;
        order = o;
        row.currentIndex = j;
        remember();
        Bigscreen.NavigationSoundEffects.playMovingSound();
    }
    function drop(keep) {
        const idx = row.currentIndex;
        const a = order[idx];
        moving = false;
        if (keep && a && idx !== movedFrom) tileMenu.run("couchbox home move " + a.app + " " + (idx - root.lead));
        else row.currentIndex = movedFrom;
    }

    // Six static-size tiles fill the track cleanly; extra tiles clip inside the rail and scroll
    readonly property int gap: Math.max(10, Math.round(24 * Style.u))
    readonly property real tileWidth: Math.floor((width - gap * 5) / 6)
    readonly property real tileHeight: Math.round(tileWidth * 9 / 16)
    readonly property real trackWidth: tileWidth * 6 + gap * 5
    readonly property real trackX: Math.floor((width - trackWidth) / 2)
    readonly property int ringPad: Style.ringPad
    readonly property int rowTopPad: Math.round(32 * Style.tu) + ringPad + Math.round(6 * Style.u)
    readonly property int rowBottomPad: ringPad + Math.round(14 * Style.u) + Math.round(32 * Style.tu)

    readonly property var currentApp: row.model[row.currentIndex] || null
    readonly property int lead: HomeData.rowApps.filter(a => !!a.moment || !!a.show).length    // the show's and Moments' tiles, before the apps
    // A new row (an app renamed, a Moment taught) keeps the same tile in focus, else the first app
    property string focusedId: ""                // the tile last moved to (Left, Right)
    function remember() { if (row.model[row.currentIndex]) focusedId = row.model[row.currentIndex].id; }
    readonly property bool hasContinue: continueRow.shown

    // Continue watching: open a card in its app, as a tile would (the app's window to the front if
    // it runs, else its launch screen), and couchbox-ontv takes it to the item.
    function openItem(it) {
        Bigscreen.NavigationSoundEffects.playClickedSound();
        const list = Plasmoid.applicationListModel;
        const a = continueRow.appOf(it.app);
        if (it.desktop && list.isApplicationRunning(it.desktop)) list.maximizeApplication(it.desktop);
        else Plasmoid.showAppLaunchScreen(a ? a.name : it.name, a ? (a.tile || a.icon) : "");
        exec.connectSource("/usr/lib/couchbox/bin/couchbox-ontv --open " + quote(it.target));
    }
    // A Moment's tile: the voice service plays it (couchboxd hands it on), its app comes forward
    function startMoment(id) { exec.connectSource("/usr/bin/couchbox moment start " + quote(id)); }
    function quote(s) { return "'" + String(s).replace(/'/g, "'\\''") + "'"; }
    // The home screen came to the front: focus back where it was, and ask for a fresh
    // Continue watching (something was probably just watched)
    function becameVisible() {
        forceActiveFocus();
        if (HomeData.continueFile) exec.connectSource("/usr/lib/couchbox/bin/couchbox-ontv --refresh");
    }
    P5Support.DataSource {
        id: exec
        engine: "executable"
        onNewData: (source, data) => disconnectSource(source)
    }

    // Calm glow behind the focused tile, in its app's colour (data-couchbox-glow in the tile SVG).
    // Capped at 0.22 opacity so secondary text keeps >= 5.6:1 WCAG contrast even over bright yellow glows.
    Shape {
        id: glow
        readonly property real radius: root.tileWidth * 2.2
        readonly property real centerX: root.trackX + (row.currentItem ? row.currentItem.x - row.contentX + root.tileWidth / 2 : 0)
        property color color: root.currentApp && root.currentApp.glow ? root.currentApp.glow : Style.moveAccent
        Behavior on color { ColorAnimation { duration: 320 } }
        x: centerX - radius
        y: rowClip.y + root.rowTopPad + root.tileHeight / 2 - radius
        width: radius * 2
        height: radius * 2
        Behavior on x { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
        opacity: row.activeFocus ? 0.22 : 0.10
        Behavior on opacity { NumberAnimation { duration: 280 } }
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: glow.radius; centerY: glow.radius
                centerRadius: glow.radius
                focalX: glow.radius; focalY: glow.radius
                GradientStop { position: 0; color: glow.color }
                GradientStop { position: 0.35; color: Qt.rgba(glow.color.r, glow.color.g, glow.color.b, 0.35) }
                GradientStop { position: 1; color: "transparent" }
            }
            PathRectangle { x: 0; y: 0; width: glow.width; height: glow.height }
        }
    }

    // Clipped track: allows dual focus ring + Moving pill + app title while clipping off-screen tiles
    // cleanly before the 5% overscan gutter so scrolled tiles never bleed under edge chevrons.
    Item {
        id: rowClip
        x: root.trackX - root.ringPad
        y: 0
        width: root.trackWidth + root.ringPad * 2
        height: root.rowTopPad + root.tileHeight + root.rowBottomPad
        clip: true

        ListView {
            id: row
            x: root.ringPad
            y: root.rowTopPad
            width: root.trackWidth
            height: root.tileHeight
            orientation: ListView.Horizontal
            spacing: root.gap
            clip: false
            focus: true
            keyNavigationEnabled: true
            highlightMoveDuration: Style.duration
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 0
            preferredHighlightEnd: width
            boundsBehavior: Flickable.StopAtBounds
            model: root.moving ? root.order : HomeData.rowApps
            onModelChanged: Qt.callLater(() => {
                const i = model.findIndex(a => a.id === root.focusedId);
                currentIndex = i >= 0 ? i : Math.min(root.lead, count - 1);
            })

            delegate: AppTile {
                width: root.tileWidth
                height: root.tileHeight
                app: modelData
                current: ListView.isCurrentItem && row.activeFocus
                dimmed: row.activeFocus && !ListView.isCurrentItem
                lifted: root.moving && ListView.isCurrentItem
                canMoveLeft: root.moving && ListView.isCurrentItem && index > 0 && !!root.order[index - 1] && root.order[index - 1].hideable !== false
                canMoveRight: root.moving && ListView.isCurrentItem && index + 1 < root.order.length && !!root.order[index + 1] && root.order[index + 1].hideable !== false
                playing: !!modelData.moment && modelData.moment === HomeData.activeMoment
                onOptions: (held) => {
                    if (!root.moving && !modelData.show)
                        tileMenu.open(modelData, row, held, !modelData.moment && Plasmoid.applicationListModel.isApplicationRunning(modelData.id));
                }
                onStartMoment: root.startMoment(modelData.moment)
                onStartShow: root.openItem(modelData)
                onDropped: root.drop(true)
            }

            Keys.onUpPressed: (event) => {
                if (!root.moving && root.navigationUp) {
                    Bigscreen.NavigationSoundEffects.playMovingSound();
                    root.navigationUp.forceActiveFocus();
                }
                event.accepted = true;
            }
            Keys.onDownPressed: (event) => {
                if (!root.moving && continueRow.shown) {
                    Bigscreen.NavigationSoundEffects.playMovingSound();
                    continueRow.forceActiveFocus();
                }
                event.accepted = true;
            }
            Keys.onEscapePressed: (event) => { if (root.moving) root.drop(false); else event.accepted = false; }
            Keys.onBackPressed: (event) => { if (root.moving) root.drop(false); else event.accepted = false; }
            Keys.onLeftPressed: (event) => {
                if (root.moving) { root.carry(-1); event.accepted = true; return; }
                if (currentIndex > 0) {
                    Bigscreen.NavigationSoundEffects.playMovingSound();
                    decrementCurrentIndex();
                    root.remember();
                }
                event.accepted = true;
            }
            Keys.onRightPressed: (event) => {
                if (root.moving) { root.carry(1); event.accepted = true; return; }
                if (currentIndex < count - 1) {
                    Bigscreen.NavigationSoundEffects.playMovingSound();
                    incrementCurrentIndex();
                    root.remember();
                }
                event.accepted = true;
            }
        }
    }

    // Overflow cues strictly inside the outer 5% margin gutter (zero overlap with tiles or rings)
    component More: Rectangle {
        property ListView list
        property real tileHeight
        property real tileY
        property real gutterWidth
        property real trackLeft
        property real trackRight
        property real pad
        property bool start: false
        readonly property bool more: !!list && (start ? list.visibleArea.xPosition > 0.005
                                                      : list.visibleArea.xPosition + list.visibleArea.widthRatio < 0.995)
        readonly property real availableGutter: Math.max(16, gutterWidth - pad)
        width: Math.min(Math.max(16, Math.round(36 * Style.u)), Math.max(14, availableGutter - 6))
        height: Math.max(34, Math.round(70 * Style.u))
        radius: width / 2
        x: start
            ? -gutterWidth + Math.max(2, (gutterWidth + trackLeft - pad - width) / 2)
            : trackRight + pad + Math.max(2, (gutterWidth - pad - width) / 2)
        y: tileY + (tileHeight - height) / 2
        color: Style.gutterBg
        border.color: Style.gutterBorder
        border.width: 1
        opacity: more ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 180 } }
        Text {
            anchors.centerIn: parent
            anchors.horizontalCenterOffset: parent.start ? -1 : 1
            text: parent.start ? "‹" : "›"
            color: Style.text
            font.family: Style.font
            font.pixelSize: Math.max(18, Math.round(34 * Style.u))
            font.weight: Font.Light
        }
    }
    More {
        objectName: "appMoreLeft"
        list: row; tileHeight: root.tileHeight; tileY: rowClip.y + root.rowTopPad
        gutterWidth: root.x; trackLeft: root.trackX; trackRight: root.trackX + root.trackWidth; pad: root.ringPad
        start: true
    }
    More {
        objectName: "appMoreRight"
        list: row; tileHeight: root.tileHeight; tileY: rowClip.y + root.rowTopPad
        gutterWidth: root.x; trackLeft: root.trackX; trackRight: root.trackX + root.trackWidth; pad: root.ringPad
    }

    // Fixed-width pagination ticks: active tick changes colour/opacity only (zero horizontal shift)
    Row {
        id: dots
        visible: row.count > 1 && row.contentWidth > row.width + 2
        anchors.horizontalCenter: parent.horizontalCenter
        y: rowClip.y + rowClip.height + Math.round(6 * Style.u)
        spacing: Math.max(5, Math.round(10 * Style.u))
        Repeater {
            model: row.count
            Rectangle {
                required property int index
                readonly property bool here: index === row.currentIndex
                width: Math.max(9, Math.round(18 * Style.u))
                height: Math.max(3, Math.round(6 * Style.u))
                radius: height / 2
                color: here ? Style.text : Style.textDim
                opacity: here ? 1 : 0.35
                Behavior on opacity { NumberAnimation { duration: Style.duration } }
            }
        }
    }

    ContinueRow {
        id: continueRow
        anchors { left: parent.left; right: parent.right }
        y: dots.visible ? dots.y + dots.height + Math.round(28 * Style.u) : rowClip.y + rowClip.height + Math.round(20 * Style.u)
        visible: continueRow.shown
        items: HomeData.continueItems
        apps: HomeData.apps
        navigationUp: row
        cardWidth: root.tileWidth
        cardHeight: root.tileHeight
        gap: root.gap
        trackX: root.trackX
        trackWidth: root.trackWidth
        gutterWidth: root.x
        onOpened: (it) => root.openItem(it)
        onOptions: (it, held) => tileMenu.openCard(it, continueRow, held)
        onMoved: Bigscreen.NavigationSoundEffects.playMovingSound()
    }

    TileMenu {
        id: tileMenu
        parent: root.Window.contentItem || root
        anchors.fill: parent
        onMoveRequested: root.startMove()
        onStartRequested: if (root.currentApp && root.currentApp.moment) root.startMoment(root.currentApp.moment)
        onRestarting: (a) => Plasmoid.showAppLaunchScreen(a.name, a.tile || a.icon)
        onRestarted: (a) => Plasmoid.applicationListModel.runApplication(a.id)
        onRemoved: (c) => HomeData.dismiss(c.key)
    }
}
