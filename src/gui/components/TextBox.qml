import QtQuick 2.15
import "../qml"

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

    implicitHeight: boxHeight
    implicitWidth: 92
    radius: boxHeight > 28 ? 9 : 8
    color: Theme.raisedColor
    border.width: 1
    border.color: field.activeFocus ? Theme.primaryAccent : Theme.lineColorLight
    clip: true

    onValueChanged: if (!editing) field.text = value
    Component.onCompleted: field.text = value

    XXARTextInput {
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
        // The commit comes last, since it can rebuild the view this field belongs to.
        onEditingFinished: {
            var typed = text
            box.editing = false
            text = box.value
            if (typed !== box.value)
                box.committed(typed)
        }
        Keys.onEscapePressed: {
            box.editing = false
            text = box.value
            focus = false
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
