import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: importWizard
    cardWidth: 700
    cardHeight: Math.min(650, height - 20)
    cardBorderWidth: 0
    // Esc and a click outside cancel the wizard as its Cancel does, except while it imports.
    onDismissed: if (!isImporting) cancelWizard()
    objectName: "importWizard"

    signal browseFilesRequested(string mode)
    signal browseFolderRequested(string mode)
    signal browseThumbnailRequested()
    signal createModRequested(var wizardData)
    signal wizardCancelled()

    property int currentPage: 1
    property string importMode: "pck_file"
    property var selectedFiles: []
    property string selectedFolder: ""
    onImportModeChanged: {
        selectedFiles = []
        selectedFolder = ""
    }
    property string thumbnailPath: ""

    property string modName: ""
    property string modAuthor: ""
    property string modVersion: "1.0.0"
    property string modDescription: ""

    property string detectedFilesSummary: ""

    property bool isImporting: false
    property int importPercent: 0
    property string importStatus: ""

    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 5
        radius: 20
        color: Theme.withAlpha(Theme.shadow, 0.25)
        z: -1
    }

    Column {
        anchors.fill: parent
        anchors.margins: 25
        spacing: 15

        Text {
            text: qsTranslate("Application", "Import Existing Mod")
            color: Theme.accent
            font.family: Theme.fontFamilyWizardTitle
            font.pixelSize: 28
            font.letterSpacing: 2
            font.bold: false
            renderType: Text.NativeRendering
            font.hintingPreference: Font.PreferNoHinting
        }

        Text {
            text: qsTranslate("Application", "Convert PCK or WEM files to %1 mod package").arg(modFileExt)
            color: Theme.textDescription
            font.family: Theme.fontFamily
            font.pixelSize: 14
        }

        Row {
            spacing: 10
            anchors.horizontalCenter: parent.horizontalCenter

            Repeater {
                model: 4
                Rectangle {
                    width: 120
                    height: 6
                    radius: 3
                    color: index < currentPage ? Theme.accent : Theme.stepInactive

                    Behavior on color { ColorAnimation { duration: 200 } }
                }
            }
        }

        Rectangle {
            width: parent.width
            height: 1
            color: Theme.border
        }

        Item {
            width: parent.width
            height: parent.height - 180

            Column {
                anchors.fill: parent
                spacing: 15
                visible: currentPage === 1 && !isImporting

                Text {
                    text: qsTranslate("Application", "Step 1: Select Import Mode")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    font.bold: false
                }

                Text {
                    text: qsTranslate("Application", "What type of mod files do you have?")
                    color: Theme.textLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                }

                Column {
                    spacing: 12
                    width: parent.width

                    ModeOption {
                        chosen: importMode === "pck_file"
                        label: qsTranslate("Application", "Single PCK file (modded game archive)")
                        onPicked: importMode = "pck_file"
                    }

                    ModeOption {
                        chosen: importMode === "pck_folder"
                        label: qsTranslate("Application", "Folder containing PCK files")
                        onPicked: importMode = "pck_folder"
                    }

                    ModeOption {
                        chosen: importMode === "wem_file"
                        label: qsTranslate("Application", "Single WEM file (audio replacement)")
                        onPicked: importMode = "wem_file"
                    }

                    ModeOption {
                        chosen: importMode === "wem_folder"
                        label: qsTranslate("Application", "Folder containing WEM files")
                        onPicked: importMode = "wem_folder"
                    }

                    Rectangle {
                        width: parent.width
                        height: pckWarningColumn.implicitHeight + 20
                        radius: 10
                        color: Theme.errorBox
                        border.color: Theme.error
                        border.width: 1
                        visible: importMode === "pck_file" || importMode === "pck_folder"

                        Column {
                            id: pckWarningColumn
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4

                            Text {
                                text: qsTranslate("Application", "Warning")
                                color: Theme.error
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                font.bold: true
                            }

                            Text {
                                text: qsTranslate("Application", "PCK files must match the current game version. Using PCK files from a different game version will cause issues. If you don't know what you're doing, use the WEM file option.")
                                color: Theme.errorText
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                width: parent.width
                                wrapMode: Text.WordWrap
                                lineHeight: 1.2
                            }
                        }
                    }
                }
            }

            Column {
                anchors.fill: parent
                spacing: 15
                visible: currentPage === 2 && !isImporting

                Text {
                    text: qsTranslate("Application", "Step 2: Select Files")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    font.bold: false
                }

                Row {
                    width: parent.width
                    spacing: 10

                    Text {
                        text: importMode.indexOf("folder") >= 0 ? qsTranslate("Application", "Folder:") : qsTranslate("Application", "Files:")
                        color: Theme.textLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                        anchors.verticalCenter: parent.verticalCenter
                        width: 60
                    }

                    Rectangle {
                        width: parent.width - 170
                        height: 40
                        radius: 8
                        color: Theme.field
                        border.color: Theme.border
                        border.width: 1

                        Text {
                            anchors.fill: parent
                            anchors.margins: 10
                            text: {
                                if (importMode.indexOf("folder") >= 0)
                                    return selectedFolder || qsTranslate("Application", "No folder selected")
                                if (selectedFiles.length === 0)
                                    return qsTranslate("Application", "No files selected")
                                if (selectedFiles.length === 1)
                                    return qsTranslate("Application", "%1 file selected").arg(selectedFiles.length)
                                return qsTranslate("Application", "%1 files selected").arg(selectedFiles.length)
                            }
                            color: selectedFiles.length > 0 || selectedFolder ? Theme.text : Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            elide: Text.ElideMiddle
                            verticalAlignment: Text.AlignVCenter
                        }
                    }

                    UiButton {
                        implicitWidth: 90
                        implicitHeight: 40
                        text: qsTranslate("Application", "Browse")
                        hoverColor: Theme.accent
                        pressedColor: Theme.accent
                        fontSize: Theme.fontSizeSmall
                        hoverScale: 1.03
                        allowDuringWrite: true
                        onClicked: {
                            if (importMode.indexOf("folder") >= 0) {
                                browseFolderRequested(importMode)
                            } else {
                                browseFilesRequested(importMode)
                            }
                        }
                    }
                }

                Text {
                    text: qsTranslate("Application", "Selected files:")
                    color: Theme.textLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                }

                Rectangle {
                    width: parent.width
                    height: 200
                    radius: 10
                    color: Theme.field
                    border.color: Theme.border
                    border.width: 1

                    ListView {
                        id: fileListView
                        anchors.fill: parent
                        anchors.margins: 10
                        clip: true
                        model: selectedFiles

                        delegate: Text {
                            text: modelData
                            color: Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            elide: Text.ElideMiddle
                            width: fileListView.width
                        }

                        Text {
                            anchors.centerIn: parent
                            text: qsTranslate("Application", "No files selected")
                            color: Theme.textPlaceholder
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            visible: selectedFiles.length === 0
                        }
                    }
                }
            }

            Column {
                anchors.fill: parent
                spacing: 15
                visible: currentPage === 3 && !isImporting

                Text {
                    text: qsTranslate("Application", "Step 3: Review Detected Files")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    font.bold: false
                }

                Text {
                    text: qsTranslate("Application", "The following files will be included in the mod:")
                    color: Theme.textLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                }

                Rectangle {
                    width: parent.width
                    height: 280
                    radius: 10
                    color: Theme.field
                    border.color: Theme.border
                    border.width: 1

                    ScrollView {
                        anchors.fill: parent
                        anchors.margins: 15
                        clip: true

                        TextArea {
                            id: detectedFilesText
                            selectByMouse: true
                            text: detectedFilesSummary
                            color: Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            readOnly: true
                            wrapMode: Text.Wrap
                            background: Rectangle { color: "transparent" }
                        }
                    }
                }
            }

            Column {
                anchors.fill: parent
                spacing: 12
                visible: currentPage === 4 && !isImporting

                Text {
                    text: qsTranslate("Application", "Step 4: Mod Information")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    font.bold: false
                }

                Text {
                    text: qsTranslate("Application", "Enter information about this mod:")
                    color: Theme.textLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                }

                Rectangle {
                    width: parent.width
                    height: 300
                    radius: 10
                    color: Theme.inset

                    Column {
                        anchors.fill: parent
                        anchors.margins: 15
                        spacing: 12

                        Row {
                            width: parent.width
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Name:*")
                                color: Theme.textLabel
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                width: 80
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Rectangle {
                                width: parent.width - 90
                                height: 35
                                radius: 6
                                color: Theme.field
                                border.color: Theme.border

                                TextInput {
                                    id: nameInput
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    selectByMouse: true
                                    clip: true
                                    onTextChanged: modName = text

                                    Text {
                                        anchors.fill: parent
                                        text: qsTranslate("Application", "My Awesome Mod")
                                        color: Theme.textPlaceholder
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        visible: !nameInput.text && !nameInput.activeFocus
                                    }
                                }
                            }
                        }

                        Row {
                            width: parent.width
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Author:*")
                                color: Theme.textLabel
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                width: 80
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Rectangle {
                                width: parent.width - 90
                                height: 35
                                radius: 6
                                color: Theme.field
                                border.color: Theme.border

                                TextInput {
                                    id: authorInput
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    selectByMouse: true
                                    clip: true
                                    onTextChanged: modAuthor = text

                                    Text {
                                        anchors.fill: parent
                                        text: qsTranslate("Application", "Your Name")
                                        color: Theme.textPlaceholder
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        visible: !authorInput.text && !authorInput.activeFocus
                                    }
                                }
                            }
                        }

                        Row {
                            width: parent.width
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Version:")
                                color: Theme.textLabel
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                width: 80
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Rectangle {
                                width: 100
                                height: 35
                                radius: 6
                                color: Theme.field
                                border.color: Theme.border

                                TextInput {
                                    id: versionInput
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    text: "1.0.0"
                                    selectByMouse: true
                                    clip: true
                                    onTextChanged: modVersion = text
                                }
                            }
                        }

                        Column {
                            width: parent.width
                            spacing: 5

                            Text {
                                text: qsTranslate("Application", "Description:")
                                color: Theme.textLabel
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                            }

                            Rectangle {
                                width: parent.width
                                height: 60
                                radius: 6
                                color: Theme.field
                                border.color: Theme.border

                                TextInput {
                                    id: descriptionInput
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    selectByMouse: true
                                    clip: true
                                    wrapMode: Text.Wrap
                                    onTextChanged: modDescription = text

                                    Text {
                                        anchors.fill: parent
                                        text: qsTranslate("Application", "Describe what this mod does...")
                                        color: Theme.textPlaceholder
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        visible: !descriptionInput.text && !descriptionInput.activeFocus
                                    }
                                }
                            }
                        }

                        Row {
                            width: parent.width
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Thumbnail:")
                                color: Theme.textLabel
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                width: 80
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Rectangle {
                                width: parent.width - 180
                                height: 35
                                radius: 6
                                color: Theme.field
                                border.color: Theme.border

                                Text {
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    text: thumbnailPath ? thumbnailPath.split("/").pop() : qsTranslate("Application", "Optional - Browse for image")
                                    color: thumbnailPath ? Theme.text : Theme.textPlaceholder
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    elide: Text.ElideMiddle
                                    verticalAlignment: Text.AlignVCenter
                                }
                            }

                            UiButton {
                                implicitWidth: 80
                                implicitHeight: 35
                                text: qsTranslate("Application", "Browse")
                                hoverColor: Theme.accent
                                pressedColor: Theme.accent
                                fontSize: Theme.fontSizeSmall
                                hoverScale: 1.03
                                allowDuringWrite: true
                                onClicked: browseThumbnailRequested()
                            }
                        }
                    }
                }

                Text {
                    text: qsTranslate("Application", "* Required fields")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                }
            }

            Column {
                anchors.fill: parent
                spacing: 20
                visible: isImporting

                Item { width: 1; height: 40 }

                Text {
                    text: qsTranslate("Application", "Importing Mod...")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 22
                    anchors.horizontalCenter: parent.horizontalCenter
                }

                Column {
                    width: parent.width
                    spacing: 12

                    Rectangle {
                        width: parent.width
                        height: 8
                        radius: 4
                        color: Theme.field

                        Rectangle {
                            width: parent.width * (importPercent / 100)
                            height: parent.height
                            radius: 4
                            color: Theme.accent
                            Behavior on width { NumberAnimation { duration: 200 } }
                        }
                    }

                    Text {
                        text: importPercent + "%"
                        color: Theme.accent
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        anchors.horizontalCenter: parent.horizontalCenter
                    }
                }

                Text {
                    text: importStatus
                    color: Theme.textLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideMiddle
                }
            }
        }

        Rectangle {
            width: parent.width
            height: 1
            color: Theme.border
            visible: !isImporting
        }

        Row {
            anchors.right: parent.right
            spacing: 10
            visible: !isImporting

            UiButton {
                visible: currentPage > 1
                implicitWidth: 100
                implicitHeight: 40
                text: qsTranslate("Application", "< Back")
                buttonColor: Theme.page
                hoverColor: Theme.page
                pressedColor: Theme.page
                textColor: Theme.text
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: goBack()
            }

            UiButton {
                visible: currentPage < 4
                implicitWidth: 100
                implicitHeight: 40
                text: qsTranslate("Application", "Next >")
                hoverColor: Theme.accent
                pressedColor: Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: goNext()
            }

            UiButton {
                visible: currentPage === 4
                implicitWidth: 130
                implicitHeight: 40
                text: qsTranslate("Application", "Create Mod")
                hoverColor: Theme.accent
                pressedColor: Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                onClicked: finishWizard()
            }

            UiButton {
                implicitWidth: 100
                implicitHeight: 40
                text: qsTranslate("Application", "Cancel")
                buttonColor: Theme.accentDisabled
                hoverColor: Theme.accentDisabled
                pressedColor: Theme.accentDisabled
                textColor: Theme.text
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: cancelWizard()
            }
        }
    }

    function show() {
        visible = true
        resetWizard()
    }

    function resetWizard() {
        currentPage = 1
        importMode = "pck_file"
        selectedFiles = []
        selectedFolder = ""
        thumbnailPath = ""
        modName = ""
        modAuthor = ""
        modVersion = "1.0.0"
        modDescription = ""
        detectedFilesSummary = ""
        isImporting = false
        importPercent = 0
        importStatus = ""

        if (nameInput) nameInput.text = ""
        if (authorInput) authorInput.text = ""
        if (versionInput) versionInput.text = "1.0.0"
        if (descriptionInput) descriptionInput.text = ""
    }

    function goBack() {
        if (currentPage > 1) {
            currentPage--
        }
    }

    function goNext() {
        if (currentPage === 2 && selectedFiles.length === 0) {
            return
        }

        if (currentPage === 2) {
            var summary = qsTranslate("Application", "Files to be included in the mod:") + "\n\n"
            for (var i = 0; i < selectedFiles.length; i++) {
                summary += "  - " + selectedFiles[i] + "\n"
            }
            summary += "\n" + (selectedFiles.length !== 1 ? qsTranslate("Application", "Total: %1 files") : qsTranslate("Application", "Total: %1 file")).arg(selectedFiles.length)
            detectedFilesSummary = summary
        }

        if (currentPage < 4) {
            currentPage++
        }
    }

    function finishWizard() {
        if (!modName || modName.trim() === "") {
            return
        }
        if (!modAuthor || modAuthor.trim() === "") {
            return
        }

        var wizardData = {
            "importMode": importMode,
            "selectedFiles": selectedFiles,
            "selectedFolder": selectedFolder,
            "modName": modName.trim(),
            "modAuthor": modAuthor.trim(),
            "modVersion": modVersion.trim() || "1.0.0",
            "modDescription": modDescription.trim(),
            "thumbnailPath": thumbnailPath
        }

        createModRequested(wizardData)
    }

    function cancelWizard() {
        wizardCancelled()
        hide()
    }

    function setSelectedFiles(files) {
        selectedFiles = files
    }

    function setSelectedFolder(folder, files) {
        selectedFolder = folder
        selectedFiles = files
    }

    function setThumbnailPath(path) {
        thumbnailPath = path
    }

    function startImporting() {
        isImporting = true
        importPercent = 0
        importStatus = qsTranslate("Application", "Starting...")
    }

    function finishImporting() {
        isImporting = false
        hide()
    }

    // One kind of import: a card with a radio dot, outlined with the accent while it is the one chosen.
    component ModeOption: Rectangle {
        id: option

        property bool chosen: false
        property string label: ""
        signal picked()

        width: parent.width
        height: 50
        radius: 10
        color: option.chosen ? Theme.optionSelected : Theme.inset
        border.color: option.chosen ? Theme.accent : "transparent"
        border.width: 2

        Row {
            anchors.fill: parent
            anchors.margins: 15
            spacing: 15

            Rectangle {
                width: 20
                height: 20
                radius: 10
                anchors.verticalCenter: parent.verticalCenter
                color: option.chosen ? Theme.accent : Theme.controlOff
                border.color: Theme.accent
                border.width: 2

                Rectangle {
                    anchors.centerIn: parent
                    width: 10
                    height: 10
                    radius: 5
                    color: Theme.page
                    visible: option.chosen
                }
            }

            Text {
                text: option.label
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 16
                anchors.verticalCenter: parent.verticalCenter
            }
        }

        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: option.picked()
        }
    }
}
