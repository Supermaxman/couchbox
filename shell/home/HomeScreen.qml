// couchbox: the TV home screen. Replaces Bigscreen's HomeScreen.qml (6.7.5): a clock, weather,
// and system buttons at the top, a six-tile app row in the order of /etc/couchbox/home.tsv,
// and Continue watching underneath when there's something to continue.
// Installed by couchbox-home.
// Based on Bigscreen's HomeScreen.qml:
// SPDX-FileCopyrightText: 2015 Marco Martin <mart@kde.org>
// SPDX-FileCopyrightText: 2019 Aditya Mehra <aix.m@outlook.com>
// SPDX-FileCopyrightText: 2025 Devin Lin <devin@kde.org>
// SPDX-License-Identifier: GPL-2.0-or-later

import QtQuick
import QtQuick.Window

import org.kde.plasma.plasmoid
import org.kde.bigscreen as Bigscreen

import "couchbox" as Couch

Item {
    id: root

    readonly property real margin: Math.round(width * 0.05)
    readonly property bool hasWindowFocus: root.Window.activeFocusItem !== null
    readonly property bool innerBackActive: header.activeFocus || home.handlesBack

    function handleInnerBack() {
        if (home.handleBack()) return;
        if (header.activeFocus) header.leaveToHome();
    }

    // Mount one window-level BackHandler strictly after main.qml has attached to QQuickWindow
    // so it sits on top of main.qml's BackHandler in Qt's LIFO event filter chain and toggles
    // synchronously with innerBackActive (Header, TileMenu, Move mode, Continue watching).
    property bool backHandlerMounted: false
    Timer {
        interval: 50
        running: !root.backHandlerMounted && root.Window.window !== null
        onTriggered: root.backHandlerMounted = true
    }
    Loader {
        id: innerBackLoader
        active: root.backHandlerMounted && root.Window.window !== null
        sourceComponent: QtObject {
            property var window: root.Window.window
            Bigscreen.BackHandler.enabled: root.innerBackActive
            Bigscreen.BackHandler.onActivated: root.handleInnerBack()
        }
    }

    Component.onCompleted: Couch.Style.setViewport(width, height)
    onWidthChanged: Couch.Style.setViewport(width, height)
    onHeightChanged: Couch.Style.setViewport(width, height)

    onHasWindowFocusChanged: {
        if (hasWindowFocus) {
            Qt.callLater(() => home.becameVisible());
        } else {
            // HACK (from Bigscreen): xwaylandvideobridge interferes with the shell's focus
            Plasmoid.executeCommand("pkill -f xwaylandvideobridge");
        }
    }

    // Read by main.qml: no blur or extra darkening, the wallpaper is already calm.
    readonly property bool blurBackground: false
    readonly property bool darkenBackground: false

    property real zoomScale: 1

    transform: Scale {
        origin.x: root.width / 2
        origin.y: root.height / 2
        xScale: root.zoomScale
        yScale: root.zoomScale
    }

    state: hasWindowFocus ? "focused" : "unfocused"
    states: [
        State {
            name: "focused"
            PropertyChanges { target: root; opacity: 1; zoomScale: 1 }
        },
        State {
            name: "unfocused"
            PropertyChanges { target: root; opacity: 0; zoomScale: 1.04 }
        }
    ]

    transitions: [
        Transition {
            to: "focused"
            ParallelAnimation {
                OpacityAnimator { duration: 220 }
                NumberAnimation { target: root; property: "zoomScale"; duration: 320; easing.type: Easing.OutExpo }
            }
        }
    ]

    HomeHeader {
        id: header
        anchors {
            top: parent.top
            left: parent.left
            right: parent.right
            topMargin: Math.round(root.height * 0.045)
            leftMargin: root.margin
            rightMargin: root.margin
        }
        navigationDown: home
        KeyNavigation.down: home
        KeyNavigation.tab: home
    }

    Couch.Home {
        id: home
        z: -1   // its ambient glow goes behind the header
        readonly property real minTop: header.y + header.height + Math.round(12 * Couch.Style.u)
        readonly property real targetTop: Math.round(root.height * (home.hasContinue ? 0.27 : 0.47) - (home.hasContinue ? 0 : home.tileHeight / 2)) - home.rowTopPad
        anchors {
            top: parent.top
            topMargin: Math.max(minTop, targetTop)
            left: parent.left
            right: parent.right
            bottom: parent.bottom
            leftMargin: root.margin
            rightMargin: root.margin
        }
        navigationUp: header
        KeyNavigation.backtab: header
        Behavior on anchors.topMargin { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
    }
}
