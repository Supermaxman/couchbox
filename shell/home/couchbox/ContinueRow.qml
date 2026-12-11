// couchbox: the Continue watching row under the apps: what's part-watched in Jellyfin, Dropout,
// 2nd Try and Nebula, and followed Twitch channels that are live, newest first (couchbox-ontv
// keeps the list; HomeData reads it). Left and Right move, OK plays it in its app (opened()),
// held for half a second (or Menu) it opens the card's options (options(): Remove, Don't show
// the app here), Up or Back return to the apps. Plain Qt Quick (no Plasma), so couchbox-ontv can draw it off
// screen; Home.qml does the launching and the sounds.
import QtQuick

FocusScope {
    id: root

    property var items: []              // couchbox.ontv items
    property var apps: []               // the home row's apps (HomeData.apps): badges and colours
    property Item navigationUp
    property real cardWidth: 268
    property real cardHeight: 151
    property real gap: Math.max(10, Math.round(24 * Style.u))
    property real trackX: 0
    property real trackWidth: width
    property real gutterWidth: Math.round(width * 0.05)
    signal opened(var item)
    signal options(var item, bool held)   // held: OK is still down (it opened them)
    signal moved()

    readonly property bool shown: items.length > 0
    readonly property var currentItem: list.currentIndex >= 0 && list.currentIndex < items.length ? items[list.currentIndex] : null
    readonly property int ringPad: Style.ringPad
    readonly property int headingGap: Math.round(16 * Style.u)
    readonly property int bottomPad: ringPad + Math.round(14 * Style.u) + Math.round(62 * Style.tu)
    height: label.height + headingGap + listClip.height

    function appOf(id) {
        for (const a of apps) if (a.app === id) return a;
        return null;
    }

    // A fresh list keeps the same card in focus (it may have moved), else the same place;
    // While you were out's or Today at home's card, when it arrives, has the focus (they come first)
    property string focusedKey: ""
    property string hadFirst: ""
    function welcome(x) { return x.key === "away" || x.key === "day"; }
    // (the list's model is set here, after the place is worked out: a new model puts the list
    // back at its first card, which would count as the card in focus; a removed card's place goes
    // to the one after it)
    onItemsChanged: {
        const first = items.length > 0 && welcome(items[0]) ? items[0].key : "";
        if (first && first !== hadFirst) focusedKey = first;
        hadFirst = first;
        let i = items.findIndex(x => x.key === focusedKey);
        if (i < 0) i = Math.min(Math.max(0, list.currentIndex), items.length - 1);
        list.model = items;
        list.currentIndex = i;
        if (!shown && activeFocus && navigationUp) navigationUp.forceActiveFocus();
    }

    Component.onCompleted: if (list.count === 0 && items.length > 0) list.model = items

    Text {
        id: label
        x: root.trackX
        // only While you were out's or Today at home's cards: the household just came home
        text: root.items.length > 0 && root.items.every(root.welcome) ? "Welcome back" : "Continue watching"
        color: list.activeFocus ? Style.text : Style.textSoft
        font.family: Style.font
        font.pixelSize: Style.tHead
        font.weight: Font.DemiBold
        Behavior on color { ColorAnimation { duration: Style.duration } }
    }

    // Clipped track matching the app row: keeps dual focus ring & labels unclipped while
    // preventing off-screen cards from bleeding into the 5% margin or under gutter chevrons.
    Item {
        id: listClip
        x: root.trackX - root.ringPad
        y: label.height + root.headingGap
        width: root.trackWidth + root.ringPad * 2
        height: root.ringPad + root.cardHeight + root.bottomPad
        clip: true

        ListView {
            id: list
            x: root.ringPad
            y: root.ringPad
            width: root.trackWidth
            height: root.cardHeight
            orientation: ListView.Horizontal
            spacing: root.gap
            clip: false
            focus: true
            keyNavigationEnabled: false
            highlightMoveDuration: Style.duration
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 0
            preferredHighlightEnd: width
            boundsBehavior: Flickable.StopAtBounds
            onCurrentIndexChanged: if (currentIndex >= 0 && currentIndex < root.items.length) root.focusedKey = root.items[currentIndex].key || ""

            delegate: ContinueCard {
                required property var modelData
                required property int index
                width: root.cardWidth
                height: root.cardHeight
                item: modelData
                app: root.appOf(modelData.app)
                current: ListView.isCurrentItem && list.activeFocus
                pressed: current && list.okDown
                dimmed: list.activeFocus && !ListView.isCurrentItem
                MouseArea {
                    anchors.fill: parent
                    onClicked: { list.currentIndex = index; list.forceActiveFocus(); root.opened(modelData); }
                }
            }

            Keys.onLeftPressed: (event) => { if (currentIndex > 0) { root.moved(); decrementCurrentIndex(); } event.accepted = true; }
            Keys.onRightPressed: (event) => { if (currentIndex < count - 1) { root.moved(); incrementCurrentIndex(); } event.accepted = true; }
            Keys.onUpPressed: (event) => { root.leave(); event.accepted = true; }
            Keys.onDownPressed: (event) => { event.accepted = true; }
            Keys.onEscapePressed: (event) => { root.leave(); event.accepted = true; }
            Keys.onBackPressed: (event) => { root.leave(); event.accepted = true; }
            // OK plays the card when it's let go; held for half a second it opens the options instead
            property bool okDown: false          // OK is down on the current card
            onActiveFocusChanged: if (!activeFocus) okDown = false
            Timer { id: hold; interval: 550; onTriggered: { list.okDown = false; if (root.currentItem) root.options(root.currentItem, true); } }
            function isOk(key) { return key === Qt.Key_Return || key === Qt.Key_Enter || key === Qt.Key_Select; }
            Keys.onPressed: (event) => {
                if (isOk(event.key)) {
                    event.accepted = true;
                    if (!event.isAutoRepeat) { list.okDown = true; hold.restart(); }
                } else if (event.key === Qt.Key_Menu) {
                    event.accepted = true;
                    if (root.currentItem) root.options(root.currentItem, false);
                }
            }
            Keys.onReleased: (event) => {
                if (!isOk(event.key) || event.isAutoRepeat) return;
                event.accepted = true;
                list.okDown = false;
                if (hold.running) { hold.stop(); if (root.currentItem) root.opened(root.currentItem); }
            }
        }
    }
    function leave() {
        if (!navigationUp) return;
        root.moved();
        navigationUp.forceActiveFocus();
    }

    // Overflow cues strictly inside the outer 5% margin gutter (zero card overlap)
    Repeater {
        model: [true, false]
        Rectangle {
            required property bool modelData       // true = left edge
            objectName: modelData ? "continueMoreLeft" : "continueMoreRight"
            readonly property bool more: modelData ? list.visibleArea.xPosition > 0.005
                                                   : list.visibleArea.xPosition + list.visibleArea.widthRatio < 0.995
            readonly property real availableGutter: Math.max(16, root.gutterWidth - root.ringPad)
            width: Math.min(Math.max(16, Math.round(36 * Style.u)), Math.max(14, availableGutter - 6))
            height: Math.max(34, Math.round(70 * Style.u))
            radius: width / 2
            x: modelData
                ? -root.gutterWidth + Math.max(2, (root.gutterWidth + root.trackX - root.ringPad - width) / 2)
                : root.trackX + root.trackWidth + root.ringPad + Math.max(2, (root.gutterWidth - root.ringPad - width) / 2)
            y: listClip.y + root.ringPad + (root.cardHeight - height) / 2
            color: Style.gutterBg
            border.color: Style.gutterBorder
            border.width: 1
            opacity: more && root.shown ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 180 } }
            Text {
                anchors.centerIn: parent
                anchors.horizontalCenterOffset: parent.modelData ? -1 : 1
                text: parent.modelData ? "‹" : "›"
                color: Style.text
                font.family: Style.font
                font.pixelSize: Math.max(18, Math.round(34 * Style.u))
                font.weight: Font.Light
            }
        }
    }
}
