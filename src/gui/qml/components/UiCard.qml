import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"

// A card with a title and an optional note; what it holds goes in a column under them.
Rectangle {
    id: card

    property string title: ""
    property string note: ""
    default property alias content: column.data

    radius: 16
    color: Theme.surfaceDark
    implicitHeight: column.implicitHeight + 28

    ColumnLayout {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 14
        // The sides keep the 12 px of the panels of the other tabs, so the content does not move from tab to tab.
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 8

        Text {
            text: card.title.toUpperCase()
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 11
            font.letterSpacing: 1
        }
        Text {
            Layout.fillWidth: true
            visible: card.note !== ""
            text: card.note
            color: Theme.textFaint
            font.family: Theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
    }
}
