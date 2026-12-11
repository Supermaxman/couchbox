// Find a moment in this video's captions. Loading and replies never change the focused row.
import QtQuick
import QtQuick.Controls
import CouchKit

FocusScope {
    id: pane
    objectName: "moments"
    x: 1254 * Y.u; width: 612 * Y.u; height: parent.height
    property bool open: false
    property bool currentScope: false
    visible: open
    property var track: ({})
    property string cachedSource: ""
    property string trackName: ""
    property bool hasChapters: false
    property var lookup: null
    readonly property var dictation: backend.momentDictation()
    property string query: ""
    property string host: ""
    property var rows: []
    property int zone: 0 // query, exact words, home model, result
    property int selected: 0
    property bool ready: false
    property bool loading: false
    property bool running: false
    property string notice: ""
    signal closed()
    signal picked(real seconds)
    signal sourceRead(string source)

    function begin() {
        clear();
        if (!lookup) lookup = backend.newMomentLookup();
        loading = true;
        Qt.callLater(() => { if (pane.open) lookup.openTrack(pane.track.url || "", !!pane.track.auto, pane.cachedSource); });
    }
    function clear() {
        if (lookup) lookup.clear();
        if (entry.visible) entry.visible = false;
        entry.text = ""; entry.returnFocus = null;
        query = ""; host = ""; rows = []; zone = 0; selected = 0; actions.last = 1;
        loading = false; running = false; ready = false; notice = "";
    }
    Component.onDestruction: if (lookup) lookup.dispose()
    function search(home) {
        if (!ready || !query.trim() || (home && !host)) return;
        rows = []; selected = 0; running = true; notice = "";
        lookup.search(query, home);
    }
    function edit() {
        if (!open || !currentScope || !Window.active) return;
        lookup.cancelSearch(); running = false; rows = []; notice = ""; zone = 0;
        if (!dictation.begin(entry)) { notice = "Couldn't open the keyboard. Try again."; return; }
        entry.open(query, pane);
    }
    function activate() {
        if (zone === 0) edit();
        else if (zone === 1 || zone === 2) search(zone === 2);
        else if (zone === 3 && rows[selected]) picked(lookup.seconds(selected));
    }
    Connections {
        target: pane.lookup
        function onTrackReady(usable, destination) {
            if (!pane.open || !pane.currentScope) return;
            pane.loading = false; pane.ready = usable; pane.host = destination;
            if (usable && pane.query) { pane.zone = 1; pane.search(false); }
        }
        function onSourceRead(source) { if (pane.open && pane.currentScope) pane.sourceRead(source); }
        function onResult(matches, message) {
            if (!pane.open || !pane.currentScope) return;
            pane.running = false; pane.rows = matches; pane.selected = 0;
            pane.notice = matches.length ? "" : message;
        }
    }
    Keys.onPressed: e => {
        const k = e.key;
        e.accepted = true;
        if (k === Qt.Key_Back || k === Qt.Key_Escape) { if (!e.isAutoRepeat) closed(); }
        else if (k === Qt.Key_Return || k === Qt.Key_Enter) { if (!e.isAutoRepeat) activate(); }
        else if (k === Qt.Key_Up) {
            if (zone === 3 && selected > 0) selected--;
            else zone = zone === 3 ? actions.last : 0;
        } else if (k === Qt.Key_Down) {
            if (zone === 3) selected = Math.min(rows.length - 1, selected + 1);
            else if (zone === 0 && query && ready) zone = actions.last;
            else if ((zone === 1 || zone === 2) && rows.length) zone = 3;
        } else if (k === Qt.Key_Left && zone === 2) { actions.last = 1; zone = 1; }
        else if (k === Qt.Key_Right && zone === 1 && host) { actions.last = 2; zone = 2; }
        // Consume other keys here: player shortcuts (including letter keys) don't act through a panel.
    }
    onOpenChanged: { if (open) begin(); else clear(); }
    onSelectedChanged: if (rows.length) results.positionViewAtIndex(selected, ListView.Contain)

    component Label: Text {
        font.family: Y.font; color: Y.text; textFormat: Text.PlainText
    }
    component Action: Rectangle {
        property string label: ""
        property bool on: false
        property bool usable: true
        height: 64 * Y.u; radius: height / 2
        color: on ? Y.text : Y.raised
        Label { anchors.centerIn: parent; text: parent.label; color: parent.on ? Y.ink : parent.usable ? Y.text : Y.dim; font.pixelSize: 25 * Y.u; font.weight: Font.Medium }
    }
    Label { x: 0; y: 95 * Y.u; text: "Find a moment"; font.pixelSize: 46 * Y.u; font.weight: Font.Bold }
    Label { y: 163 * Y.u; width: pane.width; text: pane.trackName; color: Y.dim; font.pixelSize: 27 * Y.u; elide: Text.ElideRight }
    Rectangle {
        y: 235 * Y.u; width: parent.width; height: 78 * Y.u; radius: height / 2
        color: pane.zone === 0 ? Y.text : Y.raised
        Icon { x: 25 * Y.u; anchors.verticalCenter: parent.verticalCenter; name: "search"; size: 33 * Y.u; color: pane.zone === 0 ? Y.ink : Y.text }
        Label {
            x: 75 * Y.u; anchors.verticalCenter: parent.verticalCenter; width: parent.width - x - 20 * Y.u
            text: pane.query || "Search captions"; color: pane.zone === 0 ? Y.ink : Y.text; font.pixelSize: 32 * Y.u; elide: Text.ElideRight
        }
    }
    Row {
        id: actions
        property int last: 1
        y: 338 * Y.u; spacing: 12 * Y.u
        Action { width: 188 * Y.u; label: "Exact words"; on: pane.zone === 1; usable: pane.ready && !!pane.query }
        Action { width: 360 * Y.u; label: "Search with home model"; on: pane.zone === 2; usable: pane.ready && !!pane.host && !!pane.query }
    }
    Label {
        y: 423 * Y.u; width: parent.width; height: 74 * Y.u
        text: pane.host ? "Your question and caption excerpts go to " + pane.host + " when you choose the home model." : pane.ready ? "Home model unavailable. Exact words works on this TV." : ""
        color: Y.dim; font.pixelSize: 23 * Y.u; wrapMode: Text.Wrap
    }
    Spinner {
        x: 0; y: 507 * Y.u; implicitWidth: 43 * Y.u; color: Y.text
        visible: pane.open && (pane.loading || pane.running)
    }
    Label {
        x: pane.loading || pane.running ? 58 * Y.u : 0; y: 512 * Y.u; width: parent.width - x
        text: pane.loading ? "Reading captions…" : pane.running ? "Searching…" : !pane.ready ? (pane.hasChapters ? "No searchable captions. Back for chapters." : "No searchable captions for this video.")
              : pane.notice || (pane.rows.length ? pane.rows.length + (pane.rows.length === 1 ? " match" : " matches") : "")
        color: Y.soft; font.pixelSize: 27 * Y.u; wrapMode: Text.Wrap
    }
    ListView {
        id: results
        y: 575 * Y.u; width: parent.width; height: Math.max(0, parent.height - y - 42 * Y.u)
        clip: true; interactive: false; spacing: 12 * Y.u; model: pane.rows
        delegate: Rectangle {
            id: matchRow
            required property int index
            required property var modelData
            readonly property bool on: pane.zone === 3 && index === pane.selected
            width: results.width; height: Math.max(152 * Y.u, quote.implicitHeight + 97 * Y.u); radius: 16 * Y.u
            color: on ? Y.text : Y.raised
            Icon { x: 24 * Y.u; y: 24 * Y.u; name: "play"; size: 33 * Y.u; color: matchRow.on ? Y.ink : Y.text }
            Label { x: 72 * Y.u; y: 21 * Y.u; text: "Jump to " + matchRow.modelData.time; font.pixelSize: 33 * Y.u; font.weight: Font.Bold; color: matchRow.on ? Y.ink : Y.text }
            Label {
                id: quote
                x: 24 * Y.u; y: 74 * Y.u; width: parent.width - 2 * x
                text: "“" + matchRow.modelData.quote + "”"; font.pixelSize: 30 * Y.u; wrapMode: Text.Wrap; color: matchRow.on ? Y.ink : Y.text
            }
        }
    }
    TextEntry {
        id: entry
        objectName: "momentEditor"
        parent: pane.parent
        anchors.fill: parent; z: 20; focusedKeyScale: 1; maxLength: 160; sharedVoiceTyping: false
        title: "Find a moment"; doneLabel: "Search"; placeholder: "Type a word or phrase, or hold the mic and speak"
        accent: Y.text; bg: Y.bg; panel: Y.bg; keyColor: Y.raised; line: Y.raised2; ink: Y.text; dim: Y.dim
        function acceptDictation(words: string): bool {
            if (!visible || !activeFocus || !Window.active || !pane.open || !pane.currentScope) return false;
            text = words; done(); return true;
        }
        function lostFocus() {
            if (visible && (!activeFocus || !Window.active)) {
                visible = false;
                if (pane.open) pane.closed();
            }
        }
        onActiveFocusChanged: lostFocus()
        Window.onActiveChanged: lostFocus()
        onVisibleChanged: if (!visible && pane.dictation) pane.dictation.end(entry)
        Component.onDestruction: if (pane.dictation) pane.dictation.end(entry)
        onAccepted: t => {
            if (!pane.open || !pane.currentScope) return;
            pane.query = t.trim(); pane.zone = pane.query && pane.ready ? 1 : 0; actions.last = 1; pane.search(false);
        }
        onCanceled: if (pane.open) pane.closed()
    }
}
