// Timelapse: a camera's recordings sped up (couchbox.timelapse): which camera, over when (the
// last hour, the last 3 hours, today so far, yesterday) and how fast (2x to 1200x, the speeds
// that make a sensible length for that time). Frigate makes it in the background
// (couchbox-timelapse: it carries on when the app is closed), and it's kept: Saved lists every
// one, the newest first, with the day's directed timelapse (every camera, made at 5 pm).
// Up/Down move. Left/Right (or OK) step a choice; OK on Make starts one; Right from Make goes to
// Saved, where OK plays one (makes one that failed again) and Left comes back. Left on Make, and
// Back, go to the sidebar.
import QtQuick

FocusScope {
    id: page
    property var spans: []                   // timelapse.spans(): [{key, label, start, end, speeds, best}]
    property bool loading: true
    property string problem: ""
    property int camIdx: 0
    property int spanIdx: 0
    property int speedIdx: 0
    property int idx: 0
    property int zone: 0                     // 0 the choices, 1 Saved
    property int si: 0                       // Saved's current row
    property var saved: []                   // timelapse.listing()s: [{id, title, when, detail, state, percent, error, file, ...}]
    property var was: ({})                   // id -> state, to say when one being made is ready
    signal toRail()
    signal play(var item)

    readonly property var cam: F.cameras[camIdx] || {name: "", label: ""}
    readonly property var span: spans[spanIdx] || null
    readonly property var speeds: span ? span.speeds : []
    readonly property var speed: speeds[speedIdx] || null
    readonly property bool anyMaking: saved.some(x => x.state === "making")
    readonly property var rows: [
        {key: "camera", label: "Camera", value: cam.label},
        {key: "span", label: "When", value: span ? span.label : ""},
        {key: "speed", label: "Speed", value: speed ? speed.label : "", sub: speed ? speed.lengthLabel + " of video" : ""},
        {key: "make", label: "Make timelapse", value: "", sub: speed ? "Ready in about " + ready(speed.ready) : ""}
    ]

    function ready(s) { return s < 50 ? "a minute" : Math.round(s / 60) + " min"; }

    function load() {
        loading = true; problem = "";
        F.call("timelapseChoices", {}, r => {
            const key = span ? span.key : "", sp = speed ? speed.speed : 0;
            spans = r.spans;
            const i = spans.findIndex(s => s.key === key);
            spanIdx = i >= 0 ? i : Math.min(1, spans.length - 1);
            const j = speeds.findIndex(s => s.speed === sp);
            speedIdx = j >= 0 ? j : (span ? span.best : 0);
            loading = false;
        }, e => { problem = e; loading = false; });
        refresh();
    }
    function took(list) {                    // a new list: say which ones are ready since the last
        const before = was, now = {};
        for (const x of list) {              // (ready: it plays, from Frigate's copy while the TV's is coming)
            now[x.id] = x.state + (x.stream ? ":stream" : "");
            if (before[x.id] === "making" && (x.state === "ready" || x.stream)) F.toast("The timelapse is ready: " + x.title + ".");
            else if (String(before[x.id]).startsWith("making") && x.state === "failed") F.toast(x.error || "The timelapse couldn't be made.");
        }
        was = now;
        const curId = saved[si] ? saved[si].id : "";
        if (JSON.stringify(list) !== JSON.stringify(saved)) saved = list;
        const keep = saved.findIndex(x => x.id === curId);   // a new one on top: the focus stays on the same one
        si = Math.max(0, Math.min(keep >= 0 ? keep : si, saved.length - 1));
        if (!saved.length) zone = 0;
    }
    function refresh() { F.call("timelapseList", {}, r => took(r.saved)); }
    onVisibleChanged: if (visible) load()
    function show(camera) {                  // from a camera full screen: that camera
        const i = F.cameras.findIndex(c => c.name === camera);
        if (i >= 0) camIdx = i;
        idx = 0; zone = 0;
    }

    function step(key, d) {
        if (key === "camera") camIdx = (camIdx + d + F.cameras.length) % Math.max(1, F.cameras.length);
        else if (key === "span" && spans.length) { spanIdx = (spanIdx + d + spans.length) % spans.length; speedIdx = span.best; }
        else if (key === "speed" && speeds.length) speedIdx = Math.max(0, Math.min(speeds.length - 1, speedIdx + d));
    }
    function make() {
        if (!cam.name || !speed) return;
        F.call("timelapseMake", {camera: cam.name, label: cam.label, span: span.key, speed: speed.speed},
               r => {
                   took(r.saved);
                   const i = saved.findIndex(x => x.id === r.id), x = saved[i];
                   if (x && x.state === "ready") { si = i; open(x); }
                   else F.toast("Making it. It's under Saved.");
               },
               e => F.toast(e));
    }
    function open(x) {
        if (!x) return;
        if (x.state === "making" && !x.stream) { F.toast("Still making it: " + Math.floor(x.percent) + "%."); return; }
        if (x.state === "failed") { F.call("timelapseRetry", {id: x.id}, r => took(r.saved), e => F.toast(e)); F.toast("Making it again."); return; }
        play({id: "", camera: "", file: x.file || x.stream, cameraLabel: x.title, fromTimeline: true, live: false, reviewed: true,
              kinds: [], names: [], severity: "", start: x.start, end: x.end, speed: x.speed, shots: x.shots,
              timelapse: "Timelapse, " + x.speed + "x", when: x.when});
    }
    Timer {                                  // one being made: how far along
        interval: 2000; repeat: true
        running: page.visible && page.anyMaking
        onTriggered: page.refresh()
    }

    Keys.onUpPressed: { if (zone === 1) si = Math.max(0, si - 1); else idx = Math.max(0, idx - 1); }
    Keys.onDownPressed: { if (zone === 1) si = Math.min(saved.length - 1, si + 1); else idx = Math.min(rows.length - 1, idx + 1); }
    Keys.onLeftPressed: {
        if (zone === 1) { zone = 0; idx = rows.length - 1; }
        else if (rows[idx].key === "make") toRail();
        else step(rows[idx].key, -1);
    }
    Keys.onRightPressed: {
        if (zone === 1) return;
        if (rows[idx].key === "make") { if (saved.length) zone = 1; }
        else step(rows[idx].key, 1);
    }
    Keys.onReturnPressed: zone === 1 ? open(saved[si]) : rows[idx].key === "make" ? make() : step(rows[idx].key, 1)
    Keys.onEnterPressed: zone === 1 ? open(saved[si]) : rows[idx].key === "make" ? make() : step(rows[idx].key, 1)

    Column {                                     // the title
        id: head
        x: 56 * F.u; y: 48 * F.u
        width: page.width - x - F.edge
        spacing: 14 * F.u
        Row {
            spacing: 20 * F.u
            Text { id: heading; text: "Timelapse"; color: F.text; font.family: F.font; font.pixelSize: F.tTitle; font.weight: Font.Bold }
            Text { anchors.baseline: heading.baseline; text: "A camera sped up"; color: F.dim; font.family: F.font; font.pixelSize: F.tMeta + 2 * F.u }
        }
        Text {
            width: parent.width
            visible: !!page.problem
            wrapMode: Text.WordWrap
            text: page.problem
            color: F.detection; font.family: F.font; font.pixelSize: F.tMeta
        }
    }

    Column {                                     // the choices
        id: list
        x: 56 * F.u
        y: head.y + head.height + 40 * F.u
        width: 640 * F.u
        spacing: 12 * F.u
        opacity: page.loading ? 0 : 1
        Repeater {
            model: page.rows
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                readonly property bool cur: page.activeFocus && page.zone === 0 && page.idx === index
                readonly property bool primary: modelData.key === "make"
                width: list.width
                height: (modelData.sub ? 96 : 78) * F.u
                radius: 12 * F.u
                clip: true
                color: primary ? (cur ? F.accent : "#1d4ed8") : cur ? F.panel2 : F.panel
                border.color: cur ? F.focus : F.line
                border.width: (cur ? 3 : 1) * F.u
                Column {
                    anchors { left: parent.left; leftMargin: 28 * F.u; right: value.left; rightMargin: 20 * F.u; verticalCenter: parent.verticalCenter }
                    spacing: 4 * F.u
                    Text { width: parent.width; text: row.modelData.label; color: F.text; font.family: F.font; font.pixelSize: 28 * F.u; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    Text { width: parent.width; visible: !!row.modelData.sub; text: row.modelData.sub || ""; color: row.primary ? "#dbeafe" : F.dim; font.family: F.font; font.pixelSize: 21 * F.u; elide: Text.ElideRight }
                }
                Row {                                // ◀ value ▶ (the arrows while it has focus; their room always, so the value stays put)
                    id: value
                    anchors { right: parent.right; rightMargin: 28 * F.u; verticalCenter: parent.verticalCenter }
                    spacing: 16 * F.u
                    readonly property bool arrows: !row.primary && row.cur
                    Text { visible: !row.primary; opacity: value.arrows ? 1 : 0; text: "◀"; color: F.text; font.family: F.font; font.pixelSize: 26 * F.u }
                    Text {
                        width: Math.min(implicitWidth, row.width * 0.5)
                        text: row.modelData.value || ""
                        elide: Text.ElideRight
                        color: row.cur ? F.text : F.text2
                        font.family: F.font; font.pixelSize: 26 * F.u
                    }
                    Text { visible: !row.primary; opacity: value.arrows ? 1 : 0; text: "▶"; color: F.text; font.family: F.font; font.pixelSize: 26 * F.u }
                }
            }
        }
    }

    Column {                                     // the camera then (the middle of the time chosen)
        anchors { left: list.left; right: list.right; top: list.bottom; topMargin: 28 * F.u }
        spacing: 14 * F.u
        opacity: page.loading ? 0 : 1
        Rectangle {
            id: picBox
            width: parent.width; height: Math.round(width * 9 / 16)
            radius: F.radius; color: "#111114"
            clip: true
            readonly property string want: page.cam.name && page.span
                ? backend.frame(page.cam.name, Math.round((page.span.start + page.span.end) / 2 / 60) * 60, Math.round(F.px(height))) : ""
            Image {
                anchors.centerIn: parent
                visible: pic.status !== Image.Ready
                width: 80 * F.u; height: width; sourceSize: F.sz(width, height)
                source: F.icon("timelapse"); opacity: 0.12
            }
            Image { id: pic; anchors.fill: parent; fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false; source: picBox.want }
        }
        Row {                                    // the camera (shortened if it must be) and the whole time
            width: parent.width
            Text {
                width: Math.min(implicitWidth, parent.width - hoursText.implicitWidth)
                elide: Text.ElideRight
                text: page.cam.label
                color: F.text2; font.family: F.font; font.pixelSize: F.tMeta
            }
            Text { id: hoursText; text: page.span ? "  ·  " + page.span.hours : ""; color: F.text2; font.family: F.font; font.pixelSize: F.tMeta }
        }
    }

    Item {                                       // Saved: every one kept, and the ones being made
        id: savedBox
        anchors { left: list.right; leftMargin: 48 * F.u; right: parent.right; rightMargin: F.edge; top: list.top; bottom: parent.bottom; bottomMargin: 40 * F.u }
        Row {
            id: savedHead
            spacing: 16 * F.u
            Text { id: savedTitle; text: "Saved"; color: F.text; font.family: F.font; font.pixelSize: F.tHead; font.weight: Font.DemiBold }
            Text { anchors.baseline: savedTitle.baseline; visible: page.saved.length > 0; text: page.saved.length; color: F.faint; font.family: F.font; font.pixelSize: F.tMeta }
        }
        Flickable {
            id: flick
            anchors { left: parent.left; right: parent.right; top: savedHead.bottom; topMargin: 18 * F.u; bottom: parent.bottom }
            contentHeight: savedCol.height
            interactive: false
            clip: true
            Behavior on contentY { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
            function keep() {                    // the current row in sight
                const item = savedCol.children[page.si];
                if (!item) { contentY = 0; return; }
                if (item.y < contentY) contentY = item.y;
                else if (item.y + item.height > contentY + height) contentY = item.y + item.height - height;
            }
            Column {
                id: savedCol
                width: flick.width
                spacing: 12 * F.u
                Repeater {
                    model: page.saved.length         // (a count: progress changes rows in place, the pictures stay)
                    delegate: Rectangle {
                        id: srow
                        required property int index
                        readonly property var modelData: page.saved[index] || ({})
                        readonly property bool cur: page.activeFocus && page.zone === 1 && page.si === index
                        readonly property bool making: modelData.state === "making"
                        readonly property bool copying: making && !!modelData.stream     // made: it plays while it's saved on the TV
                        readonly property bool failed: modelData.state === "failed"
                        width: savedCol.width
                        height: 132 * F.u
                        radius: 12 * F.u
                        clip: true
                        color: cur ? F.panel2 : F.panel
                        border.color: cur ? F.focus : F.line
                        border.width: (cur ? 3 : 1) * F.u
                        Rectangle {                  // a picture from it
                            id: thumb
                            x: 14 * F.u; anchors.verticalCenter: parent.verticalCenter
                            width: 184 * F.u; height: Math.round(width * 9 / 16)
                            radius: 8 * F.u; color: "#111114"; clip: true
                            Image {
                                anchors.centerIn: parent
                                visible: tpic.status !== Image.Ready
                                width: 44 * F.u; height: width; sourceSize: F.sz(width, height)
                                source: F.icon("timelapse"); opacity: 0.18
                            }
                            Image {
                                id: tpic
                                anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true
                                opacity: srow.failed ? 0.35 : 1
                                source: srow.modelData.artCamera ? backend.frame(srow.modelData.artCamera, srow.modelData.artTime, Math.round(F.px(thumb.height))) : ""
                            }
                        }
                        Column {
                            anchors { left: thumb.right; leftMargin: 22 * F.u; right: parent.right; rightMargin: 24 * F.u; verticalCenter: parent.verticalCenter }
                            spacing: 5 * F.u
                            Text { width: parent.width; text: srow.modelData.title; color: F.text; font.family: F.font; font.pixelSize: 27 * F.u; font.weight: Font.DemiBold; elide: Text.ElideRight }
                            Text { width: parent.width; text: srow.modelData.when; color: F.text2; font.family: F.font; font.pixelSize: 21 * F.u; elide: Text.ElideRight }
                            Text {
                                width: parent.width; elide: Text.ElideRight
                                text: srow.copying ? "Ready  ·  saving to this TV"
                                    : srow.making ? "Making  ·  " + Math.floor(srow.modelData.percent) + "%"
                                    : srow.failed ? (srow.modelData.error || "It couldn't be made.") : srow.modelData.detail
                                color: srow.making ? F.focus : srow.failed ? F.alert : F.dim
                                font.family: F.font; font.pixelSize: 21 * F.u
                            }
                        }
                        Item {                       // being made: how far along, and that it's moving
                            visible: srow.making
                            anchors { left: thumb.right; leftMargin: 22 * F.u; right: parent.right; rightMargin: 24 * F.u; bottom: parent.bottom; bottomMargin: 14 * F.u }
                            height: 5 * F.u
                            clip: true
                            Rectangle { anchors.fill: parent; radius: height / 2; color: "#33ffffff" }
                            Rectangle {
                                width: parent.width * Math.max(0.02, srow.modelData.percent / 100); height: parent.height
                                radius: height / 2
                                color: F.accent
                                Behavior on width { NumberAnimation { duration: 900; easing.type: Easing.OutCubic } }
                            }
                            Rectangle {
                                width: 140 * F.u; height: parent.height
                                gradient: Gradient {
                                    orientation: Gradient.Horizontal
                                    GradientStop { position: 0; color: "#00ffffff" }
                                    GradientStop { position: 0.5; color: "#66ffffff" }
                                    GradientStop { position: 1; color: "#00ffffff" }
                                }
                                NumberAnimation on x { running: srow.making && page.visible; from: -140 * F.u; to: srow.width; duration: 1600; loops: Animation.Infinite }
                            }
                        }
                    }
                }
            }
        }
        Text {
            anchors { left: parent.left; right: parent.right; top: flick.top; topMargin: 8 * F.u }
            visible: !page.saved.length && !page.loading
            wrapMode: Text.WordWrap
            text: "None yet"
            color: F.dim; font.family: F.font; font.pixelSize: F.tBody
        }
    }
    onSiChanged: flick.keep()
    onZoneChanged: flick.keep()

    Text {
        anchors.centerIn: parent
        visible: page.loading
        text: "Loading…"
        color: F.dim; font.family: F.font; font.pixelSize: 30 * F.u
    }
}
