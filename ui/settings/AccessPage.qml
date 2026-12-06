// Remote access: Tailscale (sign in with a QR code), SSH (keys only), the phone page.
import QtQuick

SettingsPage {
    id: p
    title: "Remote access"
    property var ts: ({})
    property var ssh: ({keys: []})
    property var phone: ({})
    property var sshRecv: null
    property string sshOfferId: ""
    property bool importingGithub: false
    function refresh() {
        T.call("tailscale.status", {}, r => p.ts = r);
        T.call("ssh.status", {}, r => p.ssh = r);
        T.call("phone.pairing", {}, r => p.phone = r);
    }
    function stopReceive() {
        const cur = p.sshRecv;
        p.sshRecv = null;
        p.sshOfferId = "";
        if (cur && cur.session) T.call("ssh.receive_stop", {session: cur.session}, () => {}, () => {});
    }
    function showWaiting(r, errText) {
        const fallback = r.fallback_url ? "Also at " + r.fallback_url : "";
        const cmd = r.command.length > 96 ? "curl --data-binary @$HOME/.ssh/id_mldsa44_ed25519.pub \\\n  " + r.url : r.command;
        T.richDialog({
            title: "Add an SSH key",
            text: "Open this address on your computer, or run the command below.",
            url: r.url,
            code: cmd,
            extra: fallback,
            busy: true,
            status: errText || "Waiting for a key…",
            statusTone: errText ? "bad" : "",
            cardWidth: 1380,
            cardMinHeight: 520,
            buttons: ["Cancel"],
            done: () => p.stopReceive(),
            onCancel: () => p.stopReceive()
        });
    }
    function showOffer(d) {
        const sid = p.sshRecv ? p.sshRecv.session : d.session;
        p.sshOfferId = d.offer_id;
        const decide = accept => {
            p.sshRecv = null;
            p.sshOfferId = "";
            T.call("ssh.receive_decide", {accept: accept, session: sid, offer_id: d.offer_id}, rr => {
                p.ssh = rr;
                T.toast(rr.note);
            });
        };
        T.richDialog({
            title: d.comment ? "Add " + d.comment + "?" : "Add this SSH key?",
            text: "Post-quantum key (ssh-mldsa44-ed25519)",
            textDim: true,
            code: d.fingerprint,
            extra: d.will_disable_older ? "Adding this turns older SSH keys off." : "",
            extraTone: d.will_disable_older ? "warn" : "",
            cardWidth: 1380,
            cardMinHeight: 520,
            buttons: ["Turn down", "Add key"],
            current: 1,
            done: i => decide(i === 1),
            onCancel: () => decide(false)
        });
    }
    function openAddKey() {
        T.call("ssh.receive_start", {}, r => {
            p.sshRecv = r;
            p.sshOfferId = "";
            p.showWaiting(r, "");
        });
    }
    function importGithub() {
        if (p.importingGithub) return;
        T.askText("GitHub username (reads couchbox.keys gist)", T.settings["ssh.github_user"] || "", false, u => {
            const name = u.trim();
            if (!name) return;
            p.importingGithub = true;
            T.call("ssh.import_github", {user: name}, rr => {
                p.importingGithub = false;
                p.ssh = rr;
                const s = Object.assign({}, T.settings);
                s["ssh.github_user"] = name.replace(/^@/, "");
                T.settings = s; T.rev++;
                T.toast(rr.note);
            }, err => {
                p.importingGithub = false;
                T.toast(err);
            });
        });
    }
    Component.onCompleted: refresh()
    Component.onDestruction: stopReceive()
    Connections {
        target: T
        function onEvent(topic, d) {
            if (topic === "tailscale.login") T.message("Sign in to Tailscale", "Scan this with your phone and sign in. The box joins your tailnet as " + T.settings["network.hostname"] + ".", backend.qr(d.url), d.url);
            if (topic === "tailscale.changed") { T.closeMessage(); p.refresh(); }
            if (topic === "ssh.key_offer" && p.sshRecv && d.session === p.sshRecv.session) p.showOffer(d);
            if (topic === "ssh.key_error" && p.sshRecv && d.session === p.sshRecv.session && !p.sshOfferId) p.showWaiting(p.sshRecv, d.message);
            if (topic === "ssh.key_closed" && p.sshRecv && d.session === p.sshRecv.session) {
                p.sshRecv = null;
                p.sshOfferId = "";
                T.closeMessage();
                T.toast("Stopped waiting for a key.");
            }
        }
    }
    function signIn() {
        T.toast("Starting Tailscale…");
        T.call("tailscale.up", {}, r => {
            p.ts = r;
            if (r.login_url) T.message("Sign in to Tailscale", "Scan this with your phone and sign in.", backend.qr(r.login_url), r.login_url);
            else if (r.state === "Running") T.toast("Connected to " + r.tailnet + ".");
        });
    }
    rows: {
        T.rev;
        const s = T.settings;
        const running = ts.state === "Running";
        const r = [T.section("Tailscale"),
            T.info(running ? "Connected" : s["tailscale.enabled"] ? (ts.state || "Starting") : "Off",
                   running ? ts.name : "", {tone: running ? "good" : "",
                   help: "Reach this box (and the phone page, over HTTPS) from your devices anywhere, with Tailscale."})];
        if (!running) {
            r.push(T.action("Sign in with a QR code", signIn));
            r.push(T.action("Sign in with an auth key", () => T.askText("Tailscale auth key", "", true,
                k => T.call("tailscale.up", {auth_key: k}, rr => { p.ts = rr; T.toast("Connected."); }))));
        } else {
            r.push(T.row("tailscale.serve_phone_page"));
            r.push(T.action("Turn Tailscale off", () => T.call("tailscale.down", {}, rr => p.ts = rr)));
            r.push(T.action("Sign out of Tailscale", () => T.confirm("Sign out of Tailscale?", "Sign in again to reconnect.", "Sign out",
                () => T.call("tailscale.down", {logout: true}, rr => p.ts = rr)), {danger: true}));
        }
        r.push(T.row("tailscale.tags"));
        r.push(T.section("Phone remote and typing"));
        r.push(T.row("phone.enabled"));
        if (s["phone.enabled"] && phone.url) {
            r.push({kind: "qr", label: "", qr: backend.qr(phone.url)});
            r.push(T.info("Scan it with your phone's camera", phone.base || ""));
            if (phone.code) r.push(T.info("Or open the page and type this code", phone.code, {help: "For a home-screen app on an iPhone, which can't scan"}));
            r.push(T.action("New pairing code", () => T.confirm("Make a new pairing code?", "Phones paired before need to scan the new code.", "New code",
                () => T.call("phone.rotate", {}, rr => p.phone = rr))));
        }
        r.push(T.section("SSH"));
        r.push(T.row("ssh.enabled", {help: "Log in as admin@" + s["network.hostname"] + ".local with a post-quantum key from OpenSSH 10.6 or later (never a password)."}));
        const n = ssh.keys.length - (ssh.older_off || 0);
        r.push(T.info("Keys", (n ? n + " key" + (n > 1 ? "s" : "") : "None")
            + (ssh.older_off ? " · " + ssh.older_off + " older off" : "")));
        r.push(T.action("Add a key", openAddKey, {
            help: s["phone.enabled"] ? "Send a key from your computer's browser or terminal, then confirm here."
                                     : "Needs Phone remote and typing turned on above."}));
        r.push(T.action("Add keys from GitHub", importGithub, {
            key: "action:ssh-github",
            busy: p.importingGithub,
            value: p.importingGithub ? "Checking…" : (s["ssh.github_user"] || ""),
            help: "Reads couchbox.keys from that user's public GitHub gists."}));
        if (ssh.keys.length)
            r.push(T.action("Remove all keys", () => T.confirm("Remove every SSH key?", "Nobody can log in until you add one again.", "Remove",
                () => T.call("ssh.remove_keys", {}, rr => p.ssh = rr)), {danger: true}));
        return r;
    }
}
