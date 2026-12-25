// The video's picture at a moment, at the bar's marker: a frame cut out of its storyboard (sheets of
// small frames in a grid, ytstream.storyboard()). A dark card until the sheet is here.
import QtQuick
import QtQuick.Effects

Item {
    id: shot
    property var board: null                  // {width, height, cols, rows, step, sheets: [{url, start, end}]}
    property real at: 0                       // the moment, in seconds
    property real radius: 8 * Y.u
    readonly property var grid: board ? board.sheets.find(g => shot.at >= g.start && shot.at < g.end) || board.sheets[board.sheets.length - 1] : null
    // which frame of the sheet (the last sheet holds only the frames that are left)
    readonly property int frame: {
        if (!shot.grid) return 0;
        const left = Math.min(shot.board.cols * shot.board.rows, Math.round((shot.grid.end - shot.grid.start) / shot.board.step));
        return Math.max(0, Math.min(left - 1, Math.floor((shot.at - shot.grid.start) / shot.board.step)));
    }
    visible: !!grid
    Item {
        anchors.fill: parent
        clip: true
        layer.enabled: shot.visible
        layer.effect: MultiEffect { maskEnabled: true; maskSource: corners; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        Rectangle { anchors.fill: parent; color: Y.raised }
        Image {
            objectName: "barSheet"
            source: shot.grid ? shot.grid.url : ""
            // the sheet's own size: the last one is only as wide and high as its frames
            width: shot.board && shot.board.width ? implicitWidth / shot.board.width * shot.width : 0
            height: shot.board && shot.board.height ? implicitHeight / shot.board.height * shot.height : 0
            x: shot.board ? -(shot.frame % shot.board.cols) * shot.width : 0
            y: shot.board ? -Math.floor(shot.frame / shot.board.cols) * shot.height : 0
            asynchronous: true
            smooth: true
        }
    }
    Rectangle {
        id: corners
        anchors.fill: parent
        radius: shot.radius
        visible: false
        layer.enabled: true
    }
}
