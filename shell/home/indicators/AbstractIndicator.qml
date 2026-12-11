// couchbox: the round system buttons at the top of the home screen. Replaces Bigscreen's
// AbstractIndicator.qml (6.7.5): static size (never expands on focus), high-contrast dual
// focus ring, clamped 10-foot legible label pill, and explicit Return/Enter/Select handling.
// Based on Bigscreen's AbstractIndicator.qml:
// SPDX-FileCopyrightText: 2019 Aditya Mehra <aix.m@outlook.com>
// SPDX-FileCopyrightText: 2019 Marco Martin <mart@kde.org>
// SPDX-License-Identifier: GPL-2.0-or-later

import QtQuick
import QtQuick.Layouts
import org.kde.plasma.components as PlasmaComponents
import org.kde.bigscreen as Bigscreen
import org.kde.kirigami as Kirigami

import "../couchbox" as Couch

PlasmaComponents.ToolButton {
    id: button

    Kirigami.Theme.inherit: false
    Kirigami.Theme.colorSet: Kirigami.Theme.Complementary

    readonly property int btnSize: Math.max(32, Math.round(54 * Couch.Style.tu))
    implicitWidth: btnSize
    implicitHeight: btnSize
    Layout.preferredWidth: btnSize
    Layout.preferredHeight: btnSize
    padding: Math.round(btnSize * 0.24)
    z: activeFocus ? 2 : 0

    background: Item {
        // Dual-contrast focus ring (dark isolation gap + crisp white outer ring) — static 1.0x size
        Rectangle {
            anchors.fill: parent
            anchors.margins: -(Couch.Style.haloWidth + Couch.Style.ringWidth - 1)
            radius: width / 2
            color: "transparent"
            border.color: Couch.Style.ring
            border.width: Math.max(2, Math.round(3 * Couch.Style.u))
            opacity: button.activeFocus ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Couch.Style.duration } }
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: -Couch.Style.haloWidth
            radius: width / 2
            color: "transparent"
            border.color: Couch.Style.ringHalo
            border.width: Couch.Style.haloWidth
            opacity: button.activeFocus ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Couch.Style.duration } }
        }
        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: button.activeFocus ? "#ffffff" : (button.hovered ? Couch.Style.surfaceFocus : Couch.Style.surface)
            border.color: button.activeFocus ? "transparent" : Qt.rgba(1, 1, 1, 0.16)
            border.width: 1
            Behavior on color { ColorAnimation { duration: Couch.Style.duration } }
        }
    }

    contentItem: Kirigami.Icon {
        source: button.icon.name
        isMask: true
        color: button.activeFocus ? "#0b0d12" : Qt.rgba(0.96, 0.965, 0.97, 0.88)
    }

    // Focused label pill: 10-foot legible, high contrast, clamped inside indicator row's right bound
    Rectangle {
        id: labelPill
        readonly property real padX: Math.round(12 * Couch.Style.u)
        readonly property real padY: Math.round(5 * Couch.Style.u)
        readonly property real idealX: (button.width - width) / 2
        readonly property real maxRight: button.parent ? (button.parent.width - button.x) : button.width
        x: Math.min(idealX, maxRight - width)
        y: button.height + Couch.Style.haloWidth + Couch.Style.ringWidth + Math.round(6 * Couch.Style.u)
        width: labelText.implicitWidth + padX * 2
        height: labelText.implicitHeight + padY * 2
        radius: Math.round(9 * Couch.Style.u)
        color: Couch.Style.pillBg
        border.color: Couch.Style.pillBorder
        border.width: 1
        visible: opacity > 0.01 && button.text.length > 0
        opacity: button.activeFocus ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Couch.Style.duration } }

        Text {
            id: labelText
            anchors.centerIn: parent
            text: button.text
            color: Couch.Style.text
            font.family: Couch.Style.font
            font.pixelSize: Couch.Style.tMeta
            font.weight: Font.DemiBold
        }
    }

    function isOk(key) {
        return key === Qt.Key_Return || key === Qt.Key_Enter || key === Qt.Key_Select;
    }

    onClicked: {
        Bigscreen.NavigationSoundEffects.playClickedSound();
    }

    Keys.onPressed: (event) => {
        if (isOk(event.key)) {
            event.accepted = true;
            if (!event.isAutoRepeat) button.clicked();
            return;
        }
        switch (event.key) {
        case Qt.Key_Right:
        case Qt.Key_Left:
        case Qt.Key_Tab:
        case Qt.Key_Backtab:
            Bigscreen.NavigationSoundEffects.playMovingSound();
            break;
        default:
            break;
        }
    }
    // Consume OK release so QtQuick.Templates.ToolButton does not double-fire on Key_Select release
    Keys.onReleased: (event) => {
        if (isOk(event.key)) event.accepted = true;
    }
}
