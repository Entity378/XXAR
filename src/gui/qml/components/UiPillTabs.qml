import QtQuick 2.15
import "../app"

Rectangle {
    id: tabs

    property var items: []
    property string current: ""
    property int fontSize: 12
    property int tabPadding: 12
    property int tabHeight: 22
    property int tabWidth: 0
    property bool allowDuringWrite: false
    readonly property bool writeLocked: !allowDuringWrite && gameWriteState.busy
    signal picked(string key)

    implicitWidth: row.implicitWidth + 6
    implicitHeight: tabHeight + 6
    radius: height / 2
    color: Theme.editorPanel
    opacity: writeLocked ? 0.55 : 1.0

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 3

        Repeater {
            model: tabs.items

            Rectangle {
                id: tab
                readonly property bool selected: modelData.key === tabs.current
                width: tabs.tabWidth > 0 ? tabs.tabWidth : label.implicitWidth + tabs.tabPadding * 2 + (countBadge.visible ? countBadge.width + 5 : 0)
                height: tabs.tabHeight
                radius: height / 2
                color: selected ? Theme.accent : "transparent"

                Row {
                    anchors.centerIn: parent
                    spacing: 5
                    Text {
                        id: label
                        text: modelData.text
                        color: tab.selected ? Theme.textOnAccent : tabMouse.containsMouse ? Theme.text : Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: tabs.fontSize
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Rectangle {
                        id: countBadge
                        visible: modelData.count !== undefined && modelData.count !== ""
                        width: countText.implicitWidth + 12
                        height: 15
                        radius: 7.5
                        color: modelData.warn ? Theme.warning : Theme.withAlpha(Theme.shadow, 0.3)
                        anchors.verticalCenter: parent.verticalCenter
                        Text {
                            id: countText
                            anchors.centerIn: parent
                            text: modelData.count !== undefined ? String(modelData.count) : ""
                            color: modelData.warn ? Theme.textOnAccent : label.color
                            font.family: Theme.fontFamily
                            font.pixelSize: 10
                        }
                    }
                }

                UiMouseArea {
                    id: tabMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    allowDuringWrite: tabs.allowDuringWrite
                    dimParentWhileLocked: false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: tabs.picked(modelData.key)
                }

                UiTipArea { text: modelData.tip || ""; hoverSource: tabMouse }
            }
        }
    }
}
