import QtQuick 2.15
import "../app"

// How many times an item plays: the minus and plus buttons step the count, and the infinity button loops until the music changes.
Rectangle {
    id: stepper

    property int loop: 1
    signal stepped(int delta)
    signal infiniteToggled()

    implicitWidth: row.implicitWidth
    implicitHeight: 26
    radius: 13
    color: Theme.cardBackground

    Row {
        id: row
        anchors.fill: parent

        Item {
            width: 22
            height: parent.height
            opacity: stepper.loop <= 1 ? 0.3 : 1
            Text { anchors.centerIn: parent; text: "−"; color: minusMouse.containsMouse ? Theme.accentLight : Theme.textPrimary; font.family: Theme.fontFamilySymbols; font.pixelSize: 13 }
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
        Text {
            width: 34
            height: parent.height
            text: stepper.loop === 0 ? "×∞" : "×" + stepper.loop
            color: Theme.textPrimary
            font.family: stepper.loop === 0 ? Theme.fontFamilySymbols : Theme.fontFamily
            font.pixelSize: 12
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        Item {
            width: 22
            height: parent.height
            opacity: stepper.loop === 0 ? 0.3 : 1
            Text { anchors.centerIn: parent; text: "+"; color: plusMouse.containsMouse ? Theme.accentLight : Theme.textPrimary; font.family: Theme.fontFamilySymbols; font.pixelSize: 13 }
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
            color: stepper.loop === 0 ? Theme.primaryAccent : "transparent"
            topRightRadius: 13
            bottomRightRadius: 13
            Rectangle { width: 1; height: parent.height; color: Qt.rgba(0, 0, 0, 0.25) }
            Text {
                anchors.centerIn: parent
                text: "∞"
                color: stepper.loop === 0 ? Theme.textOnAccent : infMouse.containsMouse ? Theme.accentLight : Theme.textPrimary
                font.family: Theme.fontFamilySymbols
                font.pixelSize: 14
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
