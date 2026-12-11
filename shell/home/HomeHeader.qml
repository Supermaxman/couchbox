// Couchbox: top of the TV home screen. Replaces Bigscreen's HomeHeader.qml (6.7.5): bounded
// three-column header with clock/date on the left, elided weather in the centre, and
// Settings / Sound / Wi-Fi / Power inside a FocusScope on the right (remembers the last
// focused control, and Back/Escape/Down step cleanly back to the app row).
// Based on Bigscreen's HomeHeader.qml:
// SPDX-FileCopyrightText: 2015 Marco Martin <mart@kde.org>
// SPDX-FileCopyrightText: 2019 Aditya Mehra <aix.m@outlook.com>
// SPDX-FileCopyrightText: 2025 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: GPL-2.0-or-later

import QtQuick
import QtQuick.Layouts

import org.kde.plasma.clock
import org.kde.bigscreen as Bigscreen

import "indicators" as Indicators
import "couchbox" as Couch

FocusScope {
    id: root

    property Item navigationDown

    implicitHeight: Math.max(clockCol.implicitHeight, indicatorColHeight)
    readonly property real indicatorColHeight: indicatorRow.implicitHeight + Math.round(14 * Couch.Style.u) + Math.round(36 * Couch.Style.tu)

    function leaveToHome() {
        if (!navigationDown) return;
        Bigscreen.NavigationSoundEffects.playMovingSound();
        navigationDown.forceActiveFocus();
    }

    Keys.onDownPressed: (event) => { leaveToHome(); event.accepted = true; }
    Keys.onEscapePressed: (event) => { leaveToHome(); event.accepted = true; }
    Keys.onBackPressed: (event) => { leaveToHome(); event.accepted = true; }

    Clock {
        id: clock
        trackSeconds: false
    }

    RowLayout {
        id: bar
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: Math.round(24 * Couch.Style.u)

        ColumnLayout {
            id: clockCol
            Layout.alignment: Qt.AlignTop | Qt.AlignLeft
            Layout.maximumWidth: Math.round(bar.width * 0.34)
            spacing: Math.max(2, Math.round(3 * Couch.Style.u))

            Row {
                spacing: Math.round(8 * Couch.Style.u)
                Text {
                    id: time
                    // "h" is 12-hour only when the same format has AP
                    text: Couch.HomeData.clock24 ? Qt.formatTime(clock.dateTime, "HH:mm") : Qt.formatTime(clock.dateTime, "h:mm AP").split(" ")[0]
                    color: Couch.Style.text
                    font.family: Couch.Style.font
                    font.pixelSize: Couch.Style.tClock
                    font.weight: Font.Light
                    font.letterSpacing: -1
                }
                Text {
                    anchors.baseline: time.baseline
                    visible: !Couch.HomeData.clock24
                    text: Qt.formatTime(clock.dateTime, "AP")
                    color: Couch.Style.textDim
                    font.family: Couch.Style.font
                    font.pixelSize: Couch.Style.tBody
                    font.weight: Font.Medium
                }
            }
            Text {
                Layout.fillWidth: true
                text: Qt.formatDate(clock.dateTime, "dddd, MMMM d")
                elide: Text.ElideRight
                color: Couch.Style.textDim
                font.family: Couch.Style.font
                font.pixelSize: Couch.Style.tBody
                font.weight: Font.Medium
            }
        }

        // Weather sits inside the centre flex track and elides before touching clock or buttons
        Item {
            id: weatherSlot
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.alignment: Qt.AlignVCenter
            implicitHeight: weather.visible ? weather.implicitHeight : 0

            Couch.Weather {
                id: weather
                anchors.centerIn: parent
                maxWidth: weatherSlot.width
                place: Couch.HomeData.weather
            }
        }

        RowLayout {
            id: indicatorRow
            Layout.alignment: Qt.AlignTop | Qt.AlignRight
            Layout.topMargin: Math.round(10 * Couch.Style.u)
            spacing: Math.max(8, Math.round(16 * Couch.Style.u))

            Indicators.Settings {
                id: settingsIndicator
                focus: true
                KeyNavigation.right: volumeIndicator
                KeyNavigation.tab: volumeIndicator
            }
            Indicators.Volume {
                id: volumeIndicator
                KeyNavigation.left: settingsIndicator
                KeyNavigation.backtab: settingsIndicator
                KeyNavigation.right: wifiIndicator
                KeyNavigation.tab: wifiIndicator
            }
            Indicators.Wifi {
                id: wifiIndicator
                KeyNavigation.left: volumeIndicator
                KeyNavigation.backtab: volumeIndicator
                KeyNavigation.right: shutdownIndicator
                KeyNavigation.tab: shutdownIndicator
            }
            Indicators.Shutdown {
                id: shutdownIndicator
                KeyNavigation.left: wifiIndicator
                KeyNavigation.backtab: wifiIndicator
            }
        }
    }
}
