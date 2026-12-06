// Closed captions overlay drawn in QML over the video (or on the Settings → Captions preview):
// supports all nine YouTube TV Caption style options (font family, font color, font size, text
// opacity, character edge style, background color/opacity, window color/opacity), per-line snug
// background boxes inside an optional outer window box, and smooth vertical repositioning when
// the player controls open or hide.
import QtQuick

Item {
    id: root
    property string text: ""
    property var style: Y.captionStyle()
    property real scaleBase: Y.u
    property real bottomMargin: 54 * scaleBase
    property real maxWidth: width * 0.84
    Behavior on bottomMargin { NumberAnimation { duration: Y.tPanel; easing.type: Easing.Bezier; easing.bezierCurve: Y.curve } }

    readonly property var lines: {
        const raw = String(text || "").replace(/\r\n/g, "\n").split("\n").map(l => l.trim()).filter(l => !!l);
        return raw;
    }
    readonly property var st: Object.assign({}, Y.captionStyleDefaults, style || {})
    readonly property real sizeMul: ({
        "50": 0.55, "75": 0.78, "100": 1.0, "150": 1.38, "200": 1.72, "300": 2.15
    })[String(st.size)] || 1.0
    readonly property real fontPx: Math.max(12, Math.round(44 * scaleBase * sizeMul))
    readonly property string fontFamily: ({
        proportional_sans: Y.font,
        monospaced_sans: Y.monoSansFont,
        proportional_serif: Y.serifFont,
        monospaced_serif: Y.monoSerifFont,
        casual: Y.casualFont,
        cursive: Y.serifFont,
        small_caps: Y.font
    })[st.font] || Y.font
    readonly property bool isItalic: st.font === "cursive"
    readonly property bool isSmallCaps: st.font === "small_caps"
    readonly property string edge: st.edge || "none"
    function alphaColor(name, pct) {
        const h = Y.captionColorHex(name).replace("#", "");
        const r = parseInt(h.slice(0, 2), 16) / 255;
        const g = parseInt(h.slice(2, 4), 16) / 255;
        const b = parseInt(h.slice(4, 6), 16) / 255;
        const a = Math.max(0, Math.min(1, (parseFloat(pct) || 0) / 100));
        return Qt.rgba(r, g, b, a);
    }
    readonly property color fgColor: alphaColor(st.color || "white", st.text_opacity || "100")
    readonly property color bgColor: alphaColor(st.bg_color || "black", st.bg_opacity !== undefined ? st.bg_opacity : "75")
    readonly property color winColor: alphaColor(st.window_color || "black", st.window_opacity || "0")
    readonly property bool hasWin: (parseFloat(st.window_opacity) || 0) > 0
    readonly property bool hasBg: (parseFloat(st.bg_opacity !== undefined ? st.bg_opacity : "75") || 0) > 0
    readonly property real textAlpha: Math.max(0.25, Math.min(1, (parseFloat(st.text_opacity) || 100) / 100))

    visible: lines.length > 0 && opacity > 0
    Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }

    Rectangle {
        id: winBox
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: root.bottomMargin
        readonly property real pad: root.hasWin ? 14 * root.scaleBase : 0
        width: Math.min(root.maxWidth, lineCol.implicitWidth + 2 * pad)
        height: lineCol.implicitHeight + 2 * pad
        radius: 10 * root.scaleBase
        color: root.hasWin ? root.winColor : "transparent"

        Column {
            id: lineCol
            anchors.centerIn: parent
            spacing: Math.round(4 * root.scaleBase)
            Repeater {
                model: root.lines
                Rectangle {
                    id: lineBox
                    required property string modelData
                    anchors.horizontalCenter: parent.horizontalCenter
                    readonly property real padX: root.hasBg ? Math.round(16 * root.scaleBase) : Math.round(4 * root.scaleBase)
                    readonly property real padY: root.hasBg ? Math.round(4 * root.scaleBase) : 0
                    readonly property real availW: Math.max(40, root.maxWidth - 2 * winBox.pad - 2 * padX)
                    TextMetrics {
                        id: tm
                        font.family: root.fontFamily
                        font.pixelSize: root.fontPx
                        font.italic: root.isItalic
                        font.capitalization: root.isSmallCaps ? Font.SmallCaps : Font.MixedCase
                        font.weight: Font.Normal
                        text: lineBox.modelData
                    }
                    readonly property real textW: Math.min(availW, Math.ceil(Math.max(tm.advanceWidth, tm.boundingRect.width)) + 6 * root.scaleBase)
                    width: textW + 2 * padX
                    height: mainText.implicitHeight + 2 * padY
                    radius: Math.round(5 * root.scaleBase)
                    color: root.hasBg ? root.bgColor : "transparent"

                    // Drop shadow / raised / depressed edge layers behind the main glyphs
                    Text {
                        visible: root.edge === "drop_shadow" || root.edge === "raised" || root.edge === "depressed"
                        x: lineBox.padX + (root.edge === "depressed" ? -2.2 : 2.4) * root.scaleBase
                        y: lineBox.padY + (root.edge === "depressed" ? -2.2 : 2.4) * root.scaleBase
                        width: lineBox.textW
                        text: lineBox.modelData
                        color: Qt.rgba(0, 0, 0, 0.85 * root.textAlpha)
                        font.family: root.fontFamily
                        font.pixelSize: root.fontPx
                        font.italic: root.isItalic
                        font.capitalization: root.isSmallCaps ? Font.SmallCaps : Font.MixedCase
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        visible: root.edge === "raised" || root.edge === "depressed"
                        x: lineBox.padX + (root.edge === "raised" ? -1.4 : 1.4) * root.scaleBase
                        y: lineBox.padY + (root.edge === "raised" ? -1.4 : 1.4) * root.scaleBase
                        width: lineBox.textW
                        text: lineBox.modelData
                        color: Qt.rgba(1, 1, 1, 0.45 * root.textAlpha)
                        font.family: root.fontFamily
                        font.pixelSize: root.fontPx
                        font.italic: root.isItalic
                        font.capitalization: root.isSmallCaps ? Font.SmallCaps : Font.MixedCase
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        id: mainText
                        x: lineBox.padX
                        y: lineBox.padY
                        width: lineBox.textW
                        text: lineBox.modelData
                        color: root.fgColor
                        font.family: root.fontFamily
                        font.pixelSize: root.fontPx
                        font.italic: root.isItalic
                        font.capitalization: root.isSmallCaps ? Font.SmallCaps : Font.MixedCase
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        style: root.edge === "uniform" ? Text.Outline : Text.Normal
                        styleColor: Qt.rgba(0, 0, 0, 0.92 * root.textAlpha)
                    }
                }
            }
        }
    }
}
