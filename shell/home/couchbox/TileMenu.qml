// Couchbox: options for a home tile (hold OK, or press Menu, on it): move it along the row
// (for hideable/movable tiles only), restart it (while it runs: closed, then started fresh),
// hide it, or open Settings. Also a Continue watching card's options (openCard()).
// Proportionally scaled across 100%-200% interface sizes so it stays compact and legible.
import QtQuick

import org.kde.plasma.plasma5support as P5Support

FocusScope {
    id: menu
    property var app: null
    property var card: null                 // a Continue watching card (then app is null)
    property bool running: false            // the app is open (Restart)
    property Item returnTo: null
    signal moveRequested()
    signal startRequested()
    signal restarting(var app)              // Restart picked: the launch screen goes up
    signal restarted(var app)               // ... the app is closed: start it again
    signal removed(var card)                // a card taken off Continue watching

    readonly property bool welcome: !!card && (card.key === "away" || card.key === "day")
    visible: false
    z: 50

    readonly property var options: card ? cardOptions : !app ? [] : app.moment ? [
        {label: "Start", act: () => { close(); menu.startRequested(); }},
        {label: "Change in Settings", act: () => { run("/usr/lib/couchbox/bin/couchbox-settings --page moments --in"); close(); }},
    ] : [
        ...(app.hideable === false ? [] : [{label: "Move", act: () => { close(); menu.moveRequested(); }}]),
        ...(running ? [{label: "Restart", act: () => restart(app)}] : []),
        ...(app.hideable === false ? [] : [{label: "Hide from the home screen", act: () => { run("couchbox home hide " + app.app); close(); }}]),
        {label: "More in Settings", act: () => { run("/usr/lib/couchbox/bin/couchbox-settings"); close(); }},
    ]

    readonly property var cardOptions: !card ? [] : [
        {label: "Remove from Continue watching", act: () => {
            menu.removed(card);
            run("/usr/lib/couchbox/bin/couchbox-ontv --remove " + quote(card.key));
            close();
        }},
        welcome ? {label: card.key === "away" ? "Turn off While you were out" : "Turn off Today at home", act: () => {
            menu.removed(card);
            run("couchbox config set " + (card.key === "away" ? "home.away" : "home.day") + " false");
            close();
        }} : {label: "Don't show " + (card.name || card.app) + " here", act: () => {
            run("couchbox home continue-off " + quote(card.app));
            close();
        }},
    ]
    function restart(a) {
        close();
        menu.restarting(a);
        runThen("couchbox home quit " + quote(a.app), () => menu.restarted(a));
    }
    function quote(s) { return "'" + String(s).replace(/'/g, "'\\''") + "'"; }

    // Opened by holding OK, the key is still down: its repeats (and its release) must not pick
    // the first option straight away. OK works once it has been let go.
    property bool armed: true
    function open(a, from, held, isRunning) { card = null; app = a; running = !!isRunning; show(from, held); }
    function openCard(c, from, held) { app = null; card = c; running = false; show(from, held); }
    function show(from, held) { returnTo = from; armed = !held; list.currentIndex = 0; visible = true; list.forceActiveFocus(); }
    function isOk(key) { return key === Qt.Key_Return || key === Qt.Key_Enter || key === Qt.Key_Select; }
    function close() {
        visible = false;
        if (!returnTo) return;
        // (a removed card may have been the last: the row is gone, the apps take the focus)
        if (!returnTo.visible && returnTo.navigationUp) returnTo.navigationUp.forceActiveFocus();
        else returnTo.forceActiveFocus();
    }
    function run(cmd) { exec.connectSource(cmd); }
    property var after: ({})                // command -> what to do once it has finished
    function runThen(cmd, done) { after[cmd] = done; exec.connectSource(cmd); }

    P5Support.DataSource {
        id: exec
        engine: "executable"
        onNewData: (source, data) => {
            disconnectSource(source);
            const done = menu.after[source];
            if (done) { delete menu.after[source]; done(); }
        }
    }

    Keys.onEscapePressed: (event) => { close(); event.accepted = true; }
    Keys.onBackPressed: (event) => { close(); event.accepted = true; }

    readonly property real pad: Math.round(28 * Style.u)
    readonly property real rowHeight: Math.max(38, Math.round(62 * Style.tu))

    Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.62) }
    Rectangle {
        id: panel
        objectName: "tileMenuPanel"
        anchors.centerIn: parent
        width: Math.min(Math.round(menu.width * 0.45), Math.round(580 * Style.tu))
        height: col.height + menu.pad * 2
        radius: Math.round(20 * Style.u)
        color: "#151922"
        border.color: Qt.rgba(1, 1, 1, 0.16)
        border.width: 1
        Column {
            id: col
            x: menu.pad
            y: menu.pad
            width: parent.width - menu.pad * 2
            spacing: Math.round(14 * Style.u)
            Text {
                width: parent.width
                text: menu.card ? menu.card.title || "" : menu.app ? menu.app.name : ""
                elide: Text.ElideRight
                color: Style.text
                font.family: Style.font
                font.pixelSize: Style.tMenuTitle
                font.weight: Font.Bold
            }
            ListView {
                id: list
                width: parent.width
                height: contentHeight
                interactive: false
                keyNavigationEnabled: true      // (it follows interactive otherwise: Up and Down did nothing)
                spacing: Math.max(4, Math.round(6 * Style.u))
                model: menu.options
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool cur: ListView.isCurrentItem
                    width: list.width
                    height: menu.rowHeight
                    radius: Math.round(12 * Style.u)
                    color: cur ? Style.moveAccent : "transparent"
                    Text {
                        anchors {
                            left: parent.left; leftMargin: Math.round(20 * Style.u)
                            right: parent.right; rightMargin: Math.round(20 * Style.u)
                            verticalCenter: parent.verticalCenter
                        }
                        elide: Text.ElideRight
                        text: modelData.label
                        color: parent.cur ? Style.moveInk : Style.text
                        font.family: Style.font
                        font.pixelSize: Style.tMenuItem
                        font.weight: parent.cur ? Font.Bold : Font.Normal
                    }
                }
                Keys.onPressed: (event) => {
                    if (!menu.isOk(event.key)) return;
                    event.accepted = true;
                    if (!event.isAutoRepeat && menu.armed) menu.options[currentIndex].act();
                }
                Keys.onReleased: (event) => {
                    if (menu.isOk(event.key) && !event.isAutoRepeat) { menu.armed = true; event.accepted = true; }
                }
            }
        }
    }
}
