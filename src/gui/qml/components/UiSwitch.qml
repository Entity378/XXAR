import QtQuick 2.15
import "../app"

// A pill whose knob slides to the right and which takes the accent while checked.
// A click only signals: the page decides what turning it on or off means, and sets checked from its own state.
Item {
    id: toggle

    property bool checked: false
    property bool allowDuringWrite: false
    // The knob keeps the look of the 60 by 30 switch at any size, with a margin of a fifteenth of the height.
    // The margin is whole and places it from the top too, since anchors snap a knob of odd size half a pixel up.
    readonly property int knobMargin: Math.round(height / 15)
    signal clicked()

    width: 60
    height: 30

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: toggle.checked ? Theme.accent : Theme.controlOff
        Behavior on color { ColorAnimation { duration: 200 } }

        Rectangle {
            width: toggle.height - toggle.knobMargin * 2
            height: width
            radius: width / 2
            color: Theme.switchKnob
            y: toggle.knobMargin
            x: toggle.checked ? parent.width - width - toggle.knobMargin : toggle.knobMargin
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
