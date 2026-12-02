import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

Button {
    id: control
    opacity: enabled && !writeLocked ? 1.0 : 0.55

    // Locks itself while a game-file write runs, unless allowDuringWrite is set.
    property bool allowDuringWrite: false
    readonly property bool writeLocked: !allowDuringWrite && gameWriteState.busy

    Keys.onPressed: (event) => { event.accepted = control.writeLocked }

    property color buttonColor: Theme.accent
    property color hoverColor: Theme.accentLight
    property color pressedColor: Theme.accentDark
    property color textColor: Theme.textOnAccent
    property int buttonRadius: Theme.radiusMedium
    property int fontSize: Theme.fontSizeMedium
    property bool isLarge: false
    property bool isHuge: false

    implicitHeight: isHuge ? Theme.buttonHeightHuge : (isLarge ? Theme.buttonHeightLarge : Theme.buttonHeight)
    implicitWidth: contentItem.implicitWidth + Theme.spacingMedium * 2

    background: Rectangle {
        color: control.down ? pressedColor :
               control.hovered ? hoverColor : buttonColor
        radius: buttonRadius

        Behavior on color {
            ColorAnimation { duration: Theme.animationDuration }
        }

        scale: control.down ? 0.97 : 1.0
        Behavior on scale {
            NumberAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard }
        }
    }

    contentItem: Text {
        text: control.text
        font.family: Theme.fontFamily
        font.pixelSize: fontSize
        color: textColor
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onPressed: function(mouse) { mouse.accepted = false }
    }

    UiWriteLock { active: control.writeLocked }
}
