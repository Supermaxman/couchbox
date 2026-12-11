// couchbox: colours, typography, and viewport-scaled units shared by the home screen.
// Structural spacing uses u (height / 1080) so layouts never collide or overflow across
// 100% (1920x1080), 150% (1280x720), and 200% (960x540) interface sizes; typography and
// key chrome controls use tu = u * scaleBoost so raising Interface size delivers genuine
// monotonic readability growth in physical pixels while keeping safe proportions.
pragma Singleton
import QtQuick

QtObject {
    id: s

    property real viewWidth: 1920
    property real viewHeight: 1080
    function setViewport(w, h) {
        if (w > 0) viewWidth = w;
        if (h > 0) viewHeight = h;
    }

    readonly property real dpr: Qt.application.screens.length ? Qt.application.screens[0].devicePixelRatio : 1
    function px(n) { return Math.max(1, Math.ceil(n * dpr)); }
    function sz(w, h) { return Qt.size(px(w), px(h)); }

    // Structural unit (1.0 at 100% 1080p, 0.667 at 150%, 0.50 at 200%)
    readonly property real u: Math.max(0.25, Math.min(viewWidth / 1920, viewHeight / 1080))
    // Monotonic physical readability boost: 1.00x at 100%, 1.15x at 150%, 1.30x at 200%
    readonly property real scaleBoost: 1.0 + 0.30 * Math.max(0, Math.min(1, (1.0 / u) - 1.0))
    // Typography & chrome unit
    readonly property real tu: u * scaleBoost

    // 10-foot typography scale (meets >=20px badge / >=22px meta / >=24px body at 100%,
    // stepping monotonically larger in physical pixels through 150% and 200%)
    readonly property int tBadge: Math.max(12, Math.round(20 * tu))
    readonly property int tMeta: Math.max(13, Math.round(22 * tu))
    readonly property int tBody: Math.max(15, Math.round(24 * tu))
    readonly property int tMenuItem: Math.max(16, Math.round(26 * tu))
    readonly property int tHead: Math.max(17, Math.round(28 * tu))
    readonly property int tMenuTitle: Math.max(20, Math.round(34 * tu))
    readonly property int tWeatherTemp: Math.max(24, Math.round(42 * tu))
    readonly property int tClock: Math.max(36, Math.round(64 * tu))

    // Focus dual-ring geometry (dark isolation halo + bright outer ring)
    readonly property int ringWidth: Math.max(2, Math.round(4 * u))
    readonly property int haloWidth: Math.max(2, Math.round(3 * u))
    readonly property int ringPad: ringWidth + haloWidth + Math.max(1, Math.round(2 * u))

    // Palette
    readonly property string font: "Inter"
    readonly property color text: "#f5f6f8"
    readonly property color textDim: "#b8c0d0"
    readonly property color textSoft: "#d4d9e3"
    readonly property color surface: Qt.rgba(1, 1, 1, 0.08)
    readonly property color surfaceFocus: Qt.rgba(1, 1, 1, 0.18)
    readonly property color ring: "#ffffff"
    readonly property color ringHalo: "#09090b"
    readonly property color moveAccent: "#7aa2ff"
    readonly property color moveInk: "#0b0d12"
    readonly property color pillBg: Qt.rgba(11 / 255, 13 / 255, 18 / 255, 0.90)
    readonly property color pillBorder: Qt.rgba(1, 1, 1, 0.24)
    readonly property color gutterBg: Qt.rgba(18 / 255, 22 / 255, 32 / 255, 0.82)
    readonly property color gutterBorder: Qt.rgba(1, 1, 1, 0.28)
    readonly property int duration: 140         // focus movement: crisp response
    readonly property int pressDuration: 70     // subtle press confirmation

    // WCAG 2.1 contrast helpers (keeps Moment "Playing" pills >= 4.5:1 on every app glow colour)
    function _chan(v) { return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }
    function luminance(c) {
        const col = Qt.color(c);
        return 0.2126 * _chan(col.r) + 0.7152 * _chan(col.g) + 0.0722 * _chan(col.b);
    }
    function contrast(a, b) {
        const la = luminance(a), lb = luminance(b);
        return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
    }
    function inkFor(bg) {
        return contrast(bg, "#0b0d12") >= contrast(bg, "#ffffff") ? "#0b0d12" : "#ffffff";
    }
    function pillColor(tint) {
        let c = Qt.color(tint || moveAccent);
        if (contrast(c, inkFor(c)) >= 4.5) return c;
        // Nudge luminance away from the 0.18 midpoint until WCAG AA >= 4.5:1 holds
        const goLight = luminance(c) >= 0.18;
        for (let i = 0; i < 6 && contrast(c, inkFor(c)) < 4.5; i++)
            c = goLight ? Qt.lighter(c, 1.12) : Qt.darker(c, 1.12);
        return c;
    }
}
