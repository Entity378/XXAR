import QtQuick 2.15
import "../app"

// The box of a check: an outlined square, with a smaller square of the accent inside once checked.
Rectangle {
    id: mark

    property bool checked: false
    property color checkedBorderColor: Theme.accent

    width: 20
    height: 20
    radius: 4
    color: "transparent"
    border.color: mark.checked ? mark.checkedBorderColor : Theme.checkboxBorder
    border.width: 2
    Behavior on border.color { ColorAnimation { duration: 100 } }

    Rectangle {
        anchors.centerIn: parent
        width: 12
        height: 12
        radius: 2
        color: Theme.accent
        visible: mark.checked
    }
}
