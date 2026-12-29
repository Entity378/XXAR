import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The form both pages export the mod with, which keeps what was typed until fill() puts another mod in.
UiOverlayDialog {
    id: exportDialog

    // The changes of the page it opens over always go in the package, and a box takes along those of the other page.
    readonly property bool fromHircEditor: mainWindow.currentTab === 5
    readonly property int otherChangesCount: fromHircEditor ? audioBrowserBackend.changesCount : mainWindow.hircChangesCount
    // Light fields over the Browser and dark ones over the HIRC editor, to tell them apart.
    readonly property color fieldColor: fromHircEditor ? Theme.window : Theme.card
    readonly property color fieldBorderColor: fromHircEditor ? Theme.editorBorder : Theme.card
    readonly property color hintColor: fromHircEditor ? Theme.textMuted : Theme.textHint
    readonly property string activeGame: gameShort
    onActiveGameChanged: fill()

    cardWidth: Math.min(500, width - 60)
    cardHeight: Math.min(otherChangesCount > 0 ? 570 : 550, height - 20)
    cardRadius: Theme.radiusLarge
    cardBorderColor: Theme.card
    onDismissed: hide()
    z: 2001

    Connections {
        target: modPackageBackend
        function onModMetadataChanged() { exportDialog.fill() }
    }

    function fill() {
        var metadata = modPackageBackend.modMetadata
        nameField.text = metadata.name || ""
        authorField.text = metadata.author || ""
        versionField.text = metadata.version || "1.0.0"
        descriptionInput.text = metadata.description || ""
        thumbnailField.text = metadata.thumbnail || ""
    }

    function open() {
        otherChangesCheck.checked = true
        visible = true
        closing = false
        nameField.input.forceActiveFocus()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 12

        Text {
            text: qsTranslate("Application", "Mod Package Metadata")
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeNormal
            font.bold: true
            Layout.fillWidth: true
        }

        FieldLabel { text: qsTranslate("Application", "Name*:") }
        Field {
            id: nameField
            Layout.fillWidth: true
            placeholder: qsTranslate("Application", "My Awesome Mod")
        }

        FieldLabel { text: qsTranslate("Application", "Author*:") }
        Field {
            id: authorField
            Layout.fillWidth: true
            placeholder: qsTranslate("Application", "Your Name")
        }

        FieldLabel { text: qsTranslate("Application", "Version:") }
        Field {
            id: versionField
            Layout.fillWidth: true
            text: "1.0.0"
        }

        FieldLabel { text: qsTranslate("Application", "Description:") }
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: 100
            Layout.maximumHeight: 100
            color: exportDialog.fieldColor
            border.color: exportDialog.fieldBorderColor
            radius: Theme.radiusMedium

            TextEdit {
                id: descriptionInput
                anchors.fill: parent
                anchors.margins: 14
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                wrapMode: TextEdit.Wrap
                selectByMouse: true
                clip: true

                FieldLabel {
                    anchors.fill: parent
                    color: exportDialog.hintColor
                    text: qsTranslate("Application", "Describe what your mod does...")
                    visible: !descriptionInput.text && !descriptionInput.activeFocus
                }
            }
        }

        FieldLabel { text: qsTranslate("Application", "Thumbnail:") }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Field {
                id: thumbnailField
                Layout.fillWidth: true
                input.readOnly: true
                placeholder: qsTranslate("Application", "Optional: Select thumbnail image")
            }

            UiButton {
                allowDuringWrite: true
                text: qsTranslate("Application", "Browse")
                onClicked: {
                    var path = modPackageBackend.browseThumbnail()
                    if (path !== "")
                        thumbnailField.text = path
                }
            }
        }

        UiOptionCheck {
            id: otherChangesCheck
            visible: exportDialog.otherChangesCount > 0
            text: (exportDialog.fromHircEditor ? qsTranslate("Application", "Include the Browser's changes (%1)")
                                               : qsTranslate("Application", "Include the HIRC Editor's changes (%1)")).arg(exportDialog.otherChangesCount)
            checked: true
            allowDuringWrite: true
            tick.fill: exportDialog.fieldColor
        }

        Item {
            visible: !otherChangesCheck.visible
            Layout.fillHeight: true
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.spacingSmall

            Item { Layout.fillWidth: true }

            UiButton {
                allowDuringWrite: true
                text: qsTranslate("Application", "Cancel")
                buttonColor: Theme.accentDisabled
                hoverColor: Theme.accentDisabledHover
                pressedColor: Theme.accentDisabledPressed
                onClicked: exportDialog.hide()
            }

            UiButton {
                text: qsTranslate("Application", "Create Package")
                enabled: nameField.text.trim() !== "" && authorField.text.trim() !== ""
                onClicked: {
                    var withOtherChanges = exportDialog.otherChangesCount > 0 && otherChangesCheck.checked
                    var withBrowserChanges = !exportDialog.fromHircEditor || withOtherChanges
                    var withHircChanges = exportDialog.fromHircEditor || withOtherChanges
                    modPackageBackend.exportMod(nameField.text.trim(), authorField.text.trim(), versionField.text.trim() || "1.0.0",
                                                descriptionInput.text.trim(), thumbnailField.text, withBrowserChanges, withHircChanges)
                    exportDialog.hide()
                }
            }
        }
    }

    component FieldLabel: Text {
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fontSizeSmall
    }

    component Field: Rectangle {
        property alias input: fieldInput
        property alias text: fieldInput.text
        property string placeholder: ""

        height: Theme.buttonHeight
        color: exportDialog.fieldColor
        border.color: exportDialog.fieldBorderColor
        radius: Theme.radiusMedium

        TextInput {
            id: fieldInput
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            verticalAlignment: Text.AlignVCenter
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            selectByMouse: true
            clip: true

            FieldLabel {
                anchors.fill: parent
                verticalAlignment: Text.AlignVCenter
                color: exportDialog.hintColor
                text: placeholder
                visible: !fieldInput.text && (fieldInput.readOnly || !fieldInput.activeFocus)
            }
        }
    }
}
