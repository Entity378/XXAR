import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Effects
import "../app"

// A ComboBox that locks itself while a game-file write runs, unless allowDuringWrite is set.
// Its default look is the pages' card: a card fill, a small arrow on the right and a shadowed list of rows below it.
ComboBox {
    id: control

    property bool allowDuringWrite: false
    readonly property bool writeLocked: !allowDuringWrite && gameWriteState.busy
    property int itemHeight: Theme.buttonHeight
    // How much narrower than the box its rows are: the list's padding, so they fill it.
    property int itemInset: 8
    property color indicatorColor: Theme.text
    property bool showsFocus: false

    opacity: writeLocked ? 0.55 : 1.0
    onWriteLockedChanged: if (writeLocked) popup.close()
    Keys.onPressed: (event) => { event.accepted = control.writeLocked }

    background: Rectangle {
        HoverHandler { id: backgroundHover }
        color: control.pressed ? Theme.cardPressed
             : backgroundHover.hovered ? Theme.cardHover
             : Theme.card
        radius: Theme.radiusMedium
        border.color: control.showsFocus && control.activeFocus ? Theme.accent : Theme.withAlpha(Theme.accent, 0)
        border.width: control.showsFocus && control.activeFocus ? 2 : 0
        Behavior on color { ColorAnimation { duration: 150 } }
        Behavior on border.color { ColorAnimation { duration: 150 } }
    }

    contentItem: Text {
        text: control.displayText
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
        verticalAlignment: Text.AlignVCenter
        leftPadding: 14
        rightPadding: 40
    }

    indicator: Rectangle {
        x: control.width - width - 10
        y: (control.height - height) / 2
        width: 20
        height: 20
        color: "transparent"

        Text {
            anchors.centerIn: parent
            text: "▼"
            color: control.indicatorColor
            font.pixelSize: 10
        }
    }

    delegate: ItemDelegate {
        id: row
        width: control.width - control.itemInset
        height: control.itemHeight
        highlighted: control.highlightedIndex === index

        HoverHandler { id: rowHover }

        background: Rectangle {
            color: {
                if (row.highlighted) return Theme.accent
                if (rowHover.hovered) return Theme.windowHover
                return Theme.window
            }
            radius: Theme.radiusSmall
            Behavior on color { ColorAnimation { duration: 100 } }
        }

        contentItem: Text {
            text: control.textRole ? modelData[control.textRole] : modelData
            color: row.highlighted ? Theme.textOnAccent : Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            verticalAlignment: Text.AlignVCenter
            leftPadding: 14
        }
    }

    popup: Popup {
        y: control.height + 4
        width: control.width
        padding: 4

        background: Rectangle {
            color: Theme.window
            radius: Theme.radiusMedium
            border.color: Theme.withAlpha(Theme.text, 0.1)
            border.width: 1

            layer.enabled: true
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowHorizontalOffset: 0
                shadowVerticalOffset: 4
                shadowBlur: 0.50
                shadowColor: Theme.withAlpha(Theme.shadow, 0.5)
            }
        }

        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            spacing: 2

            ScrollIndicator.vertical: ScrollIndicator { active: true }
        }
    }

    UiWriteLock { active: control.writeLocked }
}
