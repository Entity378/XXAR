import QtQuick 2.15
import "../app"

Rectangle {
    id: toggle

    property string text: ""
    property bool checked: false
    property color checkedColor: Theme.accent
    property color checkedTextColor: Theme.textOnAccent
    property int fontSize: 11
    property int boxHeight: 22
    property int sidePadding: 10
    property string tip: ""
    property bool allowDuringWrite: true
    property bool symbol: false
    signal clicked()

    implicitWidth: label.implicitWidth + sidePadding * 2
    implicitHeight: boxHeight
    radius: boxHeight / 2
    color: checked ? checkedColor : mouse.containsMouse ? Theme.editorButtonHover : Theme.editorButton

    Text {
        id: label
        anchors.centerIn: parent
        text: toggle.text
        color: toggle.checked ? toggle.checkedTextColor : Theme.text
        font.family: toggle.symbol ? Theme.fontFamilySymbols : Theme.fontFamily
        font.pixelSize: toggle.fontSize
    }

    UiMouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        allowDuringWrite: toggle.allowDuringWrite
        dimParentWhileLocked: false
        cursorShape: Qt.PointingHandCursor
        onClicked: toggle.clicked()
    }

    UiTipArea { text: toggle.tip; hoverSource: mouse }
}
