// A card, as YouTube's TV app draws it: the thumbnail (rounded, the length bottom right, a red
// bar for what's been watched), then the title and the grey lines under it (the channel; badges
// such as 4K and CC before the views and age). A channel is a round picture with its name
// centred; a game is a box-art poster. `on` draws the white focus ring and the white title.
// boxed: a channel page's card, the title and lines in a panel under the picture that turns white
// with focus. A topic (Home's "Explore more topics"): a small picture, darkened from the left and
// the bottom, a search glass top left and the topic's name in bold over its foot; nothing under it.
import QtQuick
import QtQuick.Shapes

Item {
    id: card
    property var item: ({})
    property bool on: false
    property real w: Y.cardW                  // the thumbnail's width (a 16:9 card)
    // the widest it gets (a growing shelf's cards: the current row's are larger). Its picture is
    // decoded once, for that width: decoded again at each size, a row's pictures went grey and
    // came back every time the focus moved to or from it, and the Pi decoded and uploaded a
    // dozen pictures in the middle of the scroll
    property real fullW: w
    property bool boxed: false
    readonly property bool box: boxed && !round   // (a channel stays a round picture with its name under it)
    property color behind: Y.bg               // the colour around the card (its rounded corners)
    property bool captioned: true             // the title and lines under it (a hero shelf shows them above)
    property real metaSize: Y.tMeta           // the grey lines (search results: a little smaller)
    readonly property bool overVideo: behind.a === 0 && !round   // nothing behind to paint corners with: a Canvas rounds it
    readonly property string kind: item.type || "video"
    // DeArrow (Settings): its viewers' title and picture in place of YouTube's, when it has them
    property var brand: ({})
    readonly property string title: brand.title || item.title || ""
    readonly property string thumb: brand.thumb || item.thumb || ""
    Component.onCompleted: {
        if (Y.settings.dearrow && (kind === "video" || kind === "live") && item.id)
            Y.call("branding", {id: item.id}, r => { if (card) card.brand = r || {}; }, () => {});
    }
    property bool wide: false                 // drawn 16:9 whatever its shape (a hero shelf's row)
    readonly property string shape: wide ? "wide" : item.shape || "wide"   // wide | poster | square | hero | topic | round
    readonly property bool topic: shape === "topic"
    // Home's preview: the app's video moves under the picture's place, and the picture fades out over it
    readonly property Item picture: art
    readonly property bool moving: Y.previewCard === card && Y.video.hasFrame && !Y.video.ended
    property real still: 1                    // the picture's share: 0 with only the video
    onMovingChanged: { reveal.stop(); if (moving) reveal.start(); else still = 1; }   // (back at once: the video is gone with the focus)
    NumberAnimation { id: reveal; target: card; property: "still"; to: 0; duration: 400; easing.type: Easing.InOutQuad }
    readonly property real corner: topic ? 18 * Y.u : Y.radius   // (a topic's: 12 px of 1280)
    readonly property bool round: kind === "channel" || shape === "round"
    readonly property bool pillar: kind === "short" && shape === "wide"   // its upright picture whole, not cut to 16:9
    readonly property real thumbH: Math.round(topic ? w * 8 / 15 : w * 9 / 16)   // (a topic: 405 x 216)
    readonly property real artW: round || shape === "square" ? thumbH : kind === "game" || shape === "poster" ? Math.round(thumbH * 0.69) : w
    readonly property real fullThumbH: Math.round(topic ? fullW * 8 / 15 : fullW * 9 / 16)
    readonly property real fullArtW: round || shape === "square" ? fullThumbH : kind === "game" || shape === "poster" ? Math.round(fullThumbH * 0.69) : fullW
    width: artW
    height: art.height + (box ? panelH : captioned && !topic ? caption.implicitHeight + 26 * Y.u : 0)

    Item {
        id: art
        width: card.artW
        height: card.thumbH
        Rectangle {                          // its picture on its way: a quiet grey
            anchors.fill: parent
            visible: card.still === 1
            radius: card.round ? width / 2 : card.corner
            // (one that didn't come, no internet: YouTube's TV app's grey, #212121, measured)
            color: card.topic || img.status === Image.Error ? "#212121" : Y.raised
        }
        Loader {                             // no picture at all (the demo): the title's colours
            anchors.fill: parent
            active: !card.thumb
            opacity: card.still
            sourceComponent: Rectangle {
                radius: card.round ? width / 2 : card.corner
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: Qt.hsla(Y.hue(card.item.title), 0.55, 0.32, 1) }
                    GradientStop { position: 1; color: Qt.hsla((Y.hue(card.item.title) + 0.15) % 1, 0.6, 0.14, 1) }
                }
                Text {
                    visible: !card.round && !card.topic
                    anchors { fill: parent; margins: 26 * Y.u }
                    text: card.title
                    color: "white"
                    font.family: Y.font; font.pixelSize: card.w * 0.075; font.weight: Font.Black
                    wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
                    verticalAlignment: Text.AlignTop
                    style: Text.Raised; styleColor: "#60000000"
                }
                Text {
                    visible: card.round
                    anchors.centerIn: parent
                    text: (card.item.title || "?").slice(0, 2)
                    color: "white"
                    font.family: Y.font; font.pixelSize: parent.height * 0.4; font.weight: Font.Medium
                }
            }
        }
        Rectangle {                          // a Short in a 16:9 card: pillarboxed on black, as YouTube's
            anchors.fill: parent
            radius: Y.radius
            color: "black"
            visible: card.pillar && img.visible
        }
        Item {
            anchors.fill: parent
            opacity: card.still
            Image {
                id: img
                anchors.fill: parent
                source: card.thumb
                fillMode: card.pillar ? Image.PreserveAspectFit : Image.PreserveAspectCrop
                asynchronous: true
                sourceSize: Y.sz(card.fullArtW, card.fullThumbH)
                // a picture that's been shown stays while another loads in its place (DeArrow's, a new size)
                retainWhileLoading: true
                property bool had: false
                onStatusChanged: { if (status === Image.Ready) had = true; else if (status !== Image.Loading) had = false; }
                visible: had && !card.overVideo
                opacity: had ? 1 : 0                      // (fading in as it comes, not popping)
                // online again: one that didn't come, asked for again
                property int retry: Y.retry
                onRetryChanged: if (status === Image.Error) { source = ""; source = Qt.binding(() => card.thumb); }
                Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            }
        }
        Loader {
            anchors.fill: parent
            active: card.overVideo && !!card.thumb
            sourceComponent: RoundImage { radius: Y.radius; cover: true; source: card.thumb }
        }
        Loader {                             // a topic: its picture darkened, the glass and its name on it
            anchors.fill: parent
            active: card.topic
            sourceComponent: Item {
                // YouTube's TV app's shade: radial-gradient(128.52% 100% at 108.53% 0%), clear at the
                // top right, dark toward the bottom left; drawn as a circle in a box stretched taller
                // by the ellipse's proportions, then squeezed back
                Shape {
                    id: shade
                    readonly property real k: 1.2852 * parent.width / Math.max(1, parent.height)
                    width: parent.width
                    height: parent.height * k
                    transform: Scale { yScale: 1 / shade.k }
                    preferredRendererType: Shape.CurveRenderer
                    ShapePath {
                        strokeColor: "transparent"; strokeWidth: 0
                        fillGradient: RadialGradient {
                            centerX: 1.0853 * card.artW; centerY: 0; centerRadius: 1.2852 * card.artW
                            focalX: centerX; focalY: 0; focalRadius: 0
                            GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0) }
                            GradientStop { position: 0.1179; color: Qt.rgba(0, 0, 0, 0.008) }
                            GradientStop { position: 0.2138; color: Qt.rgba(0, 0, 0, 0.027) }
                            GradientStop { position: 0.2912; color: Qt.rgba(0, 0, 0, 0.055) }
                            GradientStop { position: 0.3534; color: Qt.rgba(0, 0, 0, 0.098) }
                            GradientStop { position: 0.4037; color: Qt.rgba(0, 0, 0, 0.145) }
                            GradientStop { position: 0.4456; color: Qt.rgba(0, 0, 0, 0.2) }
                            GradientStop { position: 0.4824; color: Qt.rgba(0, 0, 0, 0.263) }
                            GradientStop { position: 0.5176; color: Qt.rgba(0, 0, 0, 0.33) }
                            GradientStop { position: 0.5544; color: Qt.rgba(0, 0, 0, 0.396) }
                            GradientStop { position: 0.5963; color: Qt.rgba(0, 0, 0, 0.48) }
                            GradientStop { position: 0.6466; color: Qt.rgba(0, 0, 0, 0.56) }
                            GradientStop { position: 0.7088; color: Qt.rgba(0, 0, 0, 0.64) }
                            GradientStop { position: 0.7862; color: Qt.rgba(0, 0, 0, 0.718) }
                            GradientStop { position: 0.8821; color: Qt.rgba(0, 0, 0, 0.84) }
                            GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.9) }
                        }
                        startX: 0; startY: 0
                        PathLine { x: shade.width; y: 0 }
                        PathLine { x: shade.width; y: shade.height }
                        PathLine { x: 0; y: shade.height }
                        PathLine { x: 0; y: 0 }
                    }
                }
                Icon {                       // the glass: its drawing 30 px across, 18 in and 24 down
                    x: 14 * Y.u; y: 20 * Y.u
                    name: "search"; size: 38 * Y.u; weight: 2.5
                    color: card.on ? Y.text : "white"; opacity: card.on ? 1 : 0.7   // (white at 70%)
                }
                Text {                       // the name: up to two lines, its foot 18 above the picture's
                    x: 18 * Y.u
                    anchors { bottom: parent.bottom; bottomMargin: 18 * Y.u }
                    width: parent.width - 36 * Y.u
                    text: card.title
                    color: card.on ? Y.text : Qt.rgba(1, 1, 1, 0.7)
                    font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.Bold
                    lineHeightMode: Text.FixedHeight; lineHeight: 42 * Y.u
                    wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                }
            }
        }
        Corners {                            // (over the red bar too: its ends follow the rounding)
            anchors.fill: parent
            z: 1
            r: card.round ? width / 2 : card.corner
            color: card.behind
            lower: !card.box
            visible: card.behind.a > 0
        }
        Loader {                             // a boxed card's picture: its lower corners rounded over the panel
            anchors.fill: parent
            z: 1
            active: card.box
            sourceComponent: Corners { r: Y.radius; color: card.panelColor; upper: false }
        }
        Rectangle {                          // the length, bottom right (LIVE in red)
            z: 2
            visible: !!card.item.duration || card.item.live || card.kind === "short"
            anchors { right: parent.right; bottom: parent.bottom; margins: 8 * Y.u; bottomMargin: ((progress.visible ? 10 : 8) + (card.overVideo ? 4 : 0)) * Y.u }
            width: badgeRow.implicitWidth + 16 * Y.u
            height: badge.implicitHeight + 4 * Y.u
            radius: 6 * Y.u
            color: card.item.live ? "#cc0000" : "#cc000000"
            Row {                            // a music video: a note before its length
                id: badgeRow
                anchors.centerIn: parent
                spacing: 4 * Y.u
                Loader {
                    active: !!card.item.music && !card.item.live
                    visible: active
                    anchors.verticalCenter: parent.verticalCenter
                    sourceComponent: Icon { name: "note"; size: 26 * Y.u; color: "white" }
                }
                Loader {                     // a Short: its mark instead of a length
                    active: card.kind === "short" && !card.item.duration
                    visible: active
                    anchors.verticalCenter: parent.verticalCenter
                    sourceComponent: Icon { name: "shorts"; filled: true; size: 30 * Y.u; color: "white" }
                }
                Text {
                    id: badge
                    visible: !!text
                    text: card.item.live ? "LIVE" : card.item.duration || ""
                    color: "white"
                    font.family: Y.font; font.pixelSize: 26 * Y.u; font.weight: Font.Medium
                }
            }
        }
        Item {                               // watched so far: solid #FF0033, 5 px, no track (YouTube's cards)
            id: progress
            visible: Y.progressOf(card.item) > 0
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 5 * Y.u
            Rectangle { width: parent.width * Math.min(1, Y.progressOf(card.item)); height: parent.height; color: Y.red }
        }
    }

    // ------------------------------------------------------------------ text
    // the title (two lines, 48 apart), the channel 45 under its last line, and the badges and the
    // views and age 37 under that: badges always sit in a line of text, before it
    Column {
        id: caption
        visible: !card.box && card.captioned && !card.topic
        anchors { left: art.left; top: art.bottom; topMargin: 23 * Y.u }
        width: card.artW
        // Read the caption here so saved Home cards and freshly loaded cards follow the same rules.
        readonly property var supplied: card.item.lines || []
        readonly property var fetched: Y.stats[card.item.id] || {}
        readonly property var details: card.kind === "video" && visible ? videoDetails(supplied, fetched) : null
        readonly property bool missingStats: !!details && (!details.views || !details.date)
        readonly property var lines: {
            if (!details) return supplied;
            const stats = [details.views || fetched.views, details.date || fetched.date].filter(Boolean).join(" • ");
            // Reserve the stats row while a channel-only card waits for the watch page.
            return details.channel ? [details.channel, stats] : [stats];
        }
        function videoDetails(lines, watch) {
            if (lines.length < 1 || lines.length > 2) return null;
            let rest = lines[lines.length - 1].trim();
            // TV shelves can put "NASA 1.3M 7d ago" in one line, omitting the usual separators.
            const age = rest.match(/(?:^|[\s•]+)((?:(?:Streamed|Premiered)\s+)?\d+\s*(?:s|m|h|d|w|mo|y|seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s+ago)$/i);
            if (age) rest = rest.slice(0, age.index);
            const count = rest.match(/(?:^|[\s•]+)(\d[\d,.]*[KMB]?(?:\s+views?)?|No views)$/i);
            // Without a label or another stat, an ending like "Studio 54" can be a channel name.
            // Treat an ambiguous compact count as views only if the watch page confirms it.
            let views = "";
            if (count) {
                const token = count[1];
                const labelled = /views?$/i.test(token);
                const separate = count[0].includes("•") || (lines.length === 2 && count.index === 0);
                const compactPair = age && /[KMB]$/i.test(token);
                const prefix = rest.slice(0, count.index);
                if (labelled || separate || compactPair || (watch.channel && prefix === watch.channel)) {
                    views = labelled ? token : token + (token === "1" ? " view" : " views");
                    rest = prefix;
                }
            }
            // Preserve other second lines, such as a carousel's synopsis, verbatim.
            if (lines.length === 2 && rest) return null;
            return {channel: lines.length === 2 ? lines[0] : rest, views: views, date: age ? age[1] : ""};
        }
        Timer {
            running: card.on && caption.missingStats && !Y.shot
            interval: 700
            onTriggered: Y.wantStats(card.item.id)
        }
        readonly property var badges: card.item.badges || []
        Text {
            width: parent.width - (card.round ? 0 : 20 * Y.u)   // YouTube's title box stops 20 px short of the picture's edge
            text: card.title
            color: card.on ? Y.text : Y.dim
            Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
            font.family: Y.font; font.pixelSize: Y.tTitle; font.weight: Font.DemiBold
            wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
            horizontalAlignment: card.round ? Text.AlignHCenter : Text.AlignLeft
            lineHeightMode: Text.FixedHeight; lineHeight: Y.tTitleLine
        }
        Item { width: 1; height: 4 * Y.u }
        Repeater {                           // the channel, then the badges and the views and age
            model: caption.lines.length >= 2 ? 2 : caption.lines.length || caption.badges.length ? 1 : 0
            Item {
                id: metaLine
                required property int index
                readonly property int rows: caption.lines.length >= 2 ? 2 : 1
                readonly property bool last: index === rows - 1
                readonly property string line: index === 0 ? caption.lines[0] || "" : caption.lines.slice(1).join(" • ")
                width: caption.width
                height: last ? 34 * Y.u : 37 * Y.u
                Row {
                    height: 34 * Y.u
                    spacing: 8 * Y.u
                    anchors.horizontalCenter: card.round ? parent.horizontalCenter : undefined
                    Repeater {
                        model: metaLine.last ? caption.badges : []
                        Rectangle {
                            required property string modelData
                            width: bt.implicitWidth + 12 * Y.u
                            height: 34 * Y.u
                            radius: 4 * Y.u
                            color: Y.raised
                            Text { id: bt; anchors.centerIn: parent; text: parent.modelData; color: Y.dim; font.family: Y.font; font.pixelSize: 24 * Y.u; font.weight: Font.Medium }
                        }
                    }
                    Text {
                        width: Math.min(implicitWidth, card.artW - x)
                        height: 34 * Y.u
                        verticalAlignment: Text.AlignVCenter
                        text: metaLine.line
                        color: Y.dim
                        font.family: Y.font; font.pixelSize: card.round ? Y.tSmall + 2 * Y.u : metaLine.index === 0 ? Y.tMeta : card.metaSize
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }
    readonly property real panelH: 194 * Y.u          // boxed: the panel under the picture
    property color panelColor: on ? Y.text : Y.raised
    Behavior on panelColor { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
    Loader {
        active: card.box
        anchors { left: art.left; right: art.right; top: art.bottom }
        height: card.panelH
        sourceComponent: Rectangle {
            color: card.panelColor
            radius: Y.radius
            Rectangle { width: parent.width; height: parent.radius; color: parent.color }   // square top
            Column {
                anchors { fill: parent; margins: 24 * Y.u; topMargin: 26 * Y.u }
                spacing: 2 * Y.u
                Text {
                    width: parent.width
                    text: card.title
                    color: card.on ? Y.ink : Y.dim
                    Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
                    font.family: Y.font; font.pixelSize: 34 * Y.u; font.weight: Font.Bold
                    elide: Text.ElideRight
                }
                Item { width: 1; height: 36 * Y.u }
                Repeater {                       // the whole title (it's cut short above), then the channel and the rest
                    model: [card.title, (card.item.lines || []).join(" • ")].filter(x => !!x)
                    Text {
                        required property string modelData
                        width: parent.width
                        text: modelData
                        color: card.on ? "#909090" : "#717171"
                        Behavior on color { ColorAnimation { duration: 130; easing.type: Easing.OutCubic } }
                        font.family: Y.font; font.pixelSize: Y.tSmall
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }
    Rectangle {                              // a boxed card's focus: white right up to the ring (no dark hairline
        opacity: card.on && card.box ? 1 : 0  // where the panel's rounding and the ring's meet)
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
        z: -1
        x: -Y.ring; y: -Y.ring
        width: card.artW + 2 * Y.ring
        height: art.height + card.panelH + 2 * Y.ring
        radius: Y.radius + Y.ring
        color: Y.text
    }
    Rectangle {                              // the focus ring
        opacity: card.on ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: 130; easing.type: Easing.OutCubic } }
        x: -Y.ring; y: -Y.ring
        width: card.artW + 2 * Y.ring
        height: (card.box ? art.height + card.panelH : art.height) + 2 * Y.ring
        radius: (card.round ? card.thumbH / 2 : card.corner) + Y.ring
        color: "transparent"
        border.color: Y.text
        border.width: Y.ring
    }
}
