// The video's picture at a moment, at the bar's marker: a frame cut out of its storyboard (sheets of
// small frames in a grid, ytstream.storyboard()). The sharp one once its sheet is here; until then
// (a held button passes the large sheets faster than they come) the one from the smallest storyboard,
// a sheet for the whole video that the player keeps loaded. A dark card while there's neither.
import QtQuick
import QtQuick.Effects

Item {
    id: shot
    property var board: null                  // {width, height, cols, rows, step, sheets: [{url, start, end}], small: the same or null}
    property real at: 0                       // the moment, in seconds
    property real radius: 8 * Y.u
    visible: !!board
    Item {
        anchors.fill: parent
        clip: true
        layer.enabled: shot.visible
        layer.effect: MultiEffect { maskEnabled: true; maskSource: corners; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        Rectangle { anchors.fill: parent; color: Y.raised }
        Frame { objectName: "barSmall"; board: shot.board ? shot.board.small || null : null }
        Frame { objectName: "barSheet"; board: shot.board }
    }
    Rectangle {
        id: corners
        anchors.fill: parent
        radius: shot.radius
        visible: false
        layer.enabled: true
    }
    component Frame: Image {
        property var board: null
        readonly property var grid: board ? board.sheets.find(g => shot.at >= g.start && shot.at < g.end) || board.sheets[board.sheets.length - 1] : null
        // which frame of the sheet (the last sheet holds only the frames that are left)
        readonly property int frame: {
            if (!grid) return 0;
            const left = Math.min(board.cols * board.rows, Math.round((grid.end - grid.start) / board.step));
            return Math.max(0, Math.min(left - 1, Math.floor((shot.at - grid.start) / board.step)));
        }
        visible: status === Image.Ready
        source: grid ? grid.url : ""
        // the sheet's own size: the last one is only as wide and high as its frames
        width: board && board.width ? implicitWidth / board.width * shot.width : 0
        height: board && board.height ? implicitHeight / board.height * shot.height : 0
        x: board ? -(frame % board.cols) * shot.width : 0
        y: board ? -Math.floor(frame / board.cols) * shot.height : 0
        asynchronous: true
        smooth: true
    }
}
