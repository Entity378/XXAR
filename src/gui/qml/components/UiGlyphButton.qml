import QtQuick 2.15
import "../app"

// A small button that shows one symbol on a card fill, accent while checked, and does not change while pressed.
// The symbol is drawn in the system font, as the arrows and the view switches always were.
UiButton {
    id: control

    implicitWidth: 32
    implicitHeight: 32
    fontFamily: Qt.application.font.family
    fontSize: 16
    buttonColor: checked ? Theme.accent : Theme.card
    hoverColor: checked ? Theme.accent : Theme.cardHover
    pressedColor: hoverColor
    textColor: checked ? Theme.textOnAccent : Theme.text
    pressedScale: 1.0
}
