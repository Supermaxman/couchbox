// Original Couchbox geometric gallery mark (layered scenic frame — not Immich's trademark logo).
import QtQuick

Rectangle {
    id: mark
    width: 54 * I.u
    height: width
    radius: Math.round(width * 0.26)
    color: I.accent

    Canvas {
        anchors.fill: parent
        onPaint: {
            const ctx = getContext("2d");
            const s = width;
            ctx.reset();
            const pad = s * 0.20;
            const x0 = pad, y0 = pad + s * 0.04;
            const fw = s - 2 * pad, fh = s - 2 * pad - s * 0.08;
            const r = Math.max(3, s * 0.09);
            ctx.fillStyle = "#ffffff";
            ctx.beginPath();
            ctx.roundedRect(x0, y0, fw, fh, r, r);
            ctx.fill();
            // Mountain ridge silhouette
            ctx.fillStyle = "#4285f4";
            ctx.beginPath();
            ctx.moveTo(x0 + fw * 0.10, y0 + fh * 0.86);
            ctx.lineTo(x0 + fw * 0.40, y0 + fh * 0.34);
            ctx.lineTo(x0 + fw * 0.62, y0 + fh * 0.72);
            ctx.lineTo(x0 + fw * 0.76, y0 + fh * 0.48);
            ctx.lineTo(x0 + fw * 0.90, y0 + fh * 0.86);
            ctx.closePath();
            ctx.fill();
            // Sun disc
            ctx.fillStyle = "#facc15";
            ctx.beginPath();
            ctx.arc(x0 + fw * 0.72, y0 + fh * 0.28, Math.max(2, s * 0.065), 0, Math.PI * 2);
            ctx.fill();
        }
        onWidthChanged: requestPaint()
    }
}
