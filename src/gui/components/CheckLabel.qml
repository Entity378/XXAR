import QtQuick 2.15
import QtQuick.Controls 2.15
import "../qml"

// A checkbox with its label, checked in the accent color.
XXARCheckBox {
    id: check

    property int fontSize: 12
    property int boxHeight: 26
    signal toggledByUser(bool on)

    implicitHeight: boxHeight
    spacing: 6
    padding: 0
    onClicked: toggledByUser(checked)

    indicator: Rectangle {
        x: 0
        y: (check.height - height) / 2
        width: 14
        height: 14
        radius: 3
        color: check.checked ? Theme.primaryAccent : "transparent"
        border.width: check.checked ? 0 : 1
        border.color: Theme.textMuted
        Text {
            anchors.centerIn: parent
            text: "✓"
            visible: check.checked
            color: Theme.textOnAccent
            font.family: Theme.fontFamilySymbols
            font.pixelSize: 11
            font.bold: true
        }
    }
    contentItem: Text {
        text: check.text
        leftPadding: 20
        color: Theme.textPrimary
        font.family: Theme.fontFamily
        font.pixelSize: check.fontSize
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
