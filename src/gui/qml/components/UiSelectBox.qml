import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

UiComboBox {
    id: select

    property var options: []
    property var value: null
    property int boxHeight: 26
    property int fontSize: 12
    property color boxColor: Theme.editorPanel
    property color arrowColor: Theme.textFaint
    signal picked(var value)

    implicitHeight: boxHeight
    implicitWidth: 120
    model: options
    textRole: "text"
    valueRole: "value"
    currentValue: value
    onActivated: function(index) {
        var chosen = valueAt(index)
        currentValue = Qt.binding(function() { return select.value })
        if (String(chosen) !== String(value))
            picked(chosen)
    }

    background: Rectangle {
        color: select.boxColor
        radius: select.boxHeight > 28 ? 9 : 8
        border.width: 1
        border.color: select.hovered || select.activeFocus ? Theme.accent : Theme.editorBorder
    }
    contentItem: Text {
        text: select.displayText
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: select.fontSize
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        leftPadding: select.boxHeight > 28 ? 9 : 7
        rightPadding: 31 - select.indicator.width
    }
    indicator: UiSvgIcon {
        x: select.width - width - 3
        y: Math.round((select.height - height) / 2)
        width: select.boxHeight < 28 ? 16 : 20
        height: width
        name: "drop-down"
        color: select.arrowColor
    }
    delegate: ItemDelegate {
        id: option
        width: Math.max(select.width, 180) - 8
        height: 28
        highlighted: select.highlightedIndex === index
        background: Rectangle {
            color: option.highlighted ? Theme.accent : "transparent"
            radius: 8
        }
        contentItem: Text {
            text: modelData.text
            color: option.highlighted ? Theme.textOnAccent : Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 12
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            leftPadding: 8
        }
    }
    popup: Popup {
        y: select.height + 4
        width: Math.max(select.width, 180)
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 320)
        padding: 4
        background: Rectangle {
            color: Theme.window
            border.color: Theme.editorBorder
            border.width: 1
            radius: 12
        }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: select.popup.visible ? select.delegateModel : null
            currentIndex: select.highlightedIndex
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        }
    }
}
