import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// One field of a card: its label, the box that edits it, the game's value once it differs with a button back to it, and a note.
// The edit goes back to hircEditorBackend with the target the field names, so the cell knows nothing of the field itself.
ColumnLayout {
    id: cell

    property var entry: ({})
    readonly property string kind: entry.kind || "value"

    spacing: 3
    Layout.preferredWidth: 1
    Layout.minimumWidth: 0

    // A check cell keeps this line empty, so its box sits on the line of the boxes beside it.
    // The button that takes the property off this object ends the line, so every box of a column keeps its width.
    RowLayout {
        Layout.fillWidth: true
        spacing: 6
        Text {
            id: labelText
            Layout.fillWidth: true
            text: cell.kind === "check" ? "" : (cell.entry.label || "") + (cell.entry.unit ? " (" + cell.entry.unit + ")" : "")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 11
            elide: Text.ElideRight
        }
        Text {
            visible: textBox.visible && cell.entry.clear === true
            Layout.preferredHeight: labelText.implicitHeight
            verticalAlignment: Text.AlignVCenter
            text: "✕"
            color: clearMouse.containsMouse ? Theme.primaryAccent : Theme.textMuted
            font.family: Theme.fontFamilySymbols
            font.pixelSize: 11
            UiMouseArea {
                id: clearMouse
                anchors.fill: parent
                anchors.margins: -4
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: hircEditorBackend.clearField(cell.entry.target)
            }
            UiTipArea { text: qsTranslate("Application", "Take it off this object"); hoverSource: clearMouse }
        }
    }

    Item {
        Layout.fillWidth: true
        implicitHeight: 26

        UiTextBox {
            id: textBox
            visible: cell.kind === "number" || cell.kind === "text"
            width: parent.width
            numeric: cell.kind === "number"
            placeholder: cell.kind === "number" ? qsTranslate("Application", "not set") : ""
            value: cell.entry.value !== undefined ? String(cell.entry.value) : ""
            onCommitted: function(text) { hircEditorBackend.setField(cell.entry.target, text) }
        }
        UiSelectBox {
            visible: cell.kind === "select"
            width: parent.width
            options: cell.entry.options || []
            value: cell.entry.value
            onPicked: function(value) { hircEditorBackend.setField(cell.entry.target, value) }
        }
        UiCheckLabel {
            visible: cell.kind === "check"
            width: parent.width
            text: cell.entry.label || ""
            checked: cell.entry.value === true
            onToggledByUser: function(on) { hircEditorBackend.setField(cell.entry.target, on) }
        }
        TextEdit {
            visible: cell.kind === "value"
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width
            text: cell.entry.value !== undefined ? String(cell.entry.value) : ""
            readOnly: true
            selectByMouse: true
            color: Theme.textPrimary
            font.family: Theme.fontFamily
            font.pixelSize: 13
            wrapMode: TextEdit.Wrap
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: cell.entry.edited === true && (cell.entry.was || "") !== ""
        spacing: 6
        Text {
            Layout.fillWidth: true
            Layout.maximumWidth: implicitWidth
            text: cell.entry.was || ""
            color: Theme.primaryAccent
            font.family: Theme.fontFamily
            font.pixelSize: 11
            elide: Text.ElideRight
        }
        Text {
            text: "↺"
            color: resetMouse.containsMouse ? Theme.primaryAccent : Theme.textMuted
            font.family: Theme.fontFamilySymbols
            font.pixelSize: 13
            UiMouseArea {
                id: resetMouse
                anchors.fill: parent
                anchors.margins: -4
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: hircEditorBackend.resetField(cell.entry.target)
            }
            UiTipArea { text: qsTranslate("Application", "Back to the game's value"); hoverSource: resetMouse }
        }
        Item { Layout.fillWidth: true }
    }
    Text {
        Layout.fillWidth: true
        visible: (cell.entry.note || "") !== ""
        text: cell.entry.note || ""
        color: Theme.textFaint
        font.family: Theme.fontFamily
        font.pixelSize: 11
        wrapMode: Text.WordWrap
    }
}
