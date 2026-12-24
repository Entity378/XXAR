import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"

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
        color: Theme.divider
    }

    Item {
        Layout.fillWidth: true
        implicitHeight: 16

        Row {
            x: -4
            spacing: 2
            UiSvgIcon {
                name: disclosure.open ? "drop-down" : "drop-right"
                color: Theme.accent
            }
            Text {
                text: qsTranslate("Application", "Advanced").toUpperCase()
                color: summaryMouse.containsMouse ? Theme.text : Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: 11
                font.letterSpacing: 1
            }
            Text {
                visible: disclosure.note !== ""
                leftPadding: 4
                text: disclosure.note
                color: Theme.textFaint
                font.family: Theme.fontFamily
                font.pixelSize: 11
            }
        }
        UiMouseArea {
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
