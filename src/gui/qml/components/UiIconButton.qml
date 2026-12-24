import QtQuick 2.15
import "../app"

Rectangle {
    id: button

    property string icon: ""
    property bool checked: false
    property bool primary: false
    property bool compact: false
    property string tip: ""
    property var shortcuts: []
    property bool allowDuringWrite: false
    signal clicked()

    width: compact ? 28 : 32
    height: compact ? 28 : 30
    radius: 11
    color: primary ? (mouse.containsMouse ? Theme.accentLight : Theme.accent)
         : checked ? Theme.accent
         : mouse.containsMouse && enabled ? Theme.editorButtonHover : Theme.editorButton
    opacity: !enabled ? 0.35 : mouse.writeLocked ? 0.55 : 1

    UiSvgIcon {
        anchors.centerIn: parent
        width: 20
        height: width
        name: button.icon
        color: button.primary || button.checked ? Theme.textOnAccent : mouse.containsMouse && button.enabled ? Theme.accentLight : Theme.text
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
