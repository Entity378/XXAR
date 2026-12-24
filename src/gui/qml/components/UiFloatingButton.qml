import QtQuick 2.15
import "../app"

// The big pill over the bottom right corner of a page, with its shadow and a thin ring under the mouse.
// Only the pill shrinks while pressed: the shadow and the text stay as they are.
Item {
    id: button

    property string text: ""
    property string iconName: ""
    property bool allowDuringWrite: false
    property bool working: false
    property color buttonColor: Theme.accent
    property color hoverColor: Theme.accentLight
    property color pressedColor: Theme.accentDark
    property color textColor: Theme.textOnAccent
    signal clicked()

    height: 60
    width: Math.max(220, content.implicitWidth + 48)

    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 4
        radius: 30
        color: mouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.25) : Theme.withAlpha(Theme.shadow, 0.19)
        Behavior on color { ColorAnimation { duration: 150 } }
    }

    Rectangle {
        anchors.fill: parent
        radius: 30
        color: {
            if (button.working) return Theme.withAlpha(button.buttonColor, 0.45)
            if (mouse.pressed) return button.pressedColor
            if (mouse.containsMouse) return button.hoverColor
            return button.buttonColor
        }
        scale: mouse.pressed ? 0.97 : 1.0
        Behavior on color { ColorAnimation { duration: 100 } }
        Behavior on scale { NumberAnimation { duration: 100; easing.type: Easing.OutQuad } }

        Rectangle {
            anchors.fill: parent
            anchors.margins: 2
            radius: 28
            color: "transparent"
            border.color: Theme.withAlpha(Theme.text, 0.25)
            border.width: 1
            opacity: mouse.containsMouse ? 0.5 : 0
            Behavior on opacity { NumberAnimation { duration: 150 } }
        }
    }

    Row {
        id: content
        anchors.centerIn: parent
        anchors.horizontalCenterOffset: button.iconName !== "" && !button.working ? -2 : 0
        spacing: 6

        UiSvgIcon {
            visible: button.iconName !== "" && !button.working
            anchors.verticalCenter: parent.verticalCenter
            width: 20
            height: 20
            name: button.iconName
            color: button.textColor
        }

        Text {
            text: button.text
            color: button.working ? Theme.text : button.textColor
            font.family: Theme.fontFamily
            font.pixelSize: 22
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    UiMouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        allowDuringWrite: button.allowDuringWrite
        dimParentWhileLocked: !button.working
        cursorShape: Qt.PointingHandCursor
        onClicked: button.clicked()
    }
}
