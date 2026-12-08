import QtQuick 2.15
import "../app"

UiButton {
    implicitHeight: 26
    implicitWidth: contentItem.implicitWidth + 24
    buttonColor: enabled ? Theme.card : Theme.accentDisabled
    hoverColor: Theme.cardHover
    pressedColor: Theme.cardPressed
    textColor: enabled ? Theme.text : Theme.textButtonDisabled
    fontSize: 12
    buttonRadius: height / 2
    opacity: !enabled ? 0.7 : writeLocked ? 0.55 : 1.0

}
