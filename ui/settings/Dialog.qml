// A message or a question over the page: text, an optional QR code, monospace code block,
// live status with spinner, and buttons (Left/Right choose, OK presses, Back closes).
import QtQuick
import QtQuick.Window
import CouchKit

FocusScope {
    id: dlg
    visible: false
    z: 70
    property string title: ""
    property string text: ""
    property string qr: ""
    property string extra: ""
    property string extraTone: ""
    property string url: ""
    property string code: ""
    property string status: ""
    property string statusTone: ""
    property bool textDim: false
    property bool busy: false
    property real cardWidth: 0
    property real cardMinHeight: 0
    property var buttons: ["OK"]
    property int current: 0
    property var done: null
    property var cancelCb: null
    property var returnFocus: null

    function show(t, body, q, x, btns, cb) {
        showRich({title: t, text: body, qr: q || "", extra: x || "", buttons: btns || ["OK"], done: cb || null});
    }
    function showRich(opts) {
        const o = opts || {};
        if (!visible) returnFocus = Window.activeFocusItem;
        title = o.title || "";
        text = o.text || "";
        qr = o.qr || "";
        extra = o.extra || "";
        extraTone = o.extraTone || "";
        url = o.url || "";
        code = o.code || "";
        status = o.status || "";
        statusTone = o.statusTone || "";
        textDim = !!o.textDim;
        busy = !!o.busy;
        cardWidth = o.cardWidth || 0;
        cardMinHeight = o.cardMinHeight || 0;
        buttons = o.buttons || ["OK"];
        done = o.done || null;
        cancelCb = o.onCancel || null;
        current = o.current !== undefined ? o.current : buttons.length - 1;
        visible = true;
        forceActiveFocus();
    }
    function close(i, silent) {
        visible = false;
        if (returnFocus) returnFocus.forceActiveFocus();
        const cb = done; done = null;
        const cancel = cancelCb; cancelCb = null;
        if (silent) return;
        if (cb && i >= 0) cb(i);
        else if (cancel && i < 0) cancel();
    }
    Keys.onLeftPressed: current = Math.max(0, current - 1)
    Keys.onRightPressed: current = Math.min(buttons.length - 1, current + 1)
    Keys.onReturnPressed: close(current, false)
    Keys.onEnterPressed: close(current, false)
    Keys.onEscapePressed: close(-1, false)
    Keys.onBackPressed: close(-1, false)

    Rectangle { anchors.fill: parent; color: Qt.rgba(0.02, 0.03, 0.05, 0.8) }
    Rectangle {
        id: card
        anchors.centerIn: parent
        width: Math.min(parent.width - 160 * T.u, (dlg.cardWidth > 0 ? dlg.cardWidth : dlg.qr ? 1300 : 960) * T.u)
        height: Math.max(dlg.cardMinHeight * T.u, content.height + 80 * T.u)
        radius: 24 * T.u
        color: T.panel
        border.color: T.line
        Row {
            id: content
            x: 48 * T.u
            anchors.verticalCenter: parent.verticalCenter
            spacing: 48 * T.u
            Rectangle {
                visible: dlg.qr !== ""
                width: 360 * T.u; height: width; radius: 16 * T.u
                color: "white"
                Image { anchors.fill: parent; anchors.margins: 14 * T.u; source: dlg.qr; smooth: false }
            }
            Column {
                width: card.width - 96 * T.u - (dlg.qr ? 408 * T.u : 0)
                spacing: 18 * T.u
                Text {
                    width: parent.width
                    text: dlg.title
                    color: T.text
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    font.family: T.font; font.pixelSize: 36 * T.u; font.weight: Font.Bold
                }
                Text {
                    width: parent.width
                    visible: dlg.text !== ""
                    text: dlg.text
                    color: dlg.textDim ? T.dim : T.text
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    lineHeight: 1.15
                    font.family: T.font; font.pixelSize: 25 * T.u
                }
                Text {
                    width: parent.width
                    visible: dlg.url !== ""
                    text: dlg.url
                    color: T.accent
                    wrapMode: Text.WrapAnywhere
                    textFormat: Text.PlainText
                    font.family: T.font; font.pixelSize: 29 * T.u; font.weight: Font.DemiBold
                }
                Rectangle {
                    visible: dlg.code !== ""
                    width: parent.width
                    height: codeText.implicitHeight + 28 * T.u
                    radius: 14 * T.u
                    color: T.bg
                    border.color: T.line
                    Text {
                        id: codeText
                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 22 * T.u; rightMargin: 22 * T.u }
                        text: dlg.code
                        color: T.text
                        wrapMode: Text.Wrap
                        textFormat: Text.PlainText
                        lineHeight: 1.25
                        font.family: "DejaVu Sans Mono"; font.pixelSize: 21 * T.u
                    }
                }
                Text {
                    width: parent.width
                    visible: dlg.extra !== ""
                    text: dlg.extra
                    color: dlg.extraTone === "warn" ? T.warn : dlg.extraTone === "bad" ? T.bad : T.dim
                    wrapMode: Text.WrapAnywhere
                    textFormat: Text.PlainText
                    font.family: T.font; font.pixelSize: 21 * T.u
                }
                Row {
                    visible: dlg.status !== "" || dlg.busy
                    width: parent.width
                    spacing: 14 * T.u
                    topPadding: 4 * T.u
                    Spinner {
                        visible: dlg.busy
                        running: dlg.visible && dlg.busy
                        color: T.accent
                        implicitWidth: 28 * T.u
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        width: parent.width - (dlg.busy ? 42 * T.u : 0)
                        anchors.verticalCenter: parent.verticalCenter
                        text: dlg.status
                        color: dlg.statusTone === "bad" ? T.bad : dlg.statusTone === "good" ? T.good : T.dim
                        wrapMode: Text.WordWrap
                        textFormat: Text.PlainText
                        font.family: T.font; font.pixelSize: 23 * T.u
                        font.weight: dlg.statusTone === "bad" ? Font.Medium : Font.Normal
                    }
                }
                Row {
                    spacing: 16 * T.u
                    topPadding: 10 * T.u
                    Repeater {
                        model: dlg.buttons
                        Rectangle {
                            required property string modelData
                            required property int index
                            readonly property bool cur: index === dlg.current
                            width: label.implicitWidth + 64 * T.u; height: 66 * T.u; radius: 12 * T.u
                            color: cur ? T.accent : T.panel2
                            Text {
                                id: label
                                anchors.centerIn: parent
                                text: modelData
                                color: parent.cur ? T.accentInk : T.text
                                font.family: T.font; font.pixelSize: 24 * T.u; font.weight: Font.DemiBold
                            }
                        }
                    }
                }
            }
        }
    }
}
