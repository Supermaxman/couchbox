// Sign in to Immich with explicit shared-TV privacy opt-in and fail-closed read-only credentials.
// Primary path: email + password mints a named read-only "Couchbox TV (<hostname>)" API key and
// immediately logs out the temporary login session (never storing password or full token).
// Secondary path: paste a pre-created read-only API key (auto-selected for OAuth-only servers).
import QtQuick
import CouchKit

FocusScope {
    id: page
    property string email: ""
    property string password: ""
    property string apiKey: ""
    property bool useApiKey: false
    property bool passwordLogin: true
    property string problem: ""
    property string notice: ""
    property bool busy: false
    property bool probing: false
    property int idx: 0
    signal ask(string what, string current, bool secret, string field)
    signal signedIn()
    readonly property bool configured: !!I.status.configured
    readonly property int maxIdx: useApiKey ? (passwordLogin ? 2 : 1) : 3

    function checkServer() {
        if (!configured) return;
        probing = true;
        I.call("probe", {}, r => {
            probing = false;
            passwordLogin = r.passwordLogin !== false;
            if (!passwordLogin) {
                useApiKey = true;
                idx = Math.min(idx, maxIdx);
            }
            if (!r.reachable && r.error && !problem) problem = r.error;
        }, () => { probing = false; });
    }

    function submit() {
        if (busy) return;
        if (useApiKey) {
            if (!apiKey.trim()) { problem = "Enter a read-only API key first."; return; }
            busy = true; problem = ""; notice = "";
            I.call("loginApiKey", {apiKey: apiKey.trim()}, r => {
                busy = false; I.status = r; apiKey = ""; page.signedIn();
            }, e => { busy = false; problem = e; });
        } else {
            if (!email.trim() || !password) { problem = "Enter your email and password first."; return; }
            busy = true; problem = ""; notice = "";
            I.call("login", {email: email.trim(), password: password}, r => {
                busy = false; I.status = r; password = ""; page.signedIn();
            }, e => { busy = false; problem = e; });
        }
    }

    function toggleMode() {
        useApiKey = !useApiKey;
        idx = 0;
        problem = "";
    }

    Keys.onUpPressed: idx = Math.max(0, idx - 1)
    Keys.onDownPressed: idx = Math.min(maxIdx, idx + 1)
    Keys.onReturnPressed: press()
    Keys.onEnterPressed: press()

    function press() {
        if (!configured || busy) return;
        if (useApiKey) {
            if (idx === 0) ask("Read-only API key", "", true, "apiKey");
            else if (idx === 1) submit();
            else if (idx === 2 && passwordLogin) toggleMode();
        } else {
            if (idx === 0) ask("Email", email, false, "email");
            else if (idx === 1) ask("Password", "", true, "password");
            else if (idx === 2) submit();
            else if (idx === 3) toggleMode();
        }
    }

    Rectangle { anchors.fill: parent; color: I.bg }

    Rectangle {
        anchors.centerIn: parent
        width: 960 * I.u
        height: col.implicitHeight + 112 * I.u
        radius: 24 * I.u
        color: I.panel
        border.color: I.line; border.width: 2

        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 56 * I.u }
            spacing: 20 * I.u

            Row {
                spacing: 20 * I.u
                BrandMark { width: 64 * I.u }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Sign in to Immich"
                    color: I.text; font.family: I.font; font.pixelSize: 44 * I.u; font.weight: Font.Bold
                }
            }

            Text {
                width: parent.width; wrapMode: Text.WordWrap
                text: page.configured
                      ? I.status.url
                      : "No Immich server is set yet. Add yours in Settings → Apps → Immich server (for example https://photos.example.ts.net or http://192.168.1.20:2283), then open Immich again."
                color: page.configured ? I.dim : I.text2
                font.family: I.font; font.pixelSize: 25 * I.u
            }

            // Explicit shared-TV privacy opt-in banner (always shown before any photo loads)
            Rectangle {
                visible: page.configured
                width: parent.width
                height: privCol.implicitHeight + 34 * I.u
                radius: 14 * I.u
                color: I.amberBg
                border.color: I.amberLine; border.width: 2
                Column {
                    id: privCol
                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 22 * I.u }
                    spacing: 6 * I.u
                    Text {
                        text: "Shared living-room TV"
                        color: I.amberText; font.family: I.font; font.pixelSize: 22 * I.u; font.weight: Font.Bold
                    }
                    Text {
                        width: parent.width; wrapMode: Text.WordWrap
                        text: "Photos and videos from this account will be visible on this TV to anyone in the room until you sign out. Access is read-only — nothing can be edited or deleted."
                        color: I.text2; font.family: I.font; font.pixelSize: 20 * I.u; lineHeight: 1.25
                    }
                }
            }

            // Email + Password fields (default when passwordLogin is enabled)
            IButton {
                visible: page.configured && !page.useApiKey
                width: parent.width
                text: page.email || "Email"
                sub: page.email ? "Email" : "Account email"
                focused: page.activeFocus && !page.useApiKey && page.idx === 0
            }
            IButton {
                visible: page.configured && !page.useApiKey
                width: parent.width
                text: page.password ? "•".repeat(Math.min(24, page.password.length)) : "Password"
                sub: page.password ? "Password" : "Account password"
                focused: page.activeFocus && !page.useApiKey && page.idx === 1
            }

            // API key field (OAuth-only servers or manual read-only key)
            IButton {
                visible: page.configured && page.useApiKey
                width: parent.width
                text: page.apiKey ? "•".repeat(Math.min(28, page.apiKey.length)) : "Read-only API key"
                sub: "Scopes: asset.read, timeline.read, asset.view, memory.read, user.read"
                focused: page.activeFocus && page.useApiKey && page.idx === 0
            }

            // Primary submit button (with inline Spinner while busy)
            Rectangle {
                visible: page.configured
                width: parent.width; height: 74 * I.u; radius: 12 * I.u
                readonly property bool cur: page.activeFocus && ((page.useApiKey && page.idx === 1) || (!page.useApiKey && page.idx === 2))
                color: cur ? I.accent : I.accentDark
                border.color: cur ? "#ffffff" : "transparent"; border.width: 3 * I.u
                Row {
                    anchors.centerIn: parent
                    spacing: 14 * I.u
                    Spinner { visible: page.busy; width: 28 * I.u; height: width; color: "#ffffff" }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: page.busy ? "Signing in…" : (page.useApiKey ? "Connect (read-only)" : "Sign in (read-only)")
                        color: I.text; font.family: I.font; font.pixelSize: 27 * I.u; font.weight: Font.Bold
                    }
                }
            }

            // Mode switch button
            Rectangle {
                visible: page.configured && (!page.useApiKey || page.passwordLogin)
                width: parent.width; height: 64 * I.u; radius: 12 * I.u
                readonly property bool cur: page.activeFocus && ((page.useApiKey && page.idx === 2) || (!page.useApiKey && page.idx === 3))
                color: cur ? I.panel2 : I.bg
                border.color: cur ? I.focus : I.line; border.width: (cur ? 3 : 1) * I.u
                Text {
                    anchors.centerIn: parent
                    text: page.useApiKey ? "Sign in with email and password" : "Use an API key instead  (for OAuth-only servers)"
                    color: parent.cur ? I.text : I.text2
                    font.family: I.font; font.pixelSize: 22 * I.u; font.weight: Font.Medium
                }
            }

            // Fixed-height footer area: note, sign-out revocation hint, or error (never shifts card height)
            Item {
                visible: page.configured || !!page.problem || !!page.notice
                width: parent.width
                height: 62 * I.u
                Text {
                    visible: page.configured && !page.problem && !page.notice
                    width: parent.width; wrapMode: Text.WordWrap
                    text: page.useApiKey
                          ? "Create a read-only key in Immich → Account Settings → API Keys and paste it from the phone page."
                          : "Creates a read-only “" + (I.status.keyName || "Couchbox TV") + "” key, ends the login session, and forgets your password."
                    color: I.faint; font.family: I.font; font.pixelSize: 19 * I.u; lineHeight: 1.25
                }
                Text {
                    visible: !page.problem && !!page.notice
                    width: parent.width; wrapMode: Text.WordWrap
                    text: page.notice
                    color: I.dim; font.family: I.font; font.pixelSize: 19 * I.u; lineHeight: 1.25
                }
                Text {
                    visible: !!page.problem
                    width: parent.width; wrapMode: Text.WordWrap
                    text: page.problem
                    color: I.alert; font.family: I.font; font.pixelSize: 20 * I.u; lineHeight: 1.25
                }
            }
        }
    }
}
