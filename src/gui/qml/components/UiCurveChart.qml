import QtQuick 2.15
import QtQuick.Shapes 1.15
import "../app"

Item {
    id: chart

    property string name: ""
    property string unit: ""
    property string xLabel: ""
    property var points: []
    // A game parameter can go below 0, while the time of a clip curve starts at 0.
    readonly property real minX: lowest("x")
    readonly property real maxX: Math.max(highest("x"), minX + 1)
    readonly property real minY: lowest("y")
    readonly property real maxY: highest("y")
    readonly property real spanY: maxY > minY ? maxY - minY : 1

    implicitHeight: 150

    function lowest(axis) {
        var value = 0
        for (var i = 0; i < points.length; i++)
            value = Math.min(value, points[i][axis])
        return value
    }

    function highest(axis) {
        var value = 0
        for (var i = 0; i < points.length; i++)
            value = Math.max(value, points[i][axis])
        return value
    }

    function axisText(value) { return String(Math.round(value * 100) / 100) }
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
        color: Theme.lane
        radius: 6
    }

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Theme.accent
            strokeWidth: 2
            fillColor: "transparent"
            joinStyle: ShapePath.RoundJoin
            PathPolyline {
                path: chart.points.map(function(point) {
                    return Qt.point(plot.x + (point.x - chart.minX) / (chart.maxX - chart.minX) * plot.width,
                                    plot.y + (chart.maxY - point.y) / chart.spanY * plot.height)
                })
            }
        }
    }

    Text {
        x: 0
        y: plot.y - 2
        width: plot.x - 6
        horizontalAlignment: Text.AlignRight
        text: chart.valueText(chart.highest("value"))
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }
    Text {
        x: 0
        y: plot.y + plot.height - 12
        width: plot.x - 6
        horizontalAlignment: Text.AlignRight
        text: chart.valueText(chart.lowest("value"))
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
