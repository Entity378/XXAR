import QtQuick 2.15
import "../app"

// A pill whose knob slides to the right and which takes the accent while checked.
// A click only signals: the page decides what turning it on or off means, and sets checked from its own state.
Item {
    id: toggle

    property bool checked: false
    property bool allowDuringWrite: false
    signal clicked()

    width: 60
    height: 30

    Rectangle {
        anchors.fill: parent
        radius: 15
        color: toggle.checked ? Theme.accent : Theme.controlOff
        Behavior on color { ColorAnimation { duration: 200 } }

        Rectangle {
            width: 26
            height: 26
            radius: 13
            color: Theme.switchKnob
            anchors.verticalCenter: parent.verticalCenter
            x: toggle.checked ? parent.width - width - 2 : 2
            Behavior on x { NumberAnimation { duration: 200; easing.type: Easing.OutQuad } }
        }
    }

    UiMouseArea {
        anchors.fill: parent
        allowDuringWrite: toggle.allowDuringWrite
        cursorShape: Qt.PointingHandCursor
        onClicked: toggle.clicked()
    }
}
