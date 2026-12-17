// The guide, left of every page: icons only, and with the focus the full guide with names
// (who's watching at the top; Search, Home, Shorts | Music, Subscriptions, Library | Gaming, News,
// Podcasts, Movies & TV, Live, Sports; Settings at the bottom, and at the end of the list when it's
// open). Moving through it shows each page behind it, as YouTube's TV app does; OK or Right goes
// into the page. OK on the picture at the top: who's watching.
import QtQuick

FocusScope {
    id: guide
    objectName: "guide"
    property var entries: []                  // [{key, label, browse}] (Settings is the last)
    property string section: "home"
    property bool newSubscriptions: false
    readonly property string who: Y.profile ? Y.profile.name : "Guest"
    property bool pinned: false               // Settings: open beside the page, Settings marked
    readonly property color idleIcon: guide.open ? Y.text : "#b8b8b8"   // the rail's icons but the current page's: grey (open: white, with their names)
    readonly property bool open: activeFocus || pinned
    // the tabs Settings → Guide tabs leaves in (VacuumTube's "Guide tabs")
    readonly property var list: entries.filter(e => e.key !== "settings" && (Y.settings.guide_tabs || {})[e.key] !== false)
    readonly property int groupEnd1: list.findIndex(e => e.key === "shorts")      // dividers after Shorts and after Library
    readonly property int groupEnd2: list.findIndex(e => e.key === "library")
    signal chosen(string key)                 // moved onto an entry (the page behind follows)
    signal enter()                            // OK / Right: into the page
    width: open ? Y.guideOpen : Y.left
    clip: true
    Behavior on width { NumberAnimation { duration: Y.tMenu; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }

    property int cur: 0                       // -1 who's watching, 0.. the entries, list.length Settings
    function sync() {
        const i = list.findIndex(e => e.key === section);
        cur = section === "settings" ? list.length : Math.max(0, i);
    }
    onActiveFocusChanged: if (activeFocus) sync()
    function keyAt(i) { return i === list.length ? "settings" : i >= 0 && i < list.length ? list[i].key : ""; }
    function move(d) {
        const n = Math.max(-1, Math.min(list.length, cur + d));
        if (n === cur) return;
        cur = n;
        if (n >= 0) pick.restart();
    }
    Timer { id: pick; interval: 260; onTriggered: if (guide.keyAt(guide.cur)) guide.chosen(guide.keyAt(guide.cur)) }
    Keys.onUpPressed: move(-1)
    Keys.onDownPressed: move(1)
    Keys.onRightPressed: activate()
    Keys.onReturnPressed: activate()
    Keys.onEnterPressed: activate()
    function activate() {
        if (cur < 0) { Y.whoIsWatching(); return; }
        pick.stop();
        // Search always opens on its keys (not the last results), the rest as they are
        if (keyAt(cur) !== section || keyAt(cur) === "search") chosen(keyAt(cur));
        enter();
    }

    Rectangle {                               // over the page's left edge, under the icons: the page's
        width: 135 * Y.u                       // background fading out to the right (YouTube's TV app:
        height: parent.height                  // 90 px of 1280, linear-gradient(to left, transparent, #0f0f0f))
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Y.bg }
            GradientStop { position: 1; color: Qt.rgba(Y.bg.r, Y.bg.g, Y.bg.b, 0) }
        }
    }
    Rectangle {                               // the open guide's panel (pinned beside Settings: short of its list at 525)
        width: guide.pinned && !guide.activeFocus ? 500 * Y.u : parent.width
        height: parent.height
        color: Y.bg
        opacity: guide.open ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: guide.open ? Y.tMenu : Y.tOut; easing.type: Easing.OutCubic } }
    }

    // ------------------------------------------------------------------ who's watching
    Item {
        x: 33 * Y.u; y: 62 * Y.u
        width: (guide.open ? 444 * Y.u : 90 * Y.u); height: 78 * Y.u
        Rectangle {
            anchors.fill: parent
            radius: 16 * Y.u
            color: Y.text
            opacity: guide.activeFocus && guide.cur === -1 ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        }
        Rectangle {
            id: face
            x: 18 * Y.u
            width: 54 * Y.u; height: width; radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            color: "#3d5afe"
            Icon { anchors.centerIn: parent; visible: !Y.profile; name: "person"; size: 36 * Y.u; color: "white" }
            RoundImage { anchors.fill: parent; visible: !!Y.profile; source: Y.profile ? Y.profile.photo || "" : ""; fallback: Y.profile ? Y.profile.name : "" }
        }
        Text {
            opacity: guide.open ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: guide.open ? Y.tMenu : 90; easing.type: Easing.OutCubic } }
            x: 90 * Y.u
            anchors.verticalCenter: parent.verticalCenter
            text: guide.who
            color: guide.activeFocus && guide.cur === -1 ? Y.ink : Y.text
            Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
            font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Medium
        }
    }

    // ------------------------------------------------------------------ the entries
    // Open, the list runs to the bottom of the screen with Settings at its end (48 apart), and
    // scrolls so the focused entry stays about two thirds down (y 700) until the end is in view.
    // Closed, the icons stop above Settings, which sits at the bottom on its own.
    Item {
        id: viewport
        y: guide.open ? 154 * Y.u : 195 * Y.u
        Behavior on y { NumberAnimation { duration: Y.tMenu; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
        width: parent.width
        height: (guide.open ? 1080 : 900) * Y.u - y
        clip: true
        Item {
            id: scrollWrap
            width: parent.width
            height: column.full
            y: !guide.open ? -Math.max(0, column.topOf(Math.max(0, column.sel)) + 78 * Y.u - viewport.height)
               : column.at < 0 ? 0
               : -Math.max(0, Math.min(column.full - viewport.height, viewport.y + column.curY + 39 * Y.u - 700 * Y.u))
            Behavior on y { NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
            Rectangle {                        // shared gliding focus pill across all entries + Settings
                x: 33 * Y.u
                y: column.topOf(Math.max(0, Math.min(guide.cur, guide.list.length)))
                width: 444 * Y.u; height: 78 * Y.u
                radius: 16 * Y.u
                color: Y.text
                opacity: guide.activeFocus && guide.cur >= 0 ? 1 : 0
                visible: opacity > 0
                Behavior on y { NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
                Behavior on opacity { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
            }
            Column {
                id: column
                width: parent.width
                function topOf(i) {
                    let yy = 0;
                    for (let k = 0; k < i && k < guide.list.length; k++)
                        yy += 78 * Y.u + (guide.open && (k === guide.groupEnd1 || k === guide.groupEnd2) ? 39 * Y.u : 0);
                    return yy + (i >= guide.list.length ? 48 * Y.u : 0);      // Settings, after its gap
                }
                readonly property real full: topOf(guide.list.length) + 78 * Y.u + 58 * Y.u
                // pinned beside Settings: scrolled to its end, Settings in view
                readonly property int at: guide.pinned && !guide.activeFocus ? guide.list.length : guide.cur
                readonly property real curY: topOf(Math.min(at, guide.list.length))
                // folded: the current page's entry kept on the rail (Movies & TV, Live: below its end)
                readonly property int sel: guide.list.findIndex(e => e.key === guide.section)
                Repeater {
                    model: guide.list
                    Item {
                        id: entry
                        required property var modelData
                        required property int index
                        readonly property bool sel: guide.section === modelData.key
                        readonly property bool on: guide.activeFocus && guide.cur === index
                        width: column.width
                        height: 78 * Y.u + (guide.open && (index === guide.groupEnd1 || index === guide.groupEnd2) ? 39 * Y.u : 0)
                        Icon {
                            x: 58 * Y.u; y: 19 * Y.u
                            name: entry.modelData.key
                            filled: entry.sel || entry.on       // (the focused one filled too, as YouTube's)
                            size: 40 * Y.u
                            weight: 1.5
                            color: entry.on ? Y.ink : entry.sel ? Y.text : guide.idleIcon   // the others grey, as YouTube's
                        }
                        Text {
                            opacity: guide.open ? 1 : 0
                            visible: opacity > 0
                            Behavior on opacity { NumberAnimation { duration: guide.open ? Y.tMenu : 90; easing.type: Easing.OutCubic } }
                            x: 123 * Y.u
                            y: 39 * Y.u - height / 2
                            text: entry.modelData.label
                            color: entry.on ? Y.ink : Y.text
                            Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
                            font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Medium
                        }
                        Rectangle {
                            visible: guide.newSubscriptions && entry.modelData.key === "subscriptions"
                            x: (guide.open ? 375 : 94) * Y.u; y: (guide.open ? 23 : 15) * Y.u
                            width: (guide.open ? 68 : 16) * Y.u; height: (guide.open ? 32 : 16) * Y.u
                            radius: 8 * Y.u
                            color: guide.open ? (entry.on ? "#c4dfef" : "#203442") : "#81caff"
                            Text {
                                visible: guide.open; anchors.centerIn: parent; text: "New"
                                font.family: Y.font; font.pixelSize: 22 * Y.u; font.weight: Font.Medium
                                color: entry.on ? Y.ink : "#b5dfff"
                            }
                        }
                        Rectangle {            // a divider between the groups
                            opacity: guide.open && (entry.index === guide.groupEnd1 || entry.index === guide.groupEnd2) ? 1 : 0
                            visible: opacity > 0
                            Behavior on opacity { NumberAnimation { duration: guide.open ? Y.tMenu : 90; easing.type: Easing.OutCubic } }
                            x: 33 * Y.u; y: 78 * Y.u + 18 * Y.u
                            width: 444 * Y.u; height: 3 * Y.u
                            color: Y.raised2
                        }
                    }
                }
                Item {                         // Settings, the open list's last entry
                    visible: guide.open
                    width: column.width; height: 48 * Y.u + 78 * Y.u
                    SettingsEntry { y: 48 * Y.u; usesSharedPill: true }
                }
            }
        }
    }

    // ------------------------------------------------------------------ Settings, at the bottom (closed)
    SettingsEntry { visible: !guide.open; y: 944 * Y.u }

    component SettingsEntry: Item {
        property bool usesSharedPill: false
        readonly property bool on: guide.activeFocus && guide.cur === guide.list.length
        readonly property bool marked: guide.pinned && !guide.activeFocus
        width: guide.width; height: 78 * Y.u
        Rectangle { x: 33 * Y.u; width: 444 * Y.u; height: parent.height; radius: 16 * Y.u; color: parent.on ? Y.text : Y.raised2; visible: (!parent.usesSharedPill && parent.on) || parent.marked }
        Icon { x: 58 * Y.u; y: 19 * Y.u; name: "settings"; filled: guide.section === "settings"; size: 40 * Y.u; weight: 1.5
               color: parent.on ? Y.ink : guide.section === "settings" ? Y.text : guide.idleIcon }
        Text {
            opacity: guide.open ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: guide.open ? Y.tMenu : 90; easing.type: Easing.OutCubic } }
            x: 123 * Y.u; y: 39 * Y.u - height / 2
            text: "Settings"
            color: parent.on ? Y.ink : Y.text
            Behavior on color { ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
            font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Medium
        }
    }
}
