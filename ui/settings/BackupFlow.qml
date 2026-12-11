// TV-initiated, single-phone-authorized settings backup and restore flow.
// Uses Settings' shared Dialog (T.richDialog) with steady dimensions across waiting,
// phone-connected, and restore-confirmation states.
import QtQuick

Item {
    id: flow
    visible: false

    property var session: null
    property string connectedDevice: ""
    property string offerId: ""

    function stop() {
        const cur = flow.session;
        flow.session = null;
        flow.connectedDevice = "";
        flow.offerId = "";
        if (cur && cur.session) T.call("settings.backup_stop", {session: cur.session}, () => {}, () => {});
    }

    function open() {
        T.call("settings.backup_start", {}, r => {
            flow.session = r;
            flow.connectedDevice = "";
            flow.offerId = "";
            flow.showWaiting(r, "");
        });
    }

    function showWaiting(r, errText) {
        const fallback = r.fallback_url ? "Also at " + r.fallback_url : "";
        T.richDialog({
            title: "Back up or restore settings",
            text: "Scan with your phone, or open this address in a browser.",
            qr: backend.qr(r.qr_url),
            url: r.url,
            code: r.code ? "Code  " + r.code : "",
            extra: fallback,
            busy: true,
            status: errText || "Waiting for your phone or browser…",
            statusTone: errText ? "bad" : "",
            cardWidth: 1380,
            cardMinHeight: 540,
            buttons: ["Close"],
            done: () => flow.stop(),
            onCancel: () => flow.stop()
        });
    }

    function showConnected(device, errText) {
        const who = device || "Phone or browser";
        T.richDialog({
            title: "Back up or restore settings",
            text: who + " connected. Download a backup or choose a file to restore on that device.",
            extra: "Secrets, device identity, and access controls stay on this box.",
            busy: true,
            status: errText || "Waiting for backup or restore…",
            statusTone: errText ? "bad" : "good",
            cardWidth: 1380,
            cardMinHeight: 540,
            buttons: ["Done"],
            done: () => flow.stop(),
            onCancel: () => flow.stop()
        });
    }

    function showOffer(d) {
        const sid = flow.session ? flow.session.session : d.session;
        flow.offerId = d.offer_id || "";
        const decide = accept => {
            flow.session = null;
            flow.connectedDevice = "";
            flow.offerId = "";
            T.call("settings.backup_decide", {accept: accept, session: sid, offer_id: d.offer_id}, rr => {
                const parts = [];
                if (rr.message) parts.push(rr.message);
                for (const n of rr.notes || []) if (n && parts.indexOf(n) < 0) parts.push(n);
                if (parts.length) T.toast(parts.join(" "));
            });
        };
        const n = d.change_count || 0;
        const warnText = (d.warnings || []).join(" ");
        T.richDialog({
            title: "Restore " + n + " setting" + (n === 1 ? "" : "s") + "?",
            text: (d.summary || "") + " · Secrets and device settings stay as they are.",
            textDim: true,
            code: (d.lines || []).join("\n"),
            extra: warnText,
            extraTone: warnText ? "warn" : "",
            cardWidth: 1380,
            cardMinHeight: 540,
            buttons: ["Cancel", "Restore"],
            current: 1,
            done: i => decide(i === 1),
            onCancel: () => decide(false)
        });
    }

    Component.onDestruction: stop()

    Connections {
        target: T
        function onEvent(topic, d) {
            if (!flow.session || !d || d.session !== flow.session.session) return;
            if (topic === "settings.backup_claimed") {
                flow.connectedDevice = d.device || "Phone or browser";
                if (!flow.offerId) flow.showConnected(flow.connectedDevice, "");
            } else if (topic === "settings.backup_offer") {
                flow.showOffer(d);
            } else if (topic === "settings.backup_error" && !flow.offerId) {
                if (flow.connectedDevice) flow.showConnected(flow.connectedDevice, d.message || "");
                else flow.showWaiting(flow.session, d.message || "");
            } else if (topic === "settings.backup_closed") {
                flow.session = null;
                flow.connectedDevice = "";
                flow.offerId = "";
                T.closeMessage();
                T.toast("Backup session closed.");
            }
        }
    }
}
