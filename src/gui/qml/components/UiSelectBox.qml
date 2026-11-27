import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

// A select box styled like the page's fields: options are { text, value } and picked() reports the value.
UiComboBox {
    id: select

    property var options: []
    property var value: null
    property int boxHeight: 26
    property int fontSize: 12
    property color boxColor: Theme.raisedColor
    property color arrowColor: Theme.textFaint
    signal picked(var value)

    function indexOfValue(wanted) {
        for (var i = 0; i < options.length; i++) {
            if (String(options[i].value) === String(wanted))
                return i
        }
        return -1
    }

    implicitHeight: boxHeight
    implicitWidth: 120
    model: options
    textRole: "text"
    currentIndex: indexOfValue(value)
    displayText: currentIndex >= 0 ? options[currentIndex].text : ""
    onActivated: function(index) {
        var chosen = options[index].value
        currentIndex = Qt.binding(function() { return select.indexOfValue(select.value) })
        if (String(chosen) !== String(value))
            picked(chosen)
    }

    background: Rectangle {
        color: select.boxColor
        radius: select.boxHeight > 28 ? 9 : 8
        border.width: 1
        border.color: select.hovered || select.activeFocus ? Theme.primaryAccent : Theme.lineColorLight
    }
    contentItem: Text {
        text: select.displayText
        color: Theme.textPrimary
        font.family: Theme.fontFamily
        font.pixelSize: select.fontSize
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        leftPadding: select.boxHeight > 28 ? 9 : 7
        rightPadding: 22
    }
    indicator: Text {
        x: select.width - width - 8
        y: (select.height - height) / 2
        text: "▾"
        color: select.arrowColor
        font.family: Theme.fontFamilySymbols
        font.pixelSize: 11
    }
    delegate: ItemDelegate {
        id: option
        width: Math.max(select.width, 180) - 8
        height: 28
        highlighted: select.highlightedIndex === index
        background: Rectangle {
            color: option.highlighted ? Theme.primaryAccent : "transparent"
            radius: 8
        }
        contentItem: Text {
            text: modelData.text
            color: option.highlighted ? Theme.textOnAccent : Theme.textPrimary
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
            color: Theme.surfaceDark
            border.color: Theme.lineColorLight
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
