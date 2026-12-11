// Preview a size over the full video; only OK saves it.
import QtQuick

Rectangle {
    id: picker
    objectName: "captionSizePicker"
    required property bool open
    required property string status
    readonly property var sizes: Y.captionChoiceList("size")
    readonly property string savedSize: String(Y.captionStyle().size)
    property int index: 0
    readonly property string previewSize: sizes[index][0]
    property bool saving: false
    signal closed()

    function selectSaved() {
        index = Math.max(0, sizes.findIndex(s => s[0] === savedSize));
    }
    function apply() {
        if (saving) return;
        if (previewSize === savedSize) { closed(); return; }
        saving = true;
        Y.setting("caption_style.size", previewSize, "", ok => {
            if (!picker) return;
            picker.saving = false;
            if (ok && picker.open) picker.closed();
        });
    }

    Keys.onLeftPressed: if (!saving) index = Math.max(0, index - 1)
    Keys.onRightPressed: if (!saving) index = Math.min(sizes.length - 1, index + 1)
    Keys.onUpPressed: {}
    Keys.onDownPressed: {}
    Keys.onReturnPressed: e => { if (!e.isAutoRepeat) apply(); }
    Keys.onEnterPressed: e => { if (!e.isAutoRepeat) apply(); }
    Accessible.role: Accessible.List
    Accessible.name: "Caption size, " + sizes[index][1]

    width: 884 * Y.u; height: 184 * Y.u
    radius: 26 * Y.u; color: "#171717"
    visible: open || opacity > 0
    opacity: open ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: picker.open ? Y.tMenu : Y.tOut; easing.type: Easing.OutCubic } }

    Text {
        id: title
        x: 30 * Y.u; y: 22 * Y.u
        text: "Caption size"
        color: Y.text; font.family: Y.font; font.pixelSize: 36 * Y.u; font.weight: Font.DemiBold
    }
    Text {
        anchors { right: parent.right; rightMargin: 30 * Y.u; verticalCenter: title.verticalCenter }
        text: picker.status
        color: Y.dim; font.family: Y.font; font.pixelSize: 26 * Y.u
    }
    Row {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 26 * Y.u }
        spacing: 8 * Y.u
        Repeater {
            model: picker.sizes
            Rectangle {
                id: choice
                required property var modelData
                required property int index
                readonly property bool selected: index === picker.index
                width: 132 * Y.u; height: 72 * Y.u; radius: height / 2
                color: selected ? Y.text : "#303030"
                Behavior on color { ColorAnimation { duration: Y.tFocus } }
                Text {
                    anchors.centerIn: parent
                    text: choice.modelData[1]
                    color: choice.selected ? Y.ink : Y.text
                    font.family: Y.font; font.pixelSize: 30 * Y.u; font.weight: Font.DemiBold
                }
                Icon {
                    visible: choice.modelData[0] === picker.savedSize
                    anchors { right: parent.right; rightMargin: 5 * Y.u; verticalCenter: parent.verticalCenter }
                    name: "check"; size: 22 * Y.u; weight: 2.4
                    color: choice.selected ? Y.ink : Y.text
                }
            }
        }
    }
}
