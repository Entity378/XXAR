import QtQuick 2.15
import QtQuick.Shapes 1.15
import "../app"

// One curve, on axes that take in all its points and 0.
// The ends of both axes are written out, with what the horizontal one measures.
Item {
    id: chart

    property string name: ""
    property string unit: ""
    property string xLabel: ""
    property var points: []
    // A game parameter can go below 0, while the time of a clip curve starts at 0.
    readonly property real minX: Math.min.apply(null, points.map(function(point) { return point.x }).concat([0]))
    readonly property real maxX: Math.max(Math.max.apply(null, points.map(function(point) { return point.x }).concat([0])), minX + 1)
    readonly property real minY: Math.min.apply(null, points.map(function(point) { return point.y }).concat([0]))
    readonly property real maxY: Math.max.apply(null, points.map(function(point) { return point.y }).concat([0]))
    readonly property real spanY: Math.max(maxY - minY, 1)

    implicitHeight: 150

    function plotX(x) { return plot.x + (x - minX) / (maxX - minX) * plot.width }
    function axisText(value) { return String(Math.round(value * 100) / 100) }
    function plotY(y) { return plot.y + (maxY - y) / spanY * plot.height }
    function valueText(value) { return (Math.round(value * 100) / 100) + (chart.unit ? " " + chart.unit : "") }

    Text {
        id: title
        visible: chart.name !== ""
        text: chart.name
        color: Theme.textSecondary
        font.family: Theme.fontFamily
        font.pixelSize: 12
        elide: Text.ElideRight
        width: parent.width
    }

    Rectangle {
        id: plot
        x: 54
        y: title.visible ? title.height + 6 : 4
        width: chart.width - x - 8
        height: chart.height - y - 18
        color: Theme.laneColor
        radius: 6
    }

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Theme.primaryAccent
            strokeWidth: 2
            fillColor: "transparent"
            joinStyle: ShapePath.RoundJoin
            PathPolyline {
                path: chart.points.map(function(point) { return Qt.point(chart.plotX(point.x), chart.plotY(point.y)) })
            }
        }
    }

    Text {
        x: 0
        y: plot.y - 2
        width: plot.x - 6
        horizontalAlignment: Text.AlignRight
        text: chart.valueText(chart.maxY)
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }
    Text {
        x: 0
        y: plot.y + plot.height - 12
        width: plot.x - 6
        horizontalAlignment: Text.AlignRight
        text: chart.valueText(chart.minY)
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }
    Text {
        id: minTick
        x: plot.x
        y: plot.y + plot.height + 3
        text: chart.axisText(chart.minX)
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }
    Text {
        id: maxTick
        x: plot.x + plot.width - width
        y: plot.y + plot.height + 3
        text: chart.axisText(chart.maxX)
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }
    // What the horizontal axis measures sits between its two ends, apart from the numbers.
    Text {
        x: minTick.x + minTick.width + 8
        width: Math.max(0, maxTick.x - 8 - x)
        y: plot.y + plot.height + 3
        horizontalAlignment: Text.AlignHCenter
        text: chart.xLabel
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
        elide: Text.ElideRight
    }
}
