// The Description panel beside the video (YouTube's TV app's): the title, likes / views / date,
// the channel, the description, YouTube's summary, the comments (the first one), and the
// chapters. Up and Down move between them; OK opens the channel, the comments, or plays from a
// chapter. OK on the description or the summary slides its own page in over them (DescriptionPage:
// the whole text, its times and links to press), and a web address there a page with its QR code for
// a phone. Back goes back a page, to the same place, or closes.
import QtQuick

FocusScope {
    id: panel
    property var v: ({})                       // the watch page's video
    property var d: ({})                       // its details (description())
    property var chapters: []                  // [{title, start, thumb}]
    property int index: 0                      // 0 channel, 1 description, 2 summary, 3 comments, 4 chapters
    property bool findAvailable: false
    readonly property int findIndex: 5
    onFindAvailableChanged: if (!findAvailable && index === findIndex) index = 0
    property int chapter: 0
    property string page: ""                   // over the cards: "" | text (the description, the summary) | link (an address's QR code)
    property var link: ({})                    // ... {url, qr}
    property int asked: 0                      // which address an answer is for
    property bool canSeek: false               // the video can be played from a time in the text
    property real duration: 0
    signal openChannel()
    signal openItem(var item)
    signal openComments()
    signal findMoment()
    signal seekTo(real seconds)
    signal closed()
    x: 1254 * Y.u
    width: 612 * Y.u
    height: parent ? parent.height : 0

    // opening: in from the right; closing: out, quicker
    property bool open: false
    visible: open || opacity > 0
    opacity: open ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: panel.open ? Y.tPanel : Y.tOut; easing.type: Easing.OutCubic } }
    transform: Translate {
        x: panel.open ? 0 : 56 * Y.u
        Behavior on x { NumberAnimation { duration: Y.tPanel; easing.type: Easing.OutCubic } }
    }
    readonly property var cards: [true, !!d.text, !!d.summary, !!(d.teaser || d.comments), chapters.length > 0]
    function step(dir) {
        const order = [0].concat(findAvailable ? [findIndex] : [], [1, 2, 3, 4].filter(i => cards[i]));
        index = order[Math.max(0, Math.min(order.length - 1, order.indexOf(index) + dir))];
    }
    function focusDetail() { return Object.assign({page: page, url: page === "link" ? link.url : "", qr: page === "link" && !!link.qr}, page ? reader.focusDetail() : {}); }
    function vertical(dir) { if (!page) step(dir); else if (page === "text") { forget(); reader.move(dir); } }
    function sideways(dir) {
        if (page === "text") { forget(); reader.side(dir); }
        else if (!page && index === 4) chapter = Math.max(0, Math.min(chapters.length - 1, chapter + dir));
    }
    Keys.onUpPressed: vertical(-1)
    Keys.onDownPressed: vertical(1)
    Keys.onLeftPressed: sideways(-1)
    Keys.onRightPressed: sideways(1)
    Keys.onReturnPressed: e => { if (!e.isAutoRepeat) activate(); }
    Keys.onEnterPressed: e => { if (!e.isAutoRepeat) activate(); }
    Keys.onEscapePressed: back()
    Keys.onBackPressed: back()
    function back() {
        forget();
        if (page === "link") page = "text";
        else if (page) page = "";
        else closed();
    }
    onOpenChanged: if (open) { flip.enabled = false; page = ""; flip.enabled = true; } else forget()   // (on the cards, at once)
    // an address in the text: what YouTube opens for it, or its QR code. The viewer went on meanwhile: neither
    function forget() { asked++; reader.waiting = -1; }
    function openUrl(url) {
        const n = ++asked;
        reader.waiting = reader.at;
        Y.call("link", {url: url}, r => {
            if (!panel || n !== panel.asked) return;
            forget();
            if (r.item) openItem(r.item);
            else { link = r; page = "link"; }
        }, e => { if (panel && n === panel.asked) { panel.forget(); Y.toast(e); } });
    }
    function activate() {
        if (page === "text") reader.press();
        else if (page) return;
        else if (index === findIndex && findAvailable) findMoment();
        else if (index === 0) openChannel();
        else if (index === 1 || index === 2) {
            if (index === 1) reader.show("Description", d.rows && d.rows.length ? d.rows : [{text: d.text}], canSeek, duration);
            else reader.show("Summary", [{text: d.summary}], false, 0);
            page = "text";
        }
        else if (index === 3) openComments();
        else if (index === 4 && chapters[chapter]) seekTo(chapters[chapter].start);
    }
    onIndexChanged: flick.follow()

    // the cards (0), the text (1), a link's page (2): one slides out to the left as the next comes in
    property real t: page === "link" ? 2 : page ? 1 : 0
    Behavior on t { id: flip; NumberAnimation { duration: Y.tPanel; easing.type: Easing.OutCubic } }
    function shownAt(n) { return Math.max(0, 1 - Math.abs(t - n) * 2); }      // (never two at once)

    DescriptionPage {
        id: reader
        objectName: "descriptionPage"
        x: 48 * Y.u * (1 - panel.t)
        width: parent.width; height: parent.height
        opacity: panel.shownAt(1)
        visible: opacity > 0
        focused: panel.activeFocus && panel.page === "text"
        onSeekTo: seconds => panel.seekTo(seconds)
        onOpenItem: item => panel.openItem(item)
        onOpenUrl: url => panel.openUrl(url)
    }
    Column {                                   // a link for a phone
        x: 48 * Y.u * (2 - panel.t); y: 40 * Y.u
        width: parent.width
        spacing: 30 * Y.u
        opacity: panel.shownAt(2)
        visible: opacity > 0
        Text { text: "Open on your phone"; color: Y.text; font.family: Y.font; font.pixelSize: 36 * Y.u; font.weight: Font.Bold; bottomPadding: 20 * Y.u }
        Rectangle {
            visible: !!panel.link.qr
            width: 400 * Y.u; height: width; radius: Y.radius
            color: "white"
            Image { objectName: "linkQr"; anchors { fill: parent; margins: 18 * Y.u } source: panel.link.qr || ""; fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true }
        }
        Text {
            visible: !panel.link.qr
            width: parent.width
            text: "Type the address on a phone or computer."
            color: Y.text; font.family: Y.font; font.pixelSize: 28 * Y.u; font.weight: Font.Medium
            wrapMode: Text.WordWrap
        }
        Text {
            width: parent.width
            text: (panel.link.url || "").replace(/^https?:\/\//, "").replace(/\/$/, "")
            textFormat: Text.PlainText
            color: Y.dim; font.family: Y.font; font.pixelSize: 26 * Y.u
            wrapMode: Text.WrapAnywhere; maximumLineCount: 5; elide: Text.ElideRight
        }
    }

    Flickable {
        id: flick
        x: -48 * Y.u * Math.min(1, panel.t)
        width: parent.width; height: parent.height
        opacity: panel.shownAt(0)
        visible: opacity > 0
        contentHeight: col.height + 80 * Y.u
        interactive: false
        clip: false
        // keep the focused card in view (both directions)
        function follow() {
            const c = [chanCard, descCard, sumCard, comCard, chapCard, findCard][panel.index];
            if (!c) return;
            const top = col.y + c.y - 24 * Y.u;
            const bottom = col.y + c.y + c.height + 40 * Y.u;
            const maxY = Math.max(0, contentHeight - height);
            let want = contentY;
            if (bottom > want + height) want = bottom - height;
            if (top < want) want = top;
            contentY = Math.max(0, Math.min(maxY, want));
        }
        onHeightChanged: follow()
        onContentHeightChanged: follow()
        Behavior on contentY { NumberAnimation { duration: Y.tFocus; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }
        Column {
            id: col
            y: 35 * Y.u
            width: panel.width
            spacing: 12 * Y.u
            Text {
                width: parent.width; leftPadding: 24 * Y.u
                text: panel.v.title || ""
                color: Y.text; font.family: Y.font; font.pixelSize: 36 * Y.u; font.weight: Font.Bold
                wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
                lineHeightMode: Text.FixedHeight; lineHeight: 48 * Y.u
            }
            Item { width: 1; height: 14 * Y.u }
            Row {                              // 46K Likes · 2,088,453 Views · Nov 4 2026 (188 apart)
                anchors.horizontalCenter: parent.horizontalCenter
                Repeater {
                    model: (panel.d.facts || []).slice(0, 4)
                    Column {
                        required property var modelData
                        width: Math.min(188 * Y.u, panel.width / Math.max(1, Math.min(4, (panel.d.facts || []).length)))
                        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: parent.modelData.value; color: Y.text; font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Bold; height: 36 * Y.u; verticalAlignment: Text.AlignVCenter }
                        Text { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: parent.modelData.label; color: Y.dim; font.family: Y.font; font.pixelSize: 22 * Y.u; height: 36 * Y.u; verticalAlignment: Text.AlignVCenter }
                    }
                }
            }
            Item { width: 1; height: 10 * Y.u }
            Card {
                id: chanCard
                on: panel.index === 0 && panel.activeFocus
                height: 102 * Y.u
                RoundImage { x: 24 * Y.u; width: 54 * Y.u; height: width; anchors.verticalCenter: parent.verticalCenter; source: panel.v.avatar || ""; fallback: panel.v.channel || "" }
                Text {
                    x: 96 * Y.u; width: parent.width - 170 * Y.u
                    anchors.verticalCenter: parent.verticalCenter
                    text: panel.v.channel || ""
                    color: chanCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Icon {
                    anchors { right: parent.right; rightMargin: 24 * Y.u; verticalCenter: parent.verticalCenter }
                    name: "chevron"; size: 36 * Y.u; color: chanCard.on ? Y.ink : Y.text
                }
            }
            Card {
                id: findCard
                visible: panel.findAvailable
                on: panel.index === panel.findIndex && panel.activeFocus
                height: 88 * Y.u
                Icon { x: 24 * Y.u; anchors.verticalCenter: parent.verticalCenter; name: "search"; size: 32 * Y.u; color: findCard.on ? Y.ink : Y.text }
                Text {
                    x: 76 * Y.u; anchors.verticalCenter: parent.verticalCenter
                    text: "Find a moment"; color: findCard.on ? Y.ink : Y.text
                    font.family: Y.font; font.pixelSize: 28 * Y.u; font.weight: Font.DemiBold
                }
                Icon { anchors { right: parent.right; rightMargin: 24 * Y.u; verticalCenter: parent.verticalCenter } name: "chevron"; size: 32 * Y.u; color: findCard.on ? Y.ink : Y.text }
            }
            Card {
                id: descCard
                visible: panel.cards[1]
                on: panel.index === 1 && panel.activeFocus
                height: descCol.height + 48 * Y.u
                Column {
                    id: descCol
                    x: 24 * Y.u; y: 24 * Y.u; width: parent.width - 48 * Y.u
                    spacing: 12 * Y.u
                    Text { text: "Description"; color: descCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 24.5 * Y.u; font.weight: Font.Bold }
                    Text {
                        width: parent.width
                        text: (panel.d.text || "").replace(/\s+/g, " ").trim()   // its first lines, as running text
                        color: descCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u
                        wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideNone   // cut off, no "…"
                        lineHeightMode: Text.FixedHeight; lineHeight: 33 * Y.u
                    }
                }
            }
            Card {
                id: sumCard
                visible: panel.cards[2]
                on: panel.index === 2 && panel.activeFocus
                height: sumCol.height + 48 * Y.u
                Column {
                    id: sumCol
                    x: 24 * Y.u; y: 24 * Y.u; width: parent.width - 48 * Y.u
                    spacing: 12 * Y.u
                    Text { text: "Summary"; color: sumCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Bold }
                    Text {
                        width: parent.width
                        text: panel.d.summary || ""
                        color: sumCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u
                        wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideNone   // cut off, no "…" (YouTube's)
                        lineHeightMode: Text.FixedHeight; lineHeight: 33 * Y.u
                    }
                }
                Icon {
                    anchors { right: parent.right; rightMargin: 24 * Y.u; top: parent.top; topMargin: 26 * Y.u }
                    name: "sparkle"; size: 30 * Y.u; color: sumCard.on ? Y.ink : Y.text
                }
            }
            Card {
                id: comCard
                visible: panel.cards[3]
                on: panel.index === 3 && panel.activeFocus
                height: comCol.height + 48 * Y.u
                Column {
                    id: comCol
                    x: 24 * Y.u; y: 24 * Y.u; width: parent.width - 48 * Y.u
                    spacing: 14 * Y.u
                    Row {
                        spacing: 12 * Y.u
                        Text { text: "Comments"; color: comCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Bold }
                        Text { text: panel.d.comments || ""; color: comCard.on ? "#606060" : Y.dim; font.family: Y.font; font.pixelSize: 26 * Y.u }
                    }
                    Row {
                        visible: !!panel.d.teaser
                        spacing: 18 * Y.u
                        RoundImage { width: 54 * Y.u; height: width; source: panel.d.teaser ? panel.d.teaser.photo : ""; fallback: panel.d.teaser ? panel.d.teaser.author.replace("@", "") : "" }
                        Text {
                            width: comCol.width - 72 * Y.u
                            textFormat: Text.StyledText
                            text: panel.d.teaser ? "<b>" + Y.html(panel.d.teaser.author) + "</b> • " + Y.html(panel.d.teaser.text) : ""
                            color: comCard.on ? Y.ink : Y.text; font.family: Y.font; font.pixelSize: 25 * Y.u
                            wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideNone
                        }
                    }
                }
            }
            Card {
                id: chapCard
                visible: panel.cards[4]
                on: false
                height: 360 * Y.u
                Text { x: 24 * Y.u; y: 24 * Y.u; text: "Chapters"; color: Y.text; font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Bold }
                ListView {
                    id: chapList
                    x: 24 * Y.u; y: 70 * Y.u
                    width: parent.width - 24 * Y.u; height: 270 * Y.u
                    orientation: ListView.Horizontal
                    spacing: 18 * Y.u
                    interactive: false
                    clip: true
                    model: panel.chapters
                    currentIndex: panel.chapter
                    highlightRangeMode: ListView.ApplyRange
                    preferredHighlightBegin: 0
                    preferredHighlightEnd: 360 * Y.u
                    delegate: Item {
                        required property var modelData
                        required property int index
                        readonly property bool on: panel.index === 4 && panel.chapter === index && panel.activeFocus
                        width: 354 * Y.u; height: 270 * Y.u
                        Rectangle {
                            width: parent.width; height: 199 * Y.u; radius: 14 * Y.u
                            color: Qt.hsla(Y.hue(parent.modelData.title), 0.45, 0.3, 1)
                            border.color: parent.on ? Y.text : "transparent"; border.width: 6 * Y.u
                            Image { anchors { fill: parent; margins: parent.parent.on ? 6 * Y.u : 0 } source: parent.parent.modelData.thumb || ""; fillMode: Image.PreserveAspectCrop; sourceSize: Y.sz(width, height); asynchronous: true }
                        }
                        Text { y: 212 * Y.u; width: parent.width; text: parent.modelData.title; color: parent.on ? Y.text : Y.dim; font.family: Y.font; font.pixelSize: 23 * Y.u; font.weight: Font.Medium; elide: Text.ElideRight }
                        Text { y: 242 * Y.u; text: Y.clock(parent.modelData.start); color: Y.dim; font.family: Y.font; font.pixelSize: 21 * Y.u }
                    }
                }
            }
        }
    }
    component Card: Rectangle {
        property bool on: false                // focused (while the panel has the focus): white
        width: panel.width
        radius: 16 * Y.u
        color: on ? Y.text : Y.raised
        Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
    }
}
