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
    property color borderColor: "transparent"
    property int borderWidth: 0
    property int fontSize: Theme.fontSizeMedium
    property string fontFamily: Theme.fontFamily
    property bool fontBold: false
    // The whole button grows a little under the mouse where hoverScale says so, as the dialogs' buttons always did.
    property real hoverScale: 1.0
    property real pressedScale: 0.97
    // An icon, or a spinner while busy, sits left of the text, the two centered together as one row.
    property string leadingIcon: ""
    property bool busy: false
    property alias spinner: spinnerItem
    property int spinnerSpacing: 8

    implicitHeight: Theme.buttonHeight
    implicitWidth: contentItem.implicitWidth + Theme.spacingMedium * 2
    scale: control.down ? pressedScale : control.hovered ? hoverScale : 1.0
    Behavior on scale {
        NumberAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard }
    }

    background: Rectangle {
        color: control.down ? pressedColor :
               control.hovered ? hoverColor : buttonColor
        radius: buttonRadius
        border.color: control.borderColor
        border.width: control.borderWidth

        Behavior on color {
            ColorAnimation { duration: Theme.animationDuration }
        }
    }

    contentItem: Text {
        leftPadding: {
            if (control.busy)
                return spinnerItem.width + control.spinnerSpacing
            return control.leadingIcon !== "" ? leadingIconItem.width : 0
        }
        text: control.text
        font.family: control.fontFamily
        font.pixelSize: fontSize
        font.bold: control.fontBold
        color: textColor
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter

        UiSpinner {
            id: spinnerItem
            visible: control.busy
            x: (parent.width - parent.implicitWidth) / 2
            anchors.verticalCenter: parent.verticalCenter
        }

        UiSvgIcon {
            id: leadingIconItem
            visible: !control.busy
            x: Math.round((parent.width - parent.implicitWidth) / 2) - 3
            anchors.verticalCenter: parent.verticalCenter
            width: control.fontSize
            height: width
            name: control.leadingIcon
            color: control.textColor
        }
    }

    HoverHandler { cursorShape: Qt.PointingHandCursor }

    UiWriteLock { active: control.writeLocked }
}
