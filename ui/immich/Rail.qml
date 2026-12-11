// Option A left sidebar rail: Immich mark, Memories, Recent, Sign out, Read-only badge, account.
// Up/Down move, OK chooses, Right returns to the active page, Back closes the app.
import QtQuick

FocusScope {
    id: rail
    property int section: 0                      // 0 memories, 1 recent
    property int memoryCount: 0
    readonly property var entries: [
        {kind: "memories", label: "Memories", icon: "memories", count: memoryCount},
        {kind: "recent", label: "Recent", icon: "recent", count: 0},
        {kind: "signout", label: "Sign out", icon: "signout", count: 0}
    ]
    property int idx: 0
    signal chosen(var entry)
    signal toPage()

    function sync() { idx = section === 1 ? 1 : 0; }
    onActiveFocusChanged: if (activeFocus) sync()
    Keys.onUpPressed: idx = Math.max(0, idx - 1)
    Keys.onDownPressed: idx = Math.min(entries.length - 1, idx + 1)
    Keys.onRightPressed: toPage()
    Keys.onReturnPressed: chosen(entries[idx])
    Keys.onEnterPressed: chosen(entries[idx])

    Rectangle { anchors.fill: parent; color: I.side }
    Rectangle { anchors { right: parent.right; top: parent.top; bottom: parent.bottom } width: 1; color: I.line }

    Row {
        id: brand
        x: 40 * I.u; y: 48 * I.u
        spacing: 16 * I.u
        BrandMark { width: 54 * I.u }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: "Immich"
            color: I.text; font.family: I.font; font.pixelSize: 38 * I.u; font.weight: Font.Bold
        }
    }

    Column {
        anchors { left: parent.left; right: parent.right; top: brand.bottom; topMargin: 46 * I.u; leftMargin: 20 * I.u; rightMargin: 20 * I.u }
        spacing: 8 * I.u
        Text {
            leftPadding: 22 * I.u; bottomPadding: 6 * I.u
            text: "LIBRARY"
            color: I.faint; font.family: I.font; font.pixelSize: 19 * I.u; font.weight: Font.Bold; font.letterSpacing: 2 * I.u
        }
        Repeater {
            model: rail.entries
            delegate: Column {
                id: entryCol
                required property var modelData
                required property int index
                width: parent.width
                spacing: 8 * I.u
                Item {
                    visible: entryCol.modelData.kind === "signout"
                    width: parent.width; height: 42 * I.u
                    Rectangle {
                        anchors { left: parent.left; right: parent.right; leftMargin: 12 * I.u; rightMargin: 12 * I.u; verticalCenter: parent.verticalCenter }
                        height: 1; color: I.line
                    }
                }
                Rectangle {
                    readonly property bool sel: (entryCol.modelData.kind === "memories" && rail.section === 0)
                                                || (entryCol.modelData.kind === "recent" && rail.section === 1)
                    readonly property bool cur: rail.activeFocus && rail.idx === entryCol.index
                    width: parent.width; height: 68 * I.u; radius: 12 * I.u
                    color: cur ? I.panel2 : sel ? I.panel : "transparent"
                    border.color: cur ? I.focus : "transparent"; border.width: 3 * I.u
                    Rectangle {
                        visible: parent.sel
                        x: 0; anchors.verticalCenter: parent.verticalCenter
                        width: 5 * I.u; height: 34 * I.u; radius: 3 * I.u; color: I.accent
                    }
                    Image {
                        id: entryIcon
                        x: 22 * I.u; anchors.verticalCenter: parent.verticalCenter
                        width: 26 * I.u; height: width; sourceSize: I.sz(width, height)
                        source: I.icon(entryCol.modelData.icon)
                        opacity: parent.sel || parent.cur ? 1 : 0.65
                    }
                    Text {
                        anchors { left: entryIcon.right; leftMargin: 16 * I.u; right: badge.left; rightMargin: 10 * I.u; verticalCenter: parent.verticalCenter }
                        text: entryCol.modelData.label
                        color: parent.sel || parent.cur ? I.text : entryCol.modelData.kind === "signout" ? I.faint : I.text2
                        font.family: I.font; font.pixelSize: 27 * I.u; font.weight: parent.sel ? Font.DemiBold : Font.Normal
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        id: badge
                        visible: entryCol.modelData.count > 0
                        anchors { right: parent.right; rightMargin: 16 * I.u; verticalCenter: parent.verticalCenter }
                        width: Math.max(height, badgeText.implicitWidth + 18 * I.u); height: 34 * I.u; radius: height / 2
                        color: parent.cur ? "#3f3f46" : I.panel2
                        Text {
                            id: badgeText; anchors.centerIn: parent
                            text: entryCol.modelData.count
                            color: I.dim; font.family: I.font; font.pixelSize: 19 * I.u; font.weight: Font.DemiBold
                        }
                    }
                }
            }
        }
    }

    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 36 * I.u; rightMargin: 24 * I.u; bottomMargin: 38 * I.u }
        spacing: 14 * I.u
        Rectangle {
            width: roText.implicitWidth + 28 * I.u; height: roText.implicitHeight + 14 * I.u; radius: height / 2
            color: I.greenBg; border.color: I.greenLine; border.width: 1
            Text {
                id: roText; anchors.centerIn: parent
                text: "Read-only access"
                color: I.greenText; font.family: I.font; font.pixelSize: 18 * I.u; font.weight: Font.DemiBold
            }
        }
        Text {
            width: parent.width
            text: I.status.user ? "Signed in as " + I.status.user : ""
            color: I.faint; font.family: I.font; font.pixelSize: 21 * I.u; elide: Text.ElideRight
        }
    }
}
