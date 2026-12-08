import QtQuick 2.15
import "../app"

// A turning arc that tells something is running: three quarters of a ring by default, over an optional full ring as its track.
Item {
    id: spinner

    property real size: 18
    property real arcRadius: 7
    property real lineWidth: 2
    property color color: Theme.accentDark
    property color trackColor: "transparent"
    property real arcStart: 0
    property real arcSpan: Math.PI * 1.5
    property bool roundCap: false
    property bool running: visible

    implicitWidth: size
    implicitHeight: size

    onColorChanged: canvas.requestPaint()
    onTrackColorChanged: canvas.requestPaint()

    RotationAnimator on rotation {
        from: 0
        to: 360
        duration: 1000
        loops: Animation.Infinite
        running: spinner.running
    }

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            var context = getContext("2d")
            context.reset()
            context.lineWidth = spinner.lineWidth
            if (spinner.trackColor.a > 0) {
                context.strokeStyle = spinner.trackColor
                context.beginPath()
                context.arc(width / 2, height / 2, spinner.arcRadius, 0, Math.PI * 2)
                context.stroke()
            }
            context.strokeStyle = spinner.color
            context.lineCap = spinner.roundCap ? "round" : "butt"
            context.beginPath()
            context.arc(width / 2, height / 2, spinner.arcRadius, spinner.arcStart, spinner.arcStart + spinner.arcSpan)
            context.stroke()
        }
    }
}
