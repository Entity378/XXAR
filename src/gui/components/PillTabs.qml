import QtQuick 2.15
import "../qml"

// Pill tabs: one of several views, each tab with an optional count.
Rectangle {
    id: tabs

    // Each tab is { key, text, count, warn, tip }.
    property var items: []
    property string current: ""
    property int fontSize: 12
    property int tabPadding: 12
    property int tabHeight: 22
    signal picked(string key)

    implicitWidth: row.implicitWidth + 6
    implicitHeight: tabHeight + 6
    radius: height / 2
    color: Theme.raisedColor

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 3

        Repeater {
            model: tabs.items

            Rectangle {
                id: tab
                readonly property bool selected: modelData.key === tabs.current
                width: label.implicitWidth + tabs.tabPadding * 2 + (countBadge.visible ? countBadge.width + 5 : 0)
                height: tabs.tabHeight
                radius: height / 2
                color: selected ? Theme.primaryAccent : "transparent"

                Row {
                    anchors.centerIn: parent
                    spacing: 5
                    Text {
                        id: label
                        text: modelData.text
                        color: tab.selected ? Theme.textOnAccent : tabMouse.containsMouse ? Theme.textPrimary : Theme.textMuted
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
                        color: modelData.warn ? Theme.warningAccent : Qt.rgba(0, 0, 0, 0.3)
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

                XXARMouseArea {
                    id: tabMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    allowDuringWrite: true
                    dimParentWhileLocked: false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: tabs.picked(modelData.key)
                }

                TipArea { text: modelData.tip || ""; hoverSource: tabMouse }
            }
        }
    }
}
