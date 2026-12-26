// A page of the Description panel (YouTube's TV app's): the whole description, or YouTube's summary,
// with a scroll bar. Down and Up go from one thing to press to the next while it's near, and scroll
// the text between them. Ours: the times and web addresses in the text can be pressed too (in YouTube's
// TV app they're plain text); Left and Right choose between several on one line.
import QtQuick
import CouchKit

Item {
    id: page
    property string title: ""
    property var rows: []                      // youtube.text_rows() / description_page(), as show() keeps them
    property int at: -1                        // the row lit (one with something to press), -1: none
    property int pick: 0                       // which of its links
    property bool focused: false
    property int waiting: -1                   // the row whose address is being looked up
    property real to: 0                        // where the text is scrolled to
    readonly property real end: Math.max(0, flick.contentHeight - flick.height)
    signal seekTo(real seconds)
    signal openItem(var item)
    signal openUrl(string url)
    readonly property color linkBlue: "#3ea6ff"        // YouTube's links on dark ...
    readonly property color linkInk: "#065fd4"         // ... and on white
    function focusDetail() {
        const r = rows[at], l = r && r.links ? r.links[pick] : null;
        return {rows: rows.length, at: at, pick: pick, y: Math.round(to), end: Math.round(end),
                on: l ? l.text : r ? r.button || (r.card || {}).title || "" : ""};
    }

    // times: the video can be played from a time (not live, and only up to its end)
    function show(name, list, times, duration) {
        at = -1; pick = 0; waiting = -1; to = 0;
        title = name;
        rows = (list || []).map(r => {
            if (!r.parts) return r;
            const links = [];                  // (a part's n: which of the line's links it is)
            const parts = r.parts.map(p => {
                const link = p.url || (p.start !== undefined && times && !(duration > 0 && p.start >= duration));
                return link ? Object.assign({n: links.push(p) - 1}, p) : {text: p.text};
            });
            return links.length ? {parts: parts, links: links} : {text: parts.map(p => p.text).join("")};
        });
    }
    function pressable(r) { return !!(r.links || r.button || r.card); }
    function topOf(i) { const it = list.itemAt(i); return it ? it.y : 0; }
    function bottomOf(i) { const it = list.itemAt(i); return it ? it.y + it.height : 0; }
    function scrollTo(v) { to = Math.max(0, Math.min(end, v)); }
    function move(dir) {
        if (dir < 0 && at < 0 && to <= 0) return;      // (just opened: nothing above)
        const view = flick.height, stride = view * 0.45, room = 66 * Y.u;
        // the next one from the lit row; none lit: from what's on screen
        let i = at >= 0 ? at + dir : dir > 0 ? 0 : rows.length - 1;
        while (i >= 0 && i < rows.length && !(pressable(rows[i]) && (at >= 0 || (dir > 0 ? topOf(i) >= to - 1 : bottomOf(i) <= to + view + 1)))) i += dir;
        if (i >= 0 && i < rows.length) {
            const need = dir > 0 ? Math.max(to, Math.min(bottomOf(i) + room - view, topOf(i) - room)) : Math.min(to, Math.max(topOf(i) - room, bottomOf(i) + room - view));
            if (Math.abs(need - to) <= stride) {
                at = i; pick = 0;
                scrollTo(need);
                return;
            }
        }
        scrollTo(to + dir * stride);
        if (at >= 0 && (bottomOf(at) <= to || topOf(at) >= to + view)) at = -1;   // (scrolled away)
    }
    function side(dir) {
        const r = rows[at];
        if (r && r.links) pick = Math.max(0, Math.min(r.links.length - 1, pick + dir));
    }
    function press() {
        const r = rows[at];
        if (!r) return;
        const l = r.links ? r.links[pick] : null;
        if (l && l.start !== undefined) seekTo(l.start);
        else if (r.card || r.item) openItem(r.card || r.item);
        else openUrl(l ? l.url : r.url);
    }
    function styled(r, lit, pick) {            // the line with its links in blue, the chosen one underlined
        return r.parts.map(p => {
            const t = Y.html(p.text);
            if (p.n === undefined || (lit && p.n !== pick)) return t;
            return "<font color=\"" + (lit ? linkInk : linkBlue) + "\">" + (lit ? "<u>" + t + "</u>" : t) + "</font>";
        }).join("");
    }

    Text {
        y: 40 * Y.u
        text: page.title
        color: Y.text; font.family: Y.font; font.pixelSize: 36 * Y.u; font.weight: Font.Bold
    }
    Flickable {
        id: flick
        objectName: "descriptionText"
        x: -20 * Y.u; y: 112 * Y.u             // (wider than the text: the lit line's box stands out from it)
        width: page.width
        height: page.height - y
        contentHeight: col.height + 70 * Y.u
        contentY: page.to
        interactive: false
        clip: true
        Behavior on contentY { enabled: !Y.shot; NumberAnimation { duration: Y.tFocus; easing.type: Easing.OutCubic } }
        Column {
            id: col
            width: flick.width
            topPadding: 8 * Y.u
            Repeater {
                id: list
                model: page.rows
                Item {
                    id: row
                    required property var modelData
                    required property int index
                    readonly property bool lit: page.at === index && page.focused
                    readonly property bool boxed: !!(modelData.button || modelData.card)
                    readonly property color ink: lit ? Y.ink : Y.text
                    width: col.width
                    height: boxed ? box.height + 36 * Y.u : words.height
                    Rectangle {                // a lit line
                        visible: row.lit && !row.boxed
                        x: 4 * Y.u; y: -2 * Y.u
                        width: words.width + 32 * Y.u; height: words.height + 4 * Y.u
                        radius: 10 * Y.u
                        color: Y.text
                    }
                    Text {
                        id: words
                        objectName: "words"
                        visible: !row.boxed
                        x: 20 * Y.u
                        width: page.width - 44 * Y.u
                        height: Math.max(1, lineCount) * 33 * Y.u
                        textFormat: row.modelData.parts ? Text.StyledText : Text.PlainText
                        text: row.modelData.parts ? page.styled(row.modelData, row.lit, page.pick) : (row.modelData.text || "").replace(/\n$/, "\n ")   // (a blank last line counts too)
                        color: row.ink; font.family: Y.font; font.pixelSize: 24 * Y.u
                        wrapMode: Text.Wrap
                        lineHeightMode: Text.FixedHeight; lineHeight: 33 * Y.u
                    }
                    Rectangle {                // a link into YouTube, or a video
                        id: box
                        visible: row.boxed
                        x: 20 * Y.u; y: 18 * Y.u
                        width: page.width - 44 * Y.u
                        height: row.modelData.card ? 132 * Y.u : 90 * Y.u
                        radius: Y.radius
                        color: row.lit ? Y.text : Y.raised
                        Loader {
                            anchors.fill: parent
                            active: row.boxed
                            sourceComponent: row.modelData.card ? video : button
                        }
                        Component {
                            id: button
                            Item {
                                RoundImage {
                                    id: mark
                                    visible: !!row.modelData.icon
                                    x: 27 * Y.u; width: 48 * Y.u; height: width
                                    anchors.verticalCenter: parent.verticalCenter
                                    source: row.modelData.icon || ""
                                }
                                Text {
                                    x: mark.visible ? 96 * Y.u : 27 * Y.u
                                    width: parent.width - x - 70 * Y.u
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: row.modelData.button.replace(/^https?:\/\/(www\.)?/, "")
                                    textFormat: Text.PlainText
                                    color: row.ink; font.family: Y.font; font.pixelSize: 29 * Y.u; font.weight: Font.Medium
                                    elide: Text.ElideRight
                                }
                                Icon {
                                    visible: page.waiting !== row.index
                                    anchors { right: parent.right; rightMargin: 24 * Y.u; verticalCenter: parent.verticalCenter }
                                    name: "chevron"; size: 32 * Y.u; color: row.ink
                                }
                                Spinner {
                                    visible: page.waiting === row.index
                                    anchors { right: parent.right; rightMargin: 24 * Y.u; verticalCenter: parent.verticalCenter }
                                    width: 32 * Y.u; height: width; color: row.ink
                                }
                            }
                        }
                        Component {
                            id: video
                            Item {
                                Rectangle {
                                    id: shot
                                    x: 12 * Y.u; y: 12 * Y.u
                                    width: 192 * Y.u; height: 108 * Y.u; radius: 10 * Y.u
                                    color: Qt.hsla(Y.hue(row.modelData.card.title), 0.45, 0.3, 1)
                                    RoundImage { anchors.fill: parent; radius: 10 * Y.u; cover: true; source: row.modelData.card.thumb || "" }
                                    Rectangle {
                                        visible: !!lengthT.text
                                        anchors { right: parent.right; bottom: parent.bottom; margins: 6 * Y.u }
                                        width: lengthT.implicitWidth + 12 * Y.u; height: 26 * Y.u; radius: 5 * Y.u
                                        color: row.modelData.card.live ? "#cc0000" : "#cc000000"
                                        Text { id: lengthT; anchors.centerIn: parent; text: row.modelData.card.live ? "LIVE" : row.modelData.card.duration || ""; color: "white"; font.family: Y.font; font.pixelSize: 19 * Y.u; font.weight: Font.Medium }
                                    }
                                }
                                Column {
                                    x: 224 * Y.u
                                    width: parent.width - x - 18 * Y.u
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 4 * Y.u
                                    Text {
                                        width: parent.width
                                        text: row.modelData.card.title
                                        textFormat: Text.PlainText
                                        color: row.ink; font.family: Y.font; font.pixelSize: 25 * Y.u; font.weight: Font.DemiBold
                                        wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                                    }
                                    Text {
                                        width: parent.width
                                        text: (row.modelData.card.lines || []).join(" • ")
                                        textFormat: Text.PlainText
                                        color: row.lit ? "#606060" : Y.dim; font.family: Y.font; font.pixelSize: 21 * Y.u
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    Rectangle {                                // the scroll bar: how far, and how much there is
        id: track
        visible: page.end > 1
        x: page.width - width; y: 120 * Y.u
        width: 8 * Y.u; height: page.height - y - 48 * Y.u; radius: width / 2
        color: Y.raised
        Rectangle {
            readonly property real part: flick.contentHeight > 0 ? flick.height / flick.contentHeight : 1
            width: parent.width; radius: width / 2
            height: Math.max(60 * Y.u, part * parent.height)
            y: page.end > 0 ? flick.contentY / page.end * (parent.height - height) : 0
            color: Y.text
        }
    }
}
