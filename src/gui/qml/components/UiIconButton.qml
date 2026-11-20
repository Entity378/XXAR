import QtQuick 2.15
import "../app"

// The toolbar's square buttons: an icon, a pressed state for toggles, the accent fill for Play.
Rectangle {
    id: button

    property string icon: ""
    property bool checked: false
    property bool primary: false
    property bool big: false
    property bool compact: false
    property string tip: ""
    property var shortcuts: []
    property bool allowDuringWrite: true
    signal clicked()

    width: big ? (compact ? 28 : 32) : (compact ? 26 : 28)
    height: big ? (compact ? 28 : 30) : (compact ? 26 : 28)
    radius: big ? 11 : 9
    color: primary ? (mouse.containsMouse ? Theme.accentLight : Theme.primaryAccent)
         : checked ? Theme.primaryAccent
         : mouse.containsMouse && enabled ? "#2f3238" : Theme.raisedColorLight
    opacity: enabled ? 1 : 0.35

    UiSvgIcon {
        anchors.centerIn: parent
        width: button.big ? 18 : 16
        height: width
        name: button.icon
        color: button.primary || button.checked ? Theme.textOnAccent : mouse.containsMouse && button.enabled ? Theme.accentLight : Theme.textPrimary
    }

    UiMouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        allowDuringWrite: button.allowDuringWrite
        dimParentWhileLocked: false
        cursorShape: button.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (button.enabled) button.clicked()
    }

    UiTipArea { text: button.tip; shortcuts: button.shortcuts; hoverSource: mouse }
}
