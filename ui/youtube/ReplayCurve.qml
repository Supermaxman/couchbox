// How much each part of the video is replayed, as a curve standing on the player's bar (YouTube's TV
// app's: grey, over the bar while its marker is up, cut where the chapters are).
import QtQuick
import QtQuick.Shapes

Shape {
    id: curve
    property var parts: []                     // 0 to 1, for equal parts of the video (youtube.most_replayed())
    property var cuts: [{a: 0, b: 1}]          // the chapters, as fractions of the bar
    property real gap: 5 * Y.u                 // between two of them
    preferredRendererType: Shape.CurveRenderer
    function level(f) {                        // a smooth line through the parts' middles (Catmull-Rom)
        const n = parts.length, at = Math.max(0, Math.min(n - 1, f * n - 0.5)), i = Math.floor(at), t = at - i;
        const p = k => parts[Math.max(0, Math.min(n - 1, i + k))], a = p(-1), b = p(0), c = p(1), d = p(2);
        return Math.max(0, Math.min(1, b + t / 2 * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a)))));
    }
    readonly property string outline: {
        if (parts.length < 2 || !(width > 0)) return "";
        const base = 8 * Y.u, step = 4 * Y.u, out = [];   // (never flat on the bar: YouTube's keeps a low edge)
        const y = x => (height - base - level(x / width) * (height - base)).toFixed(1);
        for (let i = 0; i < cuts.length; i++) {
            const from = cuts[i].a * width, to = Math.max(from + 1, cuts[i].b * width - (i < cuts.length - 1 ? gap : 0));
            let d = "M" + from.toFixed(1) + " " + height;
            for (let x = from; x < to; x += step) d += "L" + x.toFixed(1) + " " + y(x);
            out.push(d + "L" + to.toFixed(1) + " " + y(to) + "V" + height + "Z");
        }
        return out.join("");
    }
    ShapePath {
        fillColor: "#5affffff"
        strokeColor: "transparent"
        strokeWidth: 0
        PathSvg { path: curve.outline }
    }
}
