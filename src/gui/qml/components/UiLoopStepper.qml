import QtQuick 2.15
import "../app"

Rectangle {
    id: stepper

    property int loop: 1
    signal stepped(int delta)
    signal infiniteToggled()

    implicitWidth: row.implicitWidth
    implicitHeight: 26
    radius: 13
    color: Theme.card
    opacity: infMouse.writeLocked ? 0.55 : 1.0

    Row {
        id: row
        anchors.fill: parent

        Item {
            width: 22
            height: parent.height
            opacity: stepper.loop <= 1 ? 0.3 : 1
            UiSvgIcon { anchors.centerIn: parent; width: 14; height: 14; name: "minus"; color: minusMouse.containsMouse ? Theme.accentLight : Theme.text }
            UiMouseArea {
                id: minusMouse
                anchors.fill: parent
                hoverEnabled: true
                dimParentWhileLocked: false
                enabled: stepper.loop > 1
                cursorShape: Qt.PointingHandCursor
                onClicked: stepper.stepped(-1)
            }
        }
        // The count is centered with anchors, which snap it to a whole pixel: a full-height box drew it a pixel under the signs.
        // Infinity is drawn, since the symbol font puts it a pixel or more under the middle.
        Item {
            width: 34
            height: parent.height
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                height: parent.height
                spacing: 1
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: stepper.loop === 0 ? "×" : "×" + stepper.loop
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                }
                UiSvgIcon {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: stepper.loop === 0
                    width: 12
                    height: 12
                    name: "infinity"
                    color: Theme.text
                }
            }
        }
        Item {
            width: 22
            height: parent.height
            opacity: stepper.loop === 0 ? 0.3 : 1
            UiSvgIcon { anchors.centerIn: parent; width: 14; height: 14; name: "plus"; color: plusMouse.containsMouse ? Theme.accentLight : Theme.text }
            UiMouseArea {
                id: plusMouse
                anchors.fill: parent
                hoverEnabled: true
                dimParentWhileLocked: false
                enabled: stepper.loop !== 0
                cursorShape: Qt.PointingHandCursor
                onClicked: stepper.stepped(1)
            }
        }
        Rectangle {
            width: 26
            height: parent.height
            color: stepper.loop === 0 ? Theme.accent : "transparent"
            topRightRadius: 13
            bottomRightRadius: 13
            Rectangle { width: 1; height: parent.height; color: Theme.withAlpha(Theme.shadow, 0.25) }
            UiSvgIcon {
                anchors.centerIn: parent
                width: 14
                height: 14
                name: "infinity"
                color: stepper.loop === 0 ? Theme.textOnAccent : infMouse.containsMouse ? Theme.accentLight : Theme.text
            }
            UiMouseArea {
                id: infMouse
                anchors.fill: parent
                hoverEnabled: true
                dimParentWhileLocked: false
                cursorShape: Qt.PointingHandCursor
                onClicked: stepper.infiniteToggled()
            }
        }
    }
}
