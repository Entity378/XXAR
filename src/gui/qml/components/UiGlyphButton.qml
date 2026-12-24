import QtQuick 2.15
import "../app"

// A small button that shows an icon, or a page number, on a card fill, accent while checked, and does not change while pressed.
UiButton {
    id: control

    property string iconName: ""
    readonly property int iconSize: height < 28 ? 16 : 20

    implicitWidth: 32
    implicitHeight: 32
    fontFamily: Qt.application.font.family
    fontSize: 16
    buttonColor: checked ? Theme.accent : Theme.card
    hoverColor: checked ? Theme.accent : Theme.cardHover
    pressedColor: hoverColor
    textColor: checked ? Theme.textOnAccent : Theme.text
    pressedScale: 1.0

    UiSvgIcon {
        anchors.centerIn: parent
        width: control.iconSize + control.height % 2
        height: width
        name: control.iconName
        color: control.textColor
    }
}
