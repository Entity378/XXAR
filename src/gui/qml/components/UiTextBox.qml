import QtQuick 2.15
import "../app"

// A one-line field that commits on Enter or when it loses focus, and takes the model value back afterwards.
Rectangle {
    id: box

    property string value: ""
    property string placeholder: ""
    property int boxHeight: 26
    property int fontSize: 12
    property bool numeric: false
    property bool centered: false
    property bool allowDuringWrite: false
    property alias input: field
    property alias text: field.text
    property bool editing: false
    signal committed(string text)
    // Esc takes the model value back and drops the focus; a popup the field sits in can close on it too.
    signal escaped()

    implicitHeight: boxHeight
    implicitWidth: 92
    radius: boxHeight > 28 ? 9 : 8
    color: Theme.raisedColor
    border.width: 1
    border.color: field.activeFocus ? Theme.primaryAccent : Theme.lineColorLight
    clip: true

    // Setting the text puts the cursor at its end, so a field narrower than its text would show the end; out of editing it shows the start.
    function showValue() {
        field.text = value
        if (!field.activeFocus)
            field.cursorPosition = 0
    }

    onValueChanged: if (!editing) showValue()
    Component.onCompleted: showValue()

    UiTextInput {
        id: field
        anchors.fill: parent
        anchors.leftMargin: box.boxHeight > 28 ? 9 : 7
        anchors.rightMargin: box.boxHeight > 28 ? 9 : 7
        verticalAlignment: TextInput.AlignVCenter
        horizontalAlignment: box.centered ? TextInput.AlignHCenter : TextInput.AlignLeft
        color: Theme.textPrimary
        selectionColor: Theme.accentDark
        selectedTextColor: Theme.textPrimary
        font.family: Theme.fontFamily
        font.pixelSize: box.fontSize
        selectByMouse: true
        clip: true
        allowDuringWrite: box.allowDuringWrite
        inputMethodHints: box.numeric ? Qt.ImhFormattedNumbersOnly : Qt.ImhNone
        onTextEdited: box.editing = true
        onActiveFocusChanged: if (!activeFocus) cursorPosition = 0
        // The commit comes last, since it can rebuild the view this field belongs to.
        onEditingFinished: {
            var typed = text
            box.editing = false
            box.showValue()
            if (typed !== box.value)
                box.committed(typed)
        }
        Keys.onEscapePressed: {
            box.editing = false
            text = box.value
            focus = false
            box.escaped()
        }

        Text {
            anchors.fill: parent
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: box.centered ? Text.AlignHCenter : Text.AlignLeft
            text: box.placeholder
            visible: field.text === "" && !field.activeFocus
            color: Theme.textFaint
            font: field.font
            elide: Text.ElideRight
        }
    }
}
