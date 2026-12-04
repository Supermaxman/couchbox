// A panel beside the player (the video shrinks to its left), as YouTube's TV app opens them:
// channel, notifications, Save, Settings, Quality, Speed, Subtitles/closed captions, Caption style,
// Audio track, and Auto-translated. Scrolls smoothly when a list is tall, and slides directionally
// when stepping into or back out of a sub-menu.
import QtQuick

FocusScope {
    id: panel
    property string title: ""
    property string subtitle: ""
    property string avatar: ""                // the channel panel: a large picture, the name and a line
    property string name: ""
    property string line: ""
    property var options: []                  // [{label, sub?, icon?, value?, checked?, toggle?, on?, chevron?, swatch?, trailing?, section?}]
    property int index: 0
    property string note: ""                  // under the options (nothing to show yet...)
    readonly property bool channel: !!name    // the channel's panel: its rows 95 tall, Medium, a larger bell
    readonly property bool levels: title === "Notifications"   // the bell's levels: higher, Medium labels
    signal picked(int index)
    signal closed()
    x: 1254 * Y.u
    width: 612 * Y.u
    height: parent ? parent.height : 0

    // opening: in from the right; closing: out, quicker
    property bool open: false
    visible: open || opacity > 0
    opacity: open ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: panel.open ? Y.tPanel : Y.tOut; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
    transform: Translate {
        x: panel.open ? 0 : 56 * Y.u
        Behavior on x { NumberAnimation { duration: Y.tPanel; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
    }

    // directional slide when switching between sub-menus (1: forward from right, -1: back from left)
    property real subProgress: 1
    property int subDir: 1
    function transition(dir) {
        if (!open || Y.shot) { subProgress = 1; return; }
        subDir = dir || 1;
        subAnim.restart();
    }
    NumberAnimation { id: subAnim; target: panel; property: "subProgress"; from: 0; to: 1; duration: 180; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve }

    Keys.onUpPressed: index = Math.max(0, index - 1)
    Keys.onDownPressed: index = Math.min(options.length - 1, index + 1)
    Keys.onReturnPressed: e => { if (!e.isAutoRepeat && options.length) picked(index); }
    Keys.onEnterPressed: e => { if (!e.isAutoRepeat && options.length) picked(index); }
    Keys.onEscapePressed: e => { if (!e.isAutoRepeat) closed(); }
    Keys.onBackPressed: e => { if (!e.isAutoRepeat) closed(); }
    Keys.onLeftPressed: {}
    Keys.onRightPressed: {}

    Item {
        id: content
        anchors.fill: parent
        opacity: 0.25 + 0.75 * panel.subProgress
        transform: Translate { x: (1 - panel.subProgress) * 44 * Y.u * panel.subDir }

        Column {
            id: header
            width: parent.width
            y: (panel.channel ? 28 : 38) * Y.u
            spacing: 12 * Y.u
            RoundImage {
                visible: !!panel.name
                width: 342 * Y.u; height: width
                anchors.horizontalCenter: parent.horizontalCenter
                source: panel.avatar
                fallback: panel.name
            }
            Text {
                visible: !!panel.name
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                topPadding: 18 * Y.u
                text: panel.name
                color: Y.text; font.family: Y.font; font.pixelSize: 36 * Y.u; font.weight: Font.Bold
                elide: Text.ElideRight
            }
            Text {
                visible: !!panel.line
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: panel.line
                color: Y.dim; font.family: Y.font; font.pixelSize: 28 * Y.u
                elide: Text.ElideRight
            }
            Text {
                visible: !!panel.title
                width: parent.width
                text: panel.title
                color: Y.text; font.family: Y.font; font.pixelSize: 36 * Y.u; font.weight: Font.Bold
                height: 44 * Y.u; verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }
            Text {
                visible: !!panel.subtitle
                width: parent.width
                text: panel.subtitle
                color: Y.dim; font.family: Y.font; font.pixelSize: 28 * Y.u
                wrapMode: Text.WordWrap
                lineHeightMode: Text.FixedHeight; lineHeight: 40 * Y.u
            }
            Item { width: 1; height: (panel.name ? 14 : panel.levels ? 6 : 20) * Y.u }
        }

        Flickable {
            id: scroller
            y: header.y + header.height
            width: parent.width
            height: Math.max(0, parent.height - y - 28 * Y.u)
            clip: true
            interactive: false
            contentWidth: width
            contentHeight: menuCol.height + 24 * Y.u
            property bool followAnim: false
            function syncScroll(animate) {
                if (!panel.options.length || contentHeight <= height) {
                    followAnim = false;
                    contentY = 0;
                    return;
                }
                const idx = Math.max(0, Math.min(panel.index, panel.options.length - 1));
                const rTop = menuRows.rowY(idx) - (panel.options[idx].section ? menuRows.sectionH : 0);
                const rBot = menuRows.rowY(idx) + menuRows.rowHeight(idx);
                const pad = 24 * Y.u;
                let want = contentY;
                if (rTop - pad < want) want = rTop - pad;
                else if (rBot + pad > want + height) want = rBot + pad - height;
                want = Math.max(0, Math.min(contentHeight - height, want));
                followAnim = animate && !Y.shot;
                contentY = want;
            }
            Behavior on contentY {
                enabled: scroller.followAnim
                NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve }
            }
            Connections {
                target: panel
                function onIndexChanged() { scroller.syncScroll(true); }
                function onOptionsChanged() { Qt.callLater(() => scroller.syncScroll(false)); }
                function onOpenChanged() { if (panel.open) Qt.callLater(() => scroller.syncScroll(false)); }
            }
            Column {
                id: menuCol
                width: scroller.width
                spacing: 12 * Y.u
                MenuRows {
                    id: menuRows
                    width: panel.width
                    options: panel.options
                    index: panel.index
                    focused: panel.activeFocus || !panel.open   // (kept while it slides out)
                    gap: 12 * Y.u
                    rowH: (panel.channel ? 95 : 86) * Y.u
                    subRowH: 102 * Y.u
                    iconX: 30 * Y.u; iconSize: 38 * Y.u
                    textX: 96 * Y.u; plainX: 24 * Y.u
                    textSize: 30 * Y.u
                    weight: panel.channel || panel.levels ? Font.Medium : Font.DemiBold
                    trailSize: (panel.channel ? 42 : 38) * Y.u
                }
                Text {
                    visible: !!panel.note
                    width: parent.width
                    topPadding: 10 * Y.u
                    text: panel.note
                    color: Y.dim; font.family: Y.font; font.pixelSize: 26 * Y.u
                    wrapMode: Text.WordWrap
                }
            }
        }
        Rectangle {                            // subtle fade when more rows lie below the fold
            anchors { left: scroller.left; right: scroller.right; bottom: scroller.bottom }
            height: 48 * Y.u
            visible: scroller.contentHeight > scroller.height && scroller.contentY + scroller.height < scroller.contentHeight - 4
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 1; color: Y.bg }
            }
        }
    }
}
