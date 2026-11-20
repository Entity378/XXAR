import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../qml"

// A folded Advanced section with the rarely used fields: a note on what is set, then the fields when open.
ColumnLayout {
    id: disclosure

    property string note: ""
    property bool open: false
    property bool topRule: true
    default property alias content: body.data
    signal toggled(bool open)

    spacing: 8

    Rectangle {
        visible: disclosure.topRule
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        color: Theme.lineColor
    }

    Item {
        Layout.fillWidth: true
        implicitHeight: 16

        Row {
            spacing: 6
            Text {
                text: disclosure.open ? "▾" : "▸"
                color: Theme.primaryAccent
                font.family: Theme.fontFamilySymbols
                font.pixelSize: 11
            }
            Text {
                text: qsTranslate("Application", "Advanced").toUpperCase()
                color: summaryMouse.containsMouse ? Theme.textPrimary : Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: 11
                font.letterSpacing: 1
            }
            Text {
                visible: disclosure.note !== ""
                text: disclosure.note
                color: Theme.textFaint
                font.family: Theme.fontFamily
                font.pixelSize: 11
            }
        }
        XXARMouseArea {
            id: summaryMouse
            anchors.fill: parent
            hoverEnabled: true
            allowDuringWrite: true
            dimParentWhileLocked: false
            cursorShape: Qt.PointingHandCursor
            onClicked: disclosure.toggled(!disclosure.open)
        }
    }

    ColumnLayout {
        id: body
        visible: disclosure.open
        Layout.fillWidth: true
        spacing: 8
    }
}
