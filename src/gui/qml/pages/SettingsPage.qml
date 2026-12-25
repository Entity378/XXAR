import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Effects
import "../app"
import "../components"
import "../dialogs"

Item {
    id: settingsPage
    objectName: "settingsPage"

    signal browseGameDirectoryRequested()
    signal autoDetectRequested()
    signal browseModsDirectoryRequested()
    signal resetModsDirectoryRequested()
    signal saveSettingsRequested(string gamePath)
    signal targetGameChangeRequested(string gameId)
    signal modCreationModeToggled(bool enabled)
    signal checkAudioToolsRequested()
    signal runAudioToolsSetupRequested()
    signal checkForUpdatesRequested()
    signal downloadUpdateRequested()
    signal restartRequested()
    signal githubTokenSaved(string token)
    signal testUpdateDialogRequested()
    signal redoTutorialRequested()
    signal languageChangeRequested(string langCode)
    signal uiScaleSelected(real scale)
    signal hircEditorToggled(bool enabled)
    signal autoCheckUpdatesToggled(bool enabled)

    property string gameDirectory: ""
    property string gameDataFolderName: gameDataFolder
    property string targetGameId: ""
    property string currentLanguage: "en"
    property real uiScale: 1.0
    property string modsDirectory: ""
    property string defaultModsDirectory: ""
    property bool modCreationEnabled: false
    property bool audioToolsInstalled: false
    property bool isInstallingAudioTools: false
    property int audioToolsPercent: 0
    property bool isAutoDetecting: false
    property bool gameBananaThumbnailsEnabled: false
    property bool horizontalGameSwapEnabled: false
    property bool gameBananaThumbnailWarningHidden: false

    property bool isCheckingUpdates: false
    property bool isDownloadingUpdate: false
    property bool updateAvailable: false
    property bool updateManualOnly: false
    property string latestVersion: ""
    property int downloadPercent: 0
    property bool updateDownloaded: false
    property bool autoCheckUpdatesEnabled: true
    property bool devMode: false
    property bool hircEditorEnabled: false
    property string githubToken: ""

    property int currentCategory: 0

    MessageDialog {
        id: thumbnailConfirmDialog
        parent: Overlay.overlay
        title: qsTranslate("Application", "Enable Thumbnails?")
        message: qsTranslate("Application", "Enabling thumbnails will make API calls to GameBanana per thumbnail. GameBanana limits you to 250 requests every hour.\n\nExceeding this rate limit will temporarily block you from viewing mods for 1 hour. Are you sure you want to enable this feature?")
        confirmText: qsTranslate("Application", "Enable")
        cancelText: qsTranslate("Application", "Cancel")
        isConfirmation: true
        showCheckbox: true
        checkboxText: qsTranslate("Application", "Don't show this again")
        isChecked: false

        onConfirmed: {
            settingsPage.gameBananaThumbnailsEnabled = true
            if (isChecked) {
                settingsPage.gameBananaThumbnailWarningHidden = true
            }
        }
    }

    UiPageFrame {
        radius: 36.44

        Item {
            id: categoryBar
            anchors.top: parent.top
            anchors.topMargin: 20
            anchors.horizontalCenter: parent.horizontalCenter
            height: 44
            width: tabRow.width

            Rectangle {
                id: slidingPill
                y: 0
                height: 44
                radius: 22
                color: Theme.accent

                property var tabWidths: []

                function updatePosition() {
                    if (tabWidths.length === 0) return
                    var xPos = 0
                    for (var i = 0; i < currentCategory; i++) {
                        xPos += tabWidths[i] + 8
                    }
                    x = xPos
                    width = tabWidths[currentCategory] || 0
                }

                Behavior on x { NumberAnimation { duration: 250; easing.type: Easing.OutCubic } }
                Behavior on width { NumberAnimation { duration: 250; easing.type: Easing.OutCubic } }
            }

            Row {
                id: tabRow
                spacing: 8

                Repeater {
                    id: tabRepeater
                    model: [qsTranslate("Application", "General"), qsTranslate("Application", "Mod Creation"), qsTranslate("Application", "App")]

                    Item {
                        width: tabLabel.implicitWidth + 48
                        height: 44

                        Rectangle {
                            anchors.fill: parent
                            radius: 22
                            color: Theme.button
                            opacity: tabMouse.containsMouse && currentCategory !== index ? 1.0 : 0.0
                            Behavior on opacity { NumberAnimation { duration: 100 } }
                        }

                        Text {
                            id: tabLabel
                            anchors.centerIn: parent
                            text: modelData
                            color: currentCategory === index ? Theme.textOnAccent : Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: 18
                            Behavior on color { ColorAnimation { duration: 200; easing.type: Easing.OutCubic } }
                        }

                        MouseArea {
                            id: tabMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                currentCategory = index
                                scrollArea.contentY = 0
                            }
                        }

                        Component.onCompleted: {
                            var widths = slidingPill.tabWidths.slice()
                            widths[index] = width
                            slidingPill.tabWidths = widths
                            slidingPill.updatePosition()
                        }
                    }
                }
            }

            onWidthChanged: slidingPill.updatePosition()

            Connections {
                target: settingsPage
                function onCurrentCategoryChanged() { slidingPill.updatePosition() }
            }
        }

        Flickable {
            id: scrollArea
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: categoryBar.bottom
            anchors.bottom: parent.bottom
            anchors.leftMargin: 30
            anchors.rightMargin: 30
            anchors.topMargin: 15
            anchors.bottomMargin: 30
            clip: true
            contentHeight: settingsContent.height
            boundsBehavior: Flickable.DragOverBounds
            flickDeceleration: 5000
            maximumFlickVelocity: 2500

            ScrollBar.vertical: UiScrollBar {
                anchors.right: parent.right
                anchors.rightMargin: 0
            }

            Column {
                id: settingsContent
                width: parent.width
                spacing: 30

                Rectangle {
                    width: parent.width
                    height: languageContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 0

                    Column {
                        id: languageContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Language")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                            text: qsTranslate("Application", "Select the display language for %1.").arg(appName)
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        UiComboBox {
                            id: languageCombo
                            allowDuringWrite: true
                            width: 250
                            height: Theme.buttonHeight
                            model: translationManager ? translationManager.availableLanguages : []
                            textRole: "name"

                            currentIndex: {
                                if (!translationManager) return 0
                                var langs = translationManager.availableLanguages
                                for (var i = 0; i < langs.length; i++) {
                                    if (langs[i].code === settingsPage.currentLanguage) return i
                                }
                                return 0
                            }

                            property bool selectedIncomplete: translationManager ? translationManager.isIncomplete(settingsPage.currentLanguage) : false

                            onActivated: {
                                var selectedLang = translationManager.availableLanguages[index]
                                settingsPage.currentLanguage = selectedLang.code
                                languageChangeRequested(selectedLang.code)
                                selectedIncomplete = translationManager.isIncomplete(selectedLang.code)
                            }
                        }

                        Rectangle {
                            width: parent.width
                            height: languageWarningColumn.implicitHeight + 20
                            radius: 10
                            color: Theme.noticeBox
                            border.color: Theme.notice
                            border.width: 1
                            visible: languageCombo.selectedIncomplete

                            Column {
                                id: languageWarningColumn
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 4

                                Text {
                                    text: qsTranslate("Application", "Warning")
                                    color: Theme.notice
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                    font.bold: true
                                }

                                Text {
                                    text: qsTranslate("Application", "This translation is incomplete. Some text may appear in English.")
                                    color: Theme.noticeText
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                    width: parent.width
                                    wrapMode: Text.WordWrap
                                    lineHeight: 1.2
                                }

                                Item {
                                    width: helpLink.implicitWidth
                                    height: helpLink.implicitHeight

                                    Text {
                                        id: helpLink
                                        text: qsTranslate("Application", "Want to help?")
                                        color: helpArea.containsMouse ? Theme.text : Theme.accent
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 12
                                        font.underline: helpArea.containsMouse
                                    }

                                    MouseArea {
                                        id: helpArea
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: mainWindow.showAlertDialog(
                                            qsTranslate("Application", "Help Translate %1!").arg(appName),
                                            qsTranslate("Application", "I need your help to translate %1 to more languages!\n\nIf you're interested in translating, reach out to:\n\nDiscord: Entity378\n\nOr open an issue on the GitHub repo.\n\nI only speak English and Italian.").arg(appName),
                                            "help-translate"
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: uiScaleContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 0
                    Behavior on height { NumberAnimation { duration: 350; easing.type: Easing.OutBack; easing.overshoot: 1.5 } }

                    Column {
                        id: uiScaleContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "UI Scale")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Row {
                            width: parent.width
                            spacing: 16

                            UiSlider {
                                id: uiScaleSlider
                                trackColor: Theme.withAlpha(Theme.text, 0.1)
                                handleSize: 20
                                handleOverhang: 10
                                allowDuringWrite: true
                                from: 0.50
                                to: 1.50
                                stepSize: 0.05
                                value: settingsPage.uiScale
                                width: parent.width - scaleLabel.width - 16
                                topPadding: 12
                                bottomPadding: 12

                                onMoved: settingsPage.uiScale = value

                                onPressedChanged: {
                                    if (!pressed) {
                                        settingsPage.uiScaleSelected(value)
                                    }
                                }
                            }

                            Text {
                                id: scaleLabel
                                text: Math.round(settingsPage.uiScale * 100) + "%"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                                font.bold: false
                                anchors.verticalCenter: uiScaleSlider.verticalCenter
                                width: 48
                            }
                        }

                        Text {
                            text: qsTranslate("Application", "Requires restart to apply.")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        Item {
                            width: parent.width
                            height: scaleWarningShown ? scaleWarningRectangle.implicitHeight : 0
                            clip: true
                            property bool scaleWarningShown: settingsPage.uiScale < 0.75 || settingsPage.uiScale > 1.10

                            Rectangle {
                                id: scaleWarningRectangle
                                width: parent.width
                                implicitHeight: scaleWarningColumn.implicitHeight + 20
                                radius: 10
                                color: Theme.warningBox
                                border.color: Theme.notice
                                border.width: 1

                                Column {
                                    id: scaleWarningColumn
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 10
                                    spacing: 4

                                    Text {
                                        text: qsTranslate("Application", "Warning")
                                        color: Theme.notice
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 13
                                        font.bold: true
                                    }

                                    Text {
                                        text: qsTranslate("Application", "Extreme scale values may cause UI elements to overlap or get cut off.")
                                        color: Theme.noticeText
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
                }

                Rectangle {
                    width: parent.width
                    height: gameDirContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 0

                    Column {
                        id: gameDirContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Game Directory")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Row {
                            id: gameTargetPills
                            spacing: 8
                            visible: (typeof supportedGames !== "undefined") && supportedGames && supportedGames.length > 1

                            Repeater {
                                model: (typeof supportedGames !== "undefined") ? supportedGames : []

                                delegate: Item {
                                    width: pillLabel.implicitWidth + 28
                                    height: 32

                                    property bool isActive: settingsPage.targetGameId === modelData.id

                                    Rectangle {
                                        anchors.fill: parent
                                        radius: 16
                                        color: parent.isActive ? Theme.accent : Theme.field
                                        border.color: parent.isActive ? Theme.accent : Theme.borderStrong
                                        border.width: 1
                                        scale: pillMouse.pressed ? 0.97 : (pillMouse.containsMouse ? 1.03 : 1.0)
                                        Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }
                                        Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                                    }

                                    Text {
                                        id: pillLabel
                                        anchors.centerIn: parent
                                        text: modelData.shortLabel
                                        color: parent.isActive ? Theme.textOnAccent : Theme.textPill
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 13
                                        font.weight: Font.Medium
                                    }

                                    MouseArea {
                                        id: pillMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        enabled: !settingsPage.isAutoDetecting
                                        onClicked: {
                                            if (settingsPage.targetGameId !== modelData.id) {
                                                settingsPage.targetGameChangeRequested(modelData.id)
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Text {
                            text: qsTranslate("Application", "Select the %1 folder from your game installation.").arg(gameDataFolderName)
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        Row {
                            width: parent.width
                            spacing: 10

                            Rectangle {
                                width: parent.width - browseButton.width - autoDetectButton.width - 20
                                height: 45
                                color: Theme.field
                                radius: 10
                                border.color: Theme.borderStrong
                                border.width: 1

                                TextInput {
                                    id: gameDirInput
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    verticalAlignment: Text.AlignVCenter
                                    selectByMouse: true
                                    clip: true
                                    text: gameDirectory

                                    onTextChanged: {
                                        gameDirectory = text
                                    }

                                    Text {
                                        anchors.fill: parent
                                        verticalAlignment: Text.AlignVCenter
                                        text: qsTranslate("Application", "Path to %1 folder...").arg(gameDataFolderName)
                                        color: Theme.textPlaceholder
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        visible: gameDirInput.text.length === 0
                                    }
                                }
                            }

                            UiButton {
                                id: browseButton
                                implicitHeight: 45
                                implicitWidth: 100
                                text: qsTranslate("Application", "Browse")
                                hoverScale: 1.03
                                hoverColor: Theme.accent
                                pressedColor: Theme.accent
                                allowDuringWrite: true
                                onClicked: browseGameDirectoryRequested()
                            }

                            UiButton {
                                id: autoDetectButton
                                implicitWidth: 145
                                implicitHeight: 45
                                text: settingsPage.isAutoDetecting ? qsTranslate("Application", "Searching...") : qsTranslate("Application", "Auto-Detect")
                                // Only the pill fades while busy, as before: the spinner and the text stay whole.
                                buttonColor: settingsPage.isAutoDetecting ? Theme.withAlpha(Theme.buttonBusy, 0.7) : Theme.accent
                                hoverColor: Theme.accent
                                pressedColor: Theme.accent
                                hoverScale: 1.03
                                busy: settingsPage.isAutoDetecting
                                spinner.size: 16
                                spinner.arcRadius: 6
                                enabled: !settingsPage.isAutoDetecting
                                opacity: 1.0
                                allowDuringWrite: true
                                onClicked: autoDetectRequested()
                            }
                        }

                        Text {
                            id: statusText
                            text: gameDirectory.length > 0 ? qsTranslate("Application", "Game directory set") : qsTranslate("Application", "No game directory configured")
                            color: gameDirectory.length > 0 ? Theme.accentDark : Theme.danger
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: gameBananaThumbnailsContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: gameBananaThumbnailsContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        RowLayout {
                            width: parent.width
                            spacing: 20

                            Column {
                                Layout.fillWidth: true
                                spacing: 5

                                Text {
                                    text: qsTranslate("Application", "GameBanana Thumbnails")
                                    color: Theme.accent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 24
                                    font.weight: Font.Normal
                                }

                                Text {
                                    text: qsTranslate("Application", "Load mod thumbnails from GameBanana. Enabling this uses API calls and may lead to temporary rate limits if overused.")
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    wrapMode: Text.WordWrap
                                    width: parent.width
                                }
                            }

                            UiSwitch {
                                checked: settingsPage.gameBananaThumbnailsEnabled
                                allowDuringWrite: true
                                onClicked: {
                                    if (!settingsPage.gameBananaThumbnailsEnabled) {
                                        if (settingsPage.gameBananaThumbnailWarningHidden) {
                                            settingsPage.gameBananaThumbnailsEnabled = true
                                        } else {
                                            thumbnailConfirmDialog.isChecked = false
                                            thumbnailConfirmDialog.stickerPath = Theme.sticker("confirm")
                                            thumbnailConfirmDialog.visible = true
                                        }
                                    } else {
                                        settingsPage.gameBananaThumbnailsEnabled = false
                                    }
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: enableHorizontalGameSwapContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: enableHorizontalGameSwapContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        RowLayout {
                            width: parent.width
                            spacing: 20

                            Column {
                                Layout.fillWidth: true
                                spacing: 5

                                Text {
                                    text: qsTranslate("Application", "Horizontal Game Swap")
                                    color: Theme.accent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 24
                                    font.weight: Font.Normal
                                }

                                Text {
                                    text: qsTranslate("Application", "Switch games using a horizontal list at the top of %1, similar to XXMI Launcher.").arg(appName)
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    wrapMode: Text.WordWrap
                                    width: parent.width
                                }
                            }

                            UiSwitch {
                                checked: settingsPage.horizontalGameSwapEnabled
                                allowDuringWrite: true
                                onClicked: {
                                    if (!settingsPage.horizontalGameSwapEnabled) {
                                        settingsPage.horizontalGameSwapEnabled = true
                                    } else {
                                        settingsPage.horizontalGameSwapEnabled = false
                                    }
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: modsDirContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 0

                    Column {
                        id: modsDirContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Mods Directory")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                            text: qsTranslate("Application", "Choose where mod files are stored. Leave empty to use the default location.")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        Row {
                            width: parent.width
                            spacing: 10

                            Rectangle {
                                width: parent.width - browseModsButton.width - resetModsButton.width - 20
                                height: 45
                                color: Theme.field
                                radius: 10
                                border.color: Theme.borderStrong
                                border.width: 1

                                TextInput {
                                    id: modsDirInput
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    verticalAlignment: Text.AlignVCenter
                                    selectByMouse: true
                                    clip: true
                                    text: modsDirectory

                                    onTextChanged: {
                                        modsDirectory = text
                                    }

                                    Text {
                                        anchors.fill: parent
                                        verticalAlignment: Text.AlignVCenter
                                        text: defaultModsDirectory.length > 0 ? defaultModsDirectory : qsTranslate("Application", "Default mods directory...")
                                        color: Theme.textPlaceholder
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        visible: modsDirInput.text.length === 0
                                    }
                                }
                            }

                            UiButton {
                                id: browseModsButton
                                implicitHeight: 45
                                implicitWidth: 100
                                text: qsTranslate("Application", "Browse")
                                hoverScale: 1.03
                                hoverColor: Theme.accent
                                pressedColor: Theme.accent
                                allowDuringWrite: true
                                onClicked: browseModsDirectoryRequested()
                            }

                            UiButton {
                                id: resetModsButton
                                implicitHeight: 45
                                implicitWidth: 100
                                text: qsTranslate("Application", "Reset")
                                hoverScale: 1.03
                                buttonColor: Theme.button
                                hoverColor: Theme.button
                                pressedColor: Theme.button
                                textColor: Theme.text
                                allowDuringWrite: true
                                onClicked: resetModsDirectoryRequested()
                            }
                        }

                        Text {
                            text: modsDirectory.length > 0 ? qsTranslate("Application", "Custom mods directory set") : qsTranslate("Application", "Using default: %1").arg(defaultModsDirectory)
                            color: modsDirectory.length > 0 ? Theme.accentDark : Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: modCreationContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 1

                    Column {
                        id: modCreationContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        RowLayout {
                            width: parent.width
                            spacing: 20

                            Column {
                                Layout.fillWidth: true
                                spacing: 5

                                Text {
                                    text: qsTranslate("Application", "Mod Creation Mode")
                                    color: Theme.accent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 24
                                    font.weight: Font.Normal
                                }

                                Text {
                                    text: qsTranslate("Application", "Enable tools for creating new mods.")
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    wrapMode: Text.WordWrap
                                    width: parent.width
                                }
                            }

                            UiSwitch {
                                checked: settingsPage.modCreationEnabled
                                allowDuringWrite: true
                                onClicked: {
                                    settingsPage.modCreationEnabled = !settingsPage.modCreationEnabled
                                    modCreationModeToggled(settingsPage.modCreationEnabled)
                                }
                            }
                        }

                        RowLayout {
                            width: parent.width
                            visible: settingsPage.modCreationEnabled
                            spacing: 20

                            Column {
                                Layout.fillWidth: true
                                spacing: 5

                                Text {
                                    text: qsTranslate("Application", "HIRC Editor")
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 18
                                }

                                Text {
                                    text: qsTranslate("Application", "Show the HIRC Editor tab in the navigation bar. Lets you inspect and edit Wwise music HIRC sections directly.")
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    wrapMode: Text.WordWrap
                                    width: parent.width
                                }
                            }

                            UiSwitch {
                                checked: settingsPage.hircEditorEnabled
                                allowDuringWrite: true
                                onClicked: {
                                    settingsPage.hircEditorEnabled = !settingsPage.hircEditorEnabled
                                    hircEditorToggled(settingsPage.hircEditorEnabled)
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: tutorialContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: tutorialContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Tutorial")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                            text: qsTranslate("Application", "Walk through the main features of %1 with a guided tutorial.").arg(appName)
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        UiButton {
                            implicitHeight: 45
                            implicitWidth: parent.width
                            text: qsTranslate("Application", "Redo Tutorial")
                            buttonRadius: 10
                            fontSize: 16
                            pressedScale: 1.0
                            allowDuringWrite: true
                            onClicked: redoTutorialRequested()
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: audioToolsContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 1 && Qt.platform.os === "windows"

                    Column {
                        id: audioToolsContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Windows Audio Tools")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                            text: qsTranslate("Application", "FFmpeg and vgmstream are required to convert audio files.")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        RowLayout {
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Status:")
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                            }

                            Text {
                                text: settingsPage.audioToolsInstalled ? qsTranslate("Application", "INSTALLED") : qsTranslate("Application", "NOT INSTALLED")
                                color: settingsPage.audioToolsInstalled ? Theme.accentDark : Theme.danger
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                                font.bold: false
                            }

                            Item { Layout.fillWidth: true }

                            UiButton {
                                visible: !settingsPage.isInstallingAudioTools
                                implicitHeight: 36
                                implicitWidth: 100
                                text: qsTranslate("Application", "Check")
                                buttonColor: Theme.button
                                hoverColor: Theme.button
                                pressedColor: Theme.buttonPressed
                                textColor: Theme.text
                                buttonRadius: 20
                                fontSize: 14
                                pressedScale: 1.0
                                allowDuringWrite: true
                                onClicked: checkAudioToolsRequested()
                            }
                        }

                        UiButton {
                            property real fillOpacity: (settingsPage.audioToolsInstalled || settingsPage.isInstallingAudioTools) ? 0.5 : 1.0

                            implicitWidth: parent.width
                            implicitHeight: 45
                            visible: !settingsPage.audioToolsInstalled || settingsPage.isInstallingAudioTools
                            text: settingsPage.isInstallingAudioTools ? qsTranslate("Application", "Installing... %1%").arg(settingsPage.audioToolsPercent) : qsTranslate("Application", "Install Audio Tools")
                            textColor: settingsPage.isInstallingAudioTools ? Theme.text : Theme.textOnAccent
                            // Only the pill fades while busy, as before: the spinner and the text stay whole.
                            buttonColor: Theme.withAlpha(settingsPage.audioToolsInstalled ? Theme.buttonDisabled : Theme.accent, fillOpacity)
                            buttonRadius: 10
                            fontSize: 16
                            pressedScale: 1.0
                            busy: settingsPage.isInstallingAudioTools
                            spinner.color: Theme.text
                            spinner.size: 20
                            spinner.lineWidth: 2.5
                            spinnerSpacing: 10
                            enabled: !settingsPage.audioToolsInstalled && !settingsPage.isInstallingAudioTools
                            opacity: 1.0
                            allowDuringWrite: true
                            onClicked: {
                                settingsPage.isInstallingAudioTools = true
                                settingsPage.audioToolsPercent = 0
                                runAudioToolsSetupRequested()
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: updatesContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: updatesContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Updates")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                            text: qsTranslate("Application", "Check for new versions of %1.").arg(appName)
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        RowLayout {
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Current Version:")
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                            }

                            Text {
                                text: Qt.application.version
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                            }

                            Item { Layout.fillWidth: true }

                            UiButton {
                                visible: !settingsPage.isCheckingUpdates && !settingsPage.updateAvailable && !settingsPage.updateDownloaded
                                implicitHeight: 36
                                implicitWidth: contentItem.implicitWidth + 32
                                text: qsTranslate("Application", "Check for Updates")
                                buttonColor: Theme.button
                                hoverColor: Theme.button
                                pressedColor: Theme.buttonPressed
                                textColor: Theme.text
                                buttonRadius: 20
                                fontSize: 14
                                pressedScale: 1.0
                                allowDuringWrite: true
                                onClicked: checkForUpdatesRequested()
                            }

                            Item {
                                width: 160
                                height: 36
                                visible: settingsPage.isCheckingUpdates

                                Rectangle {
                                    anchors.fill: parent
                                    color: Theme.button
                                    radius: 20
                                    opacity: 0.7
                                }

                                Row {
                                    anchors.centerIn: parent
                                    spacing: 8

                                    UiSpinner {
                                        size: 16
                                        arcRadius: 6
                                        color: Theme.accent
                                        anchors.verticalCenter: parent.verticalCenter
                                        running: settingsPage.isCheckingUpdates
                                    }

                                    Text {
                                        text: qsTranslate("Application", "Checking...")
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                    }
                                }
                            }

                            UiButton {
                                visible: settingsPage.devMode
                                implicitHeight: 36
                                implicitWidth: 110
                                text: qsTranslate("Application", "Test Dialog")
                                buttonRadius: 20
                                fontSize: 14
                                pressedScale: 1.0
                                allowDuringWrite: true
                                onClicked: testUpdateDialogRequested()
                            }
                        }

                        RowLayout {
                            width: parent.width
                            spacing: 20

                            Column {
                                Layout.fillWidth: true
                                spacing: 5

                                Text {
                                    text: qsTranslate("Application", "Check Automatically at Startup")
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 16
                                }

                                Text {
                                    text: qsTranslate("Application", "Contact GitHub on launch to look for a new version. Turn this off to keep %1 fully offline.").arg(appName)
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    wrapMode: Text.WordWrap
                                    width: parent.width
                                }
                            }

                            UiSwitch {
                                checked: settingsPage.autoCheckUpdatesEnabled
                                allowDuringWrite: true
                                onClicked: {
                                    settingsPage.autoCheckUpdatesEnabled = !settingsPage.autoCheckUpdatesEnabled
                                    autoCheckUpdatesToggled(settingsPage.autoCheckUpdatesEnabled)
                                }
                            }
                        }

                        Item {
                            width: parent.width
                            height: settingsPage.updateAvailable && !settingsPage.updateDownloaded ? updateAvailableColumn.height : 0
                            visible: settingsPage.updateAvailable && !settingsPage.updateDownloaded
                            clip: true

                            Column {
                                id: updateAvailableColumn
                                width: parent.width
                                spacing: 10

                                Text {
                                    text: qsTranslate("Application", "Version %1 is available!").arg(settingsPage.latestVersion)
                                    color: Theme.accentDark
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 16
                                }

                                UiButton {
                                    implicitWidth: parent.width
                                    implicitHeight: 45
                                    text: settingsPage.isDownloadingUpdate ? qsTranslate("Application", "Downloading... %1%").arg(settingsPage.downloadPercent) : settingsPage.updateManualOnly ? qsTranslate("Application", "Open Download Page") : qsTranslate("Application", "Download & Install")
                                    // Only the pill fades while busy, as before: the spinner and the text stay whole.
                                    buttonColor: settingsPage.isDownloadingUpdate ? Theme.withAlpha(Theme.buttonDisabled, 0.7) : Theme.accent
                                    buttonRadius: 10
                                    fontSize: 16
                                    pressedScale: 1.0
                                    busy: settingsPage.isDownloadingUpdate
                                    spinner.size: 20
                                    spinner.lineWidth: 2.5
                                    spinnerSpacing: 10
                                    enabled: !settingsPage.isDownloadingUpdate
                                    opacity: writeLocked ? 0.55 : 1.0
                                    onClicked: {
                                        if (settingsPage.updateManualOnly) {
                                            Qt.openUrlExternally("https://github.com/Entity378/XXAR/releases")
                                        } else {
                                            settingsPage.isDownloadingUpdate = true
                                            downloadUpdateRequested()
                                        }
                                    }
                                }
                            }
                        }

                        Item {
                            width: parent.width
                            height: settingsPage.updateDownloaded ? restartColumn.height : 0
                            visible: settingsPage.updateDownloaded
                            clip: true

                            Column {
                                id: restartColumn
                                width: parent.width
                                spacing: 10

                                Text {
                                    text: qsTranslate("Application", "Update downloaded! Restart to apply.")
                                    color: Theme.accentDark
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 16
                                }

                                UiButton {
                                    implicitHeight: 45
                                    implicitWidth: parent.width
                                    text: qsTranslate("Application", "Restart Now")
                                    buttonRadius: 10
                                    fontSize: 16
                                    pressedScale: 1.0
                                    onClicked: restartRequested()
                                }
                            }
                        }

                        Column {
                            width: parent.width
                            spacing: 10
                            visible: settingsPage.devMode

                            Text {
                                text: qsTranslate("Application", "GitHub Token (Dev Mode)")
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                            }

                            Text {
                                text: qsTranslate("Application", "Required for private repos. Leave empty for public repos.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }

                            Row {
                                width: parent.width
                                spacing: 10

                                Rectangle {
                                    width: parent.width - saveTokenButton.width - 10
                                    height: 40
                                    color: Theme.field
                                    radius: 10
                                    border.color: Theme.borderStrong
                                    border.width: 1

                                    TextInput {
                                        id: tokenInput
                                        anchors.fill: parent
                                        anchors.margins: 10
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        verticalAlignment: Text.AlignVCenter
                                        selectByMouse: true
                                        clip: true
                                        echoMode: TextInput.Password
                                        text: settingsPage.githubToken

                                        Text {
                                            anchors.fill: parent
                                            verticalAlignment: Text.AlignVCenter
                                            text: "ghp_xxxxxxxxxxxx..."
                                            color: Theme.textPlaceholder
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 14
                                            visible: tokenInput.text.length === 0
                                        }
                                    }
                                }

                                UiButton {
                                    id: saveTokenButton
                                    implicitHeight: 40
                                    implicitWidth: 80
                                    text: qsTranslate("Application", "Save")
                                    buttonRadius: 10
                                    fontSize: 14
                                    pressedScale: 1.0
                                    allowDuringWrite: true
                                    onClicked: githubTokenSaved(tokenInput.text)
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: aboutContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: aboutContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "About %1").arg(appName)
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                            text: appFullName
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                        }

                        Text {
                            text: qsTranslate("Application", "A tool for managing, making and applying audio mods to %1.").arg(gameName)
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            width: parent.width
                        }

                        Row {
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Version:")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                            }

                            Text {
                                text: Qt.application.version
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                            }
                        }

                        Row {
                            spacing: 10

                            Text {
                                text: qsTranslate("Application", "Authors:")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                            }

                            Text {
                                text: "Pucas01 and Entity378"
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: creditContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: creditContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        Text {
                            text: qsTranslate("Application", "Credits")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Text {
                                text: qsTranslate("Application", "Some of the awesome people who made this possible")
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                            }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "failsafe65"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For making the original audio modding scripts")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "mob159"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For making PCK extraction and packing scripts which have been used as reference.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "Thoronium"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For making HAMM and for making the Wwise project file.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "noirs_rf"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For making a free concept ZZZ design which this programs design is based on.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }
                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "Retrotecho"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For making the first %1 logo design.").arg(appName)
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "alver_418"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "Maker of Zenless Tools, for making the Chat generator which assets of it where used.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                        Text {
                            text: qsTranslate("Application", "Testers")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "mob159"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For helping me out the most during development.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "Marbles"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For helping me to do some testing and providing feedback.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "Skysill"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "For helping me test the linux build.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }

                        Text {
                            text: qsTranslate("Application", "Translators")
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                    Column {
                        spacing: 4
                        width: parent.width
                            Text {
                                text: "Luafile_Gabriel"
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                            Text {
                                text: qsTranslate("Application", "Spanish translation.")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                width: parent.width
                            }
                        }
                    }
                }

                Rectangle {
                    width: parent.width
                    height: consoleContent.height + 40
                    color: Theme.panel
                    radius: 20
                    visible: currentCategory === 2

                    Column {
                        id: consoleContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 20
                        spacing: 15

                        // The console is in English in every language of the app, so its texts are not translated.
                        Text {
                            text: "Console"
                            color: Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 24
                            font.weight: Font.Normal
                        }

                        Rectangle {
                            width: parent.width
                            height: 300
                            color: Theme.field
                            radius: 10
                            border.color: consoleInput.activeFocus ? Theme.accent : Theme.borderStrong
                            border.width: 1
                            Behavior on border.color { ColorAnimation { duration: 150 } }

                            ListView {
                                id: consoleOutput
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.bottom: consoleInputRow.top
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                anchors.topMargin: 1
                                anchors.bottomMargin: 12
                                // The lines scroll up to the frame's edge, so the top one is cut there and not inside the padding.
                                topMargin: 11
                                clip: true
                                spacing: 2
                                boundsBehavior: Flickable.StopAtBounds
                                model: consoleBackend.lines
                                onModelChanged: Qt.callLater(consoleOutput.positionViewAtEnd)
                                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                                delegate: Row {
                                    width: ListView.view.width
                                    spacing: 8

                                    Text {
                                        id: consoleLineLabel
                                        text: modelData.kind === "command" ? ">" : modelData.label
                                        visible: text !== ""
                                        color: Theme.accent
                                        font.family: Theme.fontFamilyMono
                                        font.pixelSize: 14
                                    }

                                    TextEdit {
                                        width: parent.width - (consoleLineLabel.visible ? consoleLineLabel.width + parent.spacing : 0)
                                        text: modelData.text
                                        textFormat: TextEdit.PlainText
                                        readOnly: true
                                        selectByMouse: true
                                        wrapMode: TextEdit.Wrap
                                        color: modelData.kind === "error" ? Theme.danger : (modelData.kind === "command" ? Theme.text : Theme.textLabel)
                                        selectionColor: Theme.accentDark
                                        selectedTextColor: Theme.textOnColor
                                        font.family: Theme.fontFamilyMono
                                        font.pixelSize: 14
                                    }
                                }
                            }

                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: consoleInputRow.top
                                height: 1
                                color: Theme.panel
                            }

                            Item {
                                id: consoleInputRow
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                height: 44

                                Text {
                                    id: consolePrompt
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: ">"
                                    color: Theme.accent
                                    font.family: Theme.fontFamilyMono
                                    font.pixelSize: 14
                                }

                                UiTextInput {
                                    id: consoleInput
                                    anchors.left: consolePrompt.right
                                    anchors.leftMargin: 8
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    color: Theme.text
                                    selectionColor: Theme.accentDark
                                    selectedTextColor: Theme.textOnColor
                                    font.family: Theme.fontFamilyMono
                                    font.pixelSize: 14
                                    selectByMouse: true
                                    clip: true

                                    property int historyIndex: 0
                                    property string typedLine: ""

                                    function showHistoryLine(index) {
                                        var history = consoleBackend.history
                                        if (writeLocked || index < 0 || index > history.length)
                                            return
                                        if (historyIndex === history.length)
                                            typedLine = text
                                        historyIndex = index
                                        text = index === history.length ? typedLine : history[index]
                                    }

                                    onAccepted: {
                                        if (writeLocked)
                                            return
                                        consoleBackend.run(text)
                                        text = ""
                                        typedLine = ""
                                        historyIndex = consoleBackend.history.length
                                    }

                                    Keys.onUpPressed: showHistoryLine(historyIndex - 1)
                                    Keys.onDownPressed: showHistoryLine(historyIndex + 1)

                                    Text {
                                        anchors.fill: parent
                                        verticalAlignment: Text.AlignVCenter
                                        text: "Type help to see the commands."
                                        color: Theme.textPlaceholder
                                        font: consoleInput.font
                                        visible: consoleInput.text === "" && !consoleInput.activeFocus
                                    }
                                }
                            }
                        }
                    }
                }

                Item {
                    width: parent.width
                    height: 20
                }
            }
        }

        Rectangle {
            id: topFade
            anchors.left: scrollArea.left
            anchors.right: scrollArea.right
            anchors.top: scrollArea.top
            height: 30
            opacity: Math.min(scrollArea.contentY / 5, 1.0)
            z: 1

            gradient: Gradient {
                GradientStop { position: 0.0; color: Theme.page }
                GradientStop { position: 1.0; color: "transparent" }
            }

            Behavior on opacity { NumberAnimation { duration: 80 } }
        }

        Rectangle {
            id: bottomFade
            anchors.left: scrollArea.left
            anchors.right: scrollArea.right
            anchors.bottom: scrollArea.bottom
            height: 30
            opacity: Math.min((scrollArea.contentHeight - scrollArea.height - scrollArea.contentY) / 5, 1.0)
            z: 1

            gradient: Gradient {
                GradientStop { position: 0.0; color: "transparent" }
                GradientStop { position: 1.0; color: Theme.page }
            }

            Behavior on opacity { NumberAnimation { duration: 80 } }
        }

        UiFloatingButton {
            id: saveButton
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 16
            z: 2
            text: qsTranslate("Application", "Save Settings")
            onClicked: saveSettingsRequested(gameDirectory)
        }
    }

    function setGameDirectory(path) {
        gameDirectory = path
        gameDirInput.text = path
    }

    function setModsDirectory(path) {
        modsDirectory = path
        modsDirInput.text = path
    }
}
