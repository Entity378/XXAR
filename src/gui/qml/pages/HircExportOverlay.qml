import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiDialogFrame {
    id: overlay

    property string thumbnailPath: ""

    title: qsTranslate("Application", "Export as Mod Package")
    cardWidth: 520

    FormField { id: nameField; label: qsTranslate("Application", "Name *") }
    FormField { id: authorField; label: qsTranslate("Application", "Author *"); placeholder: qsTranslate("Application", "Your name") }
    FormField { id: versionField; label: qsTranslate("Application", "Version"); initial: "1.0.0" }
    FormField { id: descriptionField; label: qsTranslate("Application", "Description") }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text { text: qsTranslate("Application", "Thumbnail"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Rectangle {
                id: thumbnailBox
                Layout.fillWidth: true
                Layout.preferredHeight: 34
                radius: 10
                color: Theme.window
                border.width: 1
                border.color: Theme.editorBorder
                Text {
                    anchors.fill: parent
                    anchors.leftMargin: 9
                    anchors.rightMargin: 9
                    verticalAlignment: Text.AlignVCenter
                    text: overlay.thumbnailPath !== "" ? overlay.thumbnailPath : qsTranslate("Application", "None")
                    color: overlay.thumbnailPath !== "" ? Theme.text : Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    elide: Text.ElideMiddle
                }
            }
            UiButton {
                Layout.preferredHeight: thumbnailBox.height
                allowDuringWrite: true
                text: qsTranslate("Application", "Browse…")
                buttonColor: Theme.card
                hoverColor: Theme.cardHover
                pressedColor: Theme.cardPressed
                textColor: Theme.text
                onClicked: {
                    var path = hircEditorBackend.browseThumbnail()
                    if (path !== "")
                        overlay.thumbnailPath = path
                }
            }
        }
    }

    UiCheckLabel {
        id: browserChangesCheck
        visible: audioBrowserBackend.changesCount > 0
        fontSize: 13
        checked: true
        allowDuringWrite: true
        text: qsTranslate("Application", "Include the Browser's changes (%1)").arg(audioBrowserBackend.changesCount)
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Item { Layout.fillWidth: true }
        UiButton {
            allowDuringWrite: true
            text: qsTranslate("Application", "Cancel")
            buttonColor: Theme.card
            hoverColor: Theme.cardHover
            pressedColor: Theme.cardPressed
            textColor: Theme.text
            onClicked: overlay.close()
        }
        UiButton {
            text: qsTranslate("Application", "Create Package")
            enabled: nameField.text.trim() !== "" && authorField.text.trim() !== ""
            onClicked: {
                overlay.close()
                modPackageBackend.exportMod(nameField.text.trim(), authorField.text.trim(), versionField.text.trim() || "1.0.0",
                                            descriptionField.text.trim(), overlay.thumbnailPath, browserChangesCheck.checked, true)
            }
        }
    }

    component FormField: ColumnLayout {
        property string label: ""
        property string placeholder: ""
        property string initial: ""
        property alias text: field.text
        Layout.fillWidth: true
        spacing: 4
        Text { text: parent.label; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
        UiTextBox {
            id: field
            Layout.fillWidth: true
            boxHeight: 34
            fontSize: 13
            color: Theme.window
            radius: 10
            allowDuringWrite: true
            value: parent.initial
            placeholder: parent.placeholder
            // A form keeps what was typed, where the editor's fields go back to the model's value.
            onCommitted: function(typed) { value = typed }
        }
    }
}
