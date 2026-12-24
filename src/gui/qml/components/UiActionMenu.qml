import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

UiMenu {
    id: menu

    property var entries: []
    signal chosen(string action)

    function openUnder(anchor) {
        var point = anchor.mapToItem(null, 0, anchor.height + 4)
        var window = anchor.Window.window
        var x = Math.max(8, Math.min(point.x + anchor.width - implicitWidth, window.width - implicitWidth - 8))
        var y = point.y + implicitHeight + 8 > window.height ? Math.max(8, point.y - anchor.height - 8 - implicitHeight) : point.y
        parent = window.contentItem
        popup(x, y)
    }

    Instantiator {
        model: menu.entries
        delegate: UiMenuItem {
            readonly property var entry: modelData
            text: entry.head ? entry.head.toUpperCase() : entry.sep ? "" : entry.label
            enabled: !entry.head && !entry.sep && !entry.disabled
            implicitHeight: entry.sep ? 9 : entry.head ? 26 : 32
            opacity: entry.disabled ? 0.4 : 1
            font.pixelSize: entry.head ? 10 : 12
            contentItem: Text {
                text: parent.text
                color: entry.head ? Theme.textFaint : parent.highlighted ? Theme.textOnAccent : Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: entry.head ? 10 : 12
                font.letterSpacing: entry.head ? 0.8 : 0
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight

                UiSvgIcon {
                    x: Math.round(parent.contentWidth) + 6
                    anchors.verticalCenter: parent.verticalCenter
                    width: 14
                    height: 14
                    name: entry.checked ? "check" : ""
                    color: parent.color
                }
            }
            background: Rectangle {
                color: entry.sep ? "transparent" : parent.highlighted ? Theme.accent : "transparent"
                radius: 8
                Rectangle {
                    visible: entry.sep === true
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width
                    height: 1
                    color: Theme.divider
                }
            }
            onTriggered: menu.chosen(entry.action)
        }
        onObjectAdded: function(index, object) { menu.insertItem(index, object) }
        onObjectRemoved: function(index, object) { menu.removeItem(object) }
    }
}
