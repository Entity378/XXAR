import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

// A SpinBox that locks itself while a game-file write runs, unless allowDuringWrite is set.
SpinBox {
    id: control

    property bool allowDuringWrite: false
    property int fontSize: 13
    readonly property bool writeLocked: !allowDuringWrite && gameWriteState.busy
    signal textEdited(string text)

    implicitWidth: 110
    implicitHeight: 26
    leftPadding: 22
    rightPadding: 22
    opacity: writeLocked ? 0.55 : 1.0
    Keys.onPressed: (event) => { event.accepted = control.writeLocked }

    background: Rectangle {
        radius: height / 2
        color: control.hovered ? Theme.cardHover : Theme.card
    }

    contentItem: TextInput {
        text: control.displayText
        font.family: Theme.fontFamily
        font.pixelSize: control.fontSize
        color: Theme.text
        selectionColor: Theme.accentDark
        selectedTextColor: Theme.text
        horizontalAlignment: Qt.AlignHCenter
        // A Text centered with anchors snaps up to a whole pixel, while a centered TextInput keeps the half and draws 1 px lower.
        // So the line starts on the pixel a centered Text would take, level with the labels around it.
        verticalAlignment: Qt.AlignTop
        topPadding: Math.max(0, Math.floor((height - contentHeight) / 2))
        readOnly: !control.editable
        validator: control.validator
        inputMethodHints: control.inputMethodHints
        selectByMouse: true
        clip: true
        onTextEdited: control.textEdited(text)
    }

    // The signs are drawn, not typed: the symbol font puts them a pixel or two under the middle, and hinting moves them again.
    down.indicator: Item {
        x: 0
        width: 22
        height: control.height
        opacity: control.value <= control.from ? 0.3 : 1
        UiSvgIcon {
            anchors.centerIn: parent
            width: 14
            height: 14
            name: "minus"
            color: control.down.hovered || control.down.pressed ? Theme.accentLight : Theme.text
        }
    }

    up.indicator: Item {
        x: control.width - width
        width: 22
        height: control.height
        opacity: control.value >= control.to ? 0.3 : 1
        UiSvgIcon {
            anchors.centerIn: parent
            width: 14
            height: 14
            name: "plus"
            color: control.up.hovered || control.up.pressed ? Theme.accentLight : Theme.text
        }
    }

    UiWriteLock { active: control.writeLocked }

    // An editable SpinBox types into its contentItem, which the Keys handler above never sees.
    Binding {
        target: control.contentItem
        property: "readOnly"
        value: true
        when: control.writeLocked && control.editable
    }
}
