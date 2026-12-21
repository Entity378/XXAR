import QtQuick 2.15
import "../app"

// A mod in a list by priority: its place in a circle, its name, and arrows that move it one place.
// A click on the row puts it first, as a click picks the winner of a conflict between two mods.
Rectangle {
    id: row

    property int place: 0
    property int count: 0
    property string name: ""

    signal moved(int to)

    readonly property bool first: place === 0

    height: 40
    radius: 8
    color: first ? Theme.withAlpha(Theme.accentDark, 0.1) : (rowMouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.08) : Theme.withAlpha(Theme.accent, 0))
    border.color: first ? Theme.accentDark : (rowMouse.containsMouse ? Theme.accent : Theme.textSecondary)
    border.width: 1

    Behavior on color { ColorAnimation { duration: 150 } }
    Behavior on border.color { ColorAnimation { duration: 150 } }

    UiMouseArea {
        id: rowMouse
        anchors.fill: parent
        hoverEnabled: !row.first
        cursorShape: row.first ? Qt.ArrowCursor : Qt.PointingHandCursor
        onClicked: if (!row.first) row.moved(0)
    }

    Rectangle {
        id: placeBadge
        anchors.left: parent.left
        anchors.leftMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        width: 20
        height: 20
        radius: 10
        color: row.first ? Theme.accentDark : Theme.withAlpha(Theme.accent, 0)
        border.color: row.first ? Theme.accentDark : Theme.textSecondary
        border.width: 1

        Text {
            anchors.centerIn: parent
            text: row.place + 1
            color: row.first ? Theme.textOnAccent : Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 11
            font.bold: true
        }
    }

    Text {
        anchors.left: placeBadge.right
        anchors.leftMargin: 8
        anchors.right: arrows.left
        anchors.rightMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        text: row.name
        color: row.first || rowMouse.containsMouse ? Theme.text : Theme.textSecondary
        font.family: Theme.fontFamily
        font.pixelSize: 14
        font.bold: row.first
        elide: Text.ElideRight
        Behavior on color { ColorAnimation { duration: 150 } }
    }

    Row {
        id: arrows
        anchors.right: parent.right
        anchors.rightMargin: 7
        anchors.verticalCenter: parent.verticalCenter
        spacing: 4

        UiGlyphButton {
            implicitWidth: 26
            implicitHeight: 26
            text: "▲"
            fontFamily: Theme.fontFamilySymbols
            fontSize: 11
            enabled: !row.first
            opacity: !enabled ? 0.3 : writeLocked ? 0.55 : 1.0
            onClicked: row.moved(row.place - 1)
        }

        UiGlyphButton {
            implicitWidth: 26
            implicitHeight: 26
            text: "▼"
            fontFamily: Theme.fontFamilySymbols
            fontSize: 11
            enabled: row.place < row.count - 1
            opacity: !enabled ? 0.3 : writeLocked ? 0.55 : 1.0
            onClicked: row.moved(row.place + 1)
        }
    }
}
