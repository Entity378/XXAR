import QtQuick 2.15
import "../qml"

// A small grey pill button, as an XXARButton.
XXARButton {
    id: button

    property int buttonHeight: 26

    implicitHeight: buttonHeight
    implicitWidth: contentItem.implicitWidth + 24
    buttonColor: enabled ? Theme.cardBackground : Theme.disabledAccent
    textColor: enabled ? Theme.textPrimary : "#2a2a2a"
    fontSize: 12
    buttonRadius: height / 2
    opacity: enabled && !writeLocked ? 1.0 : 0.7

}
