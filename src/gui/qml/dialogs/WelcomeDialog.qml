import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root
    cardWidth: 700
    cardHeight: Math.min(660, height - 20)
    // No answer to Esc or a click outside: leaving the welcome halfway would skip the setup.
    objectName: "welcomeDialog"
    z: 1500

    property string selectedMode: ""
    property int currentPage: 1
    property string gameDirectory: ""
    property string gameDataFolderName: gameDataFolder
    property bool audioToolsInstalled: false
    property bool isInstallingAudioTools: false
    property int audioToolsPercent: 0
    property bool isAutoDetecting: false
    property string selectedGame: ""
    property var selectedGames: []
    property int gameSetupIndex: 0
    property var gameDirectories: ({})
    property string currentGameDisplayName: ""
    readonly property bool gameDirectoryValid: gameDirectory !== "" && modManagerBackend.isDataDirOfGame(selectedGame, gameDirectory)

    signal modeSelected(string mode)
    signal gameSelected(string gameId)
    signal welcomeLanguageChanged(string langCode)
    signal browseGameDirectoryRequested()
    signal autoDetectRequested()
    signal checkAudioToolsRequested()
    signal runAudioToolsSetupRequested()
    signal startTutorialRequested()

    Column {
        anchors.fill: parent
        anchors.margins: 40
        spacing: 20

        Text {
            text: qsTranslate("Application", "Welcome to %1!").arg(appName)
            color: Theme.accent
            font.family: Theme.fontFamilyWizardTitle
            font.pixelSize: 36
            font.letterSpacing: 2
            font.bold: false
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
        }

        Text {
            text: currentPage === 1 ? qsTranslate("Application", "Which game do you want to mod?") :
                    currentPage === 2 ? qsTranslate("Application", "Choose how you want to use %1").arg(appName) :
                    currentPage === 3 ? qsTranslate("Application", "Let's set up your game directory") + (selectedGames.length > 1 ? " — " + currentGameDisplayName : "") :
                    currentPage === 4 ? qsTranslate("Application", "Install audio conversion tools") :
                    qsTranslate("Application", "Everything looks good!")

            color: Theme.textLabel
            font.family: Theme.fontFamily
            font.pixelSize: 16
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
        }

        Row {
            spacing: 10
            anchors.horizontalCenter: parent.horizontalCenter

            Repeater {
                model: (selectedMode === "maker" && Qt.platform.os === "windows") ? 5 : 4
                Rectangle {
                    width: (selectedMode === "maker" && Qt.platform.os === "windows") ? 108 : 140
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

        StackLayout {
            width: parent.width
            height: parent.height - 280
            currentIndex: currentPage - 1

            // Page 1: Game selection (multi-select)
            Item {
                Row {
                    anchors.centerIn: parent
                    spacing: 20

                    Repeater {
                        model: supportedGames

                        Rectangle {
                            id: gameCard
                            readonly property color cardAccent: modelData.accent
                            property bool isSelected: selectedGames.includes(modelData.id)
                            width: 180
                            height: Math.max(220, cardColumn.implicitHeight + 40)
                            color: cardMouseArea.containsMouse || isSelected ? Theme.fieldHover : Theme.field
                            radius: 15
                            border.color: isSelected || cardMouseArea.containsMouse ? cardAccent : Theme.border
                            border.width: isSelected ? 3 : 2
                            scale: cardMouseArea.pressed ? 0.97 : (cardMouseArea.containsMouse ? 1.03 : 1.0)
                            Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }
                            Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                            Behavior on border.color { ColorAnimation { duration: Theme.animationDuration } }

                            Rectangle {
                                width: 24; height: 24; radius: 12
                                color: gameCard.cardAccent
                                visible: gameCard.isSelected
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 10
                                UiSvgIcon { anchors.centerIn: parent; name: "check"; color: Theme.textOnAccent }
                            }

                            Column {
                                id: cardColumn
                                anchors.centerIn: parent
                                spacing: 15

                                Rectangle {
                                    width: 80; height: 80; radius: 40
                                    color: gameCard.cardAccent
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    clip: true
                                    Image {
                                        anchors.centerIn: parent
                                        width: 64; height: 64
                                        source: modelData.logo
                                        fillMode: Image.PreserveAspectFit
                                        smooth: true
                                        mipmap: true
                                    }
                                }

                                Text {
                                    text: modelData.displayName
                                    color: Theme.text; font.family: Theme.fontFamilyTitle; font.pixelSize: 16
                                    width: 160; wrapMode: Text.WordWrap
                                    horizontalAlignment: Text.AlignHCenter
                                    anchors.horizontalCenter: parent.horizontalCenter
                                }
                            }

                            MouseArea {
                                id: cardMouseArea
                                anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    var games = selectedGames.slice()
                                    var position = games.indexOf(modelData.id)
                                    if (position === -1) {
                                        games.push(modelData.id)
                                    } else {
                                        games.splice(position, 1)
                                    }
                                    selectedGames = games
                                }
                            }
                        }
                    }
                }
            }

            // Page 2: Mode selection
            Item {
                Row {
                    anchors.centerIn: parent
                    spacing: 30

                    Rectangle {
                        width: 250
                        height: Math.max(280, installColumn.implicitHeight + 40)
                        color: installMouseArea.containsMouse ? Theme.fieldHover : Theme.field
                        radius: 15
                        border.color: installMouseArea.containsMouse ? Theme.accent : Theme.border
                        border.width: 2
                        scale: installMouseArea.pressed ? 0.97 : (installMouseArea.containsMouse ? 1.03 : 1.0)
                        Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }
                        Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                        Behavior on border.color { ColorAnimation { duration: Theme.animationDuration } }

                        Column {
                            id: installColumn
                            anchors.centerIn: parent
                            spacing: 15

                            Image {
                                source: Theme.asset("setup-mod-manager.png")
                                width: 120
                                height: 120
                                fillMode: Image.PreserveAspectFit
                                mipmap: true
                                anchors.horizontalCenter: parent.horizontalCenter
                            }

                            Text {
                                text: qsTranslate("Application", "Mod Manager")
                                color: Theme.text
                                font.family: Theme.fontFamilyTitle
                                font.pixelSize: 22
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 220
                                wrapMode: Text.WordWrap
                                horizontalAlignment: Text.AlignHCenter
                            }

                            Text {
                                text: qsTranslate("Application", "Download and install\n%1 mod packages").arg(modFileExt)
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                horizontalAlignment: Text.AlignHCenter
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 220
                                wrapMode: Text.WordWrap
                            }
                        }

                        MouseArea {
                            id: installMouseArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                selectedMode = "install"
                                currentPage = 3
                            }
                        }
                    }

                    Rectangle {
                        width: 250
                        height: Math.max(280, makerColumn.implicitHeight + 40)
                        color: makerMouseArea.containsMouse ? Theme.fieldHover : Theme.field
                        radius: 15
                        border.color: makerMouseArea.containsMouse ? Theme.accent : Theme.border
                        border.width: 2
                        scale: makerMouseArea.pressed ? 0.97 : (makerMouseArea.containsMouse ? 1.03 : 1.0)
                        Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }
                        Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                        Behavior on border.color { ColorAnimation { duration: Theme.animationDuration } }

                        Column {
                            id: makerColumn
                            anchors.centerIn: parent
                            spacing: 15

                            Image {
                                source: Theme.asset("setup-mod-creator.png")
                                width: 120
                                height: 120
                                fillMode: Image.PreserveAspectFit
                                mipmap: true
                                anchors.horizontalCenter: parent.horizontalCenter
                            }

                            Text {
                                text: qsTranslate("Application", "Mod Creator")
                                color: Theme.text
                                font.family: Theme.fontFamilyTitle
                                font.pixelSize: 22
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 220
                                wrapMode: Text.WordWrap
                                horizontalAlignment: Text.AlignHCenter
                            }

                            Text {
                                text: qsTranslate("Application", "Create and export your\nown %1 mod packages").arg(modFileExt)
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                horizontalAlignment: Text.AlignHCenter
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 220
                                wrapMode: Text.WordWrap
                            }
                        }

                        MouseArea {
                            id: makerMouseArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                selectedMode = "maker"
                                currentPage = 3
                            }
                        }
                    }
                }
            }

            Item {
                Column {
                    anchors.centerIn: parent
                    width: parent.width
                    spacing: 20

                    Rectangle {
                        width: parent.width
                        height: gameDirColumn.height + 40
                        color: Theme.field
                        radius: 15
                        border.color: Theme.border
                        border.width: 1

                        Column {
                            id: gameDirColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 20
                            spacing: 15

                            Text {
                                text: selectedGames.length > 1 ?
                                    (currentGameDisplayName || qsTranslate("Application", "Game Directory")) + "  (" + (gameSetupIndex + 1) + "/" + selectedGames.length + ")" :
                                    qsTranslate("Application", "Game Directory")
                                color: Theme.accent
                                font.family: Theme.fontFamilyTitle
                                font.pixelSize: 20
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
                                    width: parent.width - browseButtonWelcome.width - autoDetectButtonWelcome.width - 20
                                    height: 45
                                    color: Theme.page
                                    radius: 10
                                    border.color: Theme.borderStrong
                                    border.width: 1

                                    TextInput {
                                        id: gameDirInputWelcome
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
                                            visible: gameDirInputWelcome.text.length === 0
                                        }
                                    }
                                }

                                UiButton {
                                    id: browseButtonWelcome
                                    implicitWidth: 100
                                    implicitHeight: 45
                                    text: qsTranslate("Application", "Browse")
                                    hoverScale: 1.03
                                    allowDuringWrite: true
                                    onClicked: {
                                        browseGameDirectoryRequested()
                                    }
                                }

                                UiButton {
                                    id: autoDetectButtonWelcome
                                    implicitWidth: 145
                                    implicitHeight: 45
                                    text: root.isAutoDetecting ? qsTranslate("Application", "Searching...") : qsTranslate("Application", "Auto-Detect")
                                    buttonColor: root.isAutoDetecting ? Theme.buttonBusy : Theme.accent
                                    hoverScale: 1.03
                                    busy: root.isAutoDetecting
                                    spinner.size: 16
                                    spinner.arcRadius: 6
                                    enabled: !root.isAutoDetecting
                                    opacity: root.isAutoDetecting ? 0.7 : 1.0
                                    Behavior on opacity { NumberAnimation { duration: Theme.animationDuration } }
                                    allowDuringWrite: true
                                    onClicked: autoDetectRequested()
                                }
                            }

                            Row {
                                spacing: 4

                                UiSvgIcon {
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: gameDirectoryValid ? "check" : "warning"
                                    color: folderStatus.color
                                }

                                Text {
                                    id: folderStatus
                                    text: {
                                        if (gameDirectory === "")
                                            return qsTranslate("Application", "No game directory configured")
                                        if (!gameDirectoryValid)
                                            return qsTranslate("Application", "This is not the %1 folder").arg(gameDataFolderName)
                                        return qsTranslate("Application", "Game directory set")
                                    }
                                    color: gameDirectoryValid ? Theme.accentDark : Theme.danger
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                }
                            }
                        }
                    }

                    Text {
                        text: qsTranslate("Application", "You can configure this later from the Settings page")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.italic: true
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                    }
                }
            }

            Item {
                Column {
                    anchors.centerIn: parent
                    width: parent.width
                    spacing: 20

                    Rectangle {
                        width: parent.width
                        height: audioToolsColumn.height + 40
                        color: Theme.field
                        radius: 15
                        border.color: Theme.border
                        border.width: 1

                        Column {
                            id: audioToolsColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 20
                            spacing: 15

                            Text {
                                text: qsTranslate("Application", "Windows Audio Tools")
                                color: Theme.accent
                                font.family: Theme.fontFamilyTitle
                                font.pixelSize: 20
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
                                    text: audioToolsInstalled ? qsTranslate("Application", "INSTALLED") : qsTranslate("Application", "NOT INSTALLED")
                                    color: audioToolsInstalled ? Theme.accentDark : Theme.danger
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 16
                                    font.bold: false
                                    rightPadding: audioToolsInstalled ? 20 : 0

                                    UiSvgIcon {
                                        anchors.right: parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        name: audioToolsInstalled ? "check" : ""
                                        color: parent.color
                                    }
                                }

                                Item { width: 1; height: 1; Layout.fillWidth: true }

                                UiButton {
                                    visible: !isInstallingAudioTools
                                    implicitWidth: 100
                                    implicitHeight: 36
                                    text: qsTranslate("Application", "Check")
                                    buttonColor: Theme.button
                                    hoverColor: Theme.buttonHover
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
                                implicitWidth: parent.width
                                implicitHeight: 50
                                visible: !audioToolsInstalled || isInstallingAudioTools
                                text: isInstallingAudioTools ? qsTranslate("Application", "Installing... %1%").arg(audioToolsPercent) : qsTranslate("Application", "Install Audio Tools")
                                buttonColor: isInstallingAudioTools ? Theme.withAlpha(Theme.accent, 0.45) : Theme.accent
                                textColor: isInstallingAudioTools ? Theme.text : Theme.textOnAccent
                                buttonRadius: 10
                                fontSize: 16
                                pressedScale: 1.0
                                busy: isInstallingAudioTools
                                spinner.color: Theme.text
                                spinner.size: 20
                                spinner.lineWidth: 2.5
                                spinnerSpacing: 10
                                enabled: !audioToolsInstalled && !isInstallingAudioTools
                                opacity: 1.0
                                allowDuringWrite: true
                                onClicked: {
                                    isInstallingAudioTools = true
                                    audioToolsPercent = 0
                                    runAudioToolsSetupRequested()
                                }
                            }
                        }
                    }

                    Text {
                        text: audioToolsInstalled ?
                              qsTranslate("Application", "Audio tools are installed! You can now convert audio files.") :
                              qsTranslate("Application", "You can install these tools later from the Settings page")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.italic: true
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                    }
                }
            }

            Item {
                Column {
                    anchors.centerIn: parent
                    spacing: 5
                    width: parent.width

                    Image {
                        source: Theme.asset("setup-finished.png")
                        width: 240
                        height: 240
                        fillMode: Image.PreserveAspectFit
                        mipmap: true
                        anchors.horizontalCenter: parent.horizontalCenter
                    }

                    Text {
                        text: qsTranslate("Application", "You're all set!")
                        color: Theme.accent
                        font.family: Theme.fontFamilyTitle
                        font.pixelSize: 32
                        anchors.horizontalCenter: parent.horizontalCenter
                    }

                    Text {
                        text: selectedMode === "maker" ?
                            qsTranslate("Application", "%1 is configured for mod creation. Go make something!!").arg(appName) :
                            qsTranslate("Application", "%1 is ready to manage some mods. Install something!").arg(appName)
                        color: Theme.textLabel
                        font.family: Theme.fontFamily
                        font.pixelSize: 16
                        horizontalAlignment: Text.AlignHCenter
                        width: parent.width * 0.8
                        anchors.horizontalCenter: parent.horizontalCenter
                    }
                }
            }
        }

        Item { height: 10; width: 1 }

        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 15

            UiButton {
                visible: currentPage > 1
                implicitWidth: 120
                implicitHeight: visible ? 50 : 0
                text: qsTranslate("Application", "< Back")
                buttonColor: Theme.page
                hoverColor: Theme.panel
                pressedColor: Theme.panel
                textColor: Theme.text
                hoverScale: 1.03
                enabled: !isAutoDetecting
                allowDuringWrite: true
                onClicked: {
                    if (currentPage === 3) {
                        var directories = gameDirectories
                        directories[selectedGames[gameSetupIndex]] = gameDirectory
                        gameDirectories = directories

                        if (gameSetupIndex > 0) {
                            gameSetupIndex--
                            var previousGame = selectedGames[gameSetupIndex]
                            selectedGame = previousGame
                            gameSelected(previousGame)
                            setGameDirectory(gameDirectories[previousGame] || "")
                            return
                        }
                        currentPage = 2
                    } else if (currentPage === 5 && (selectedMode === "install" || Qt.platform.os !== "windows")) {
                        gameSetupIndex = selectedGames.length - 1
                        var lastGame = selectedGames[gameSetupIndex]
                        selectedGame = lastGame
                        gameSelected(lastGame)
                        setGameDirectory(gameDirectories[lastGame] || "")
                        currentPage = 3
                    } else {
                        currentPage = currentPage - 1
                    }
                }
            }

            UiButton {
                property bool canContinue: {
                    if (currentPage === 1) return selectedGames.length > 0
                    if (currentPage === 2) return selectedMode !== ""
                    if (currentPage === 3) return !isAutoDetecting && (gameDirectory === "" || gameDirectoryValid)
                    return true
                }
                implicitWidth: Math.max(150, contentItem.implicitWidth + 32)
                implicitHeight: 50
                enabled: canContinue
                opacity: canContinue ? 1.0 : 0.4
                Behavior on opacity { NumberAnimation { duration: Theme.animationDuration } }
                text: currentPage === 5 ? qsTranslate("Application", "Start Tutorial") : qsTranslate("Application", "Continue >")
                buttonColor: canContinue ? Theme.accent : Theme.button
                textColor: canContinue ? Theme.textOnAccent : Theme.textNote
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: {
                    if (currentPage === 1) {
                        selectedGame = selectedGames[0]
                        gameSelected(selectedGames[0])
                        setGameDirectory(gameDirectories[selectedGames[0]] || "")
                        gameSetupIndex = 0
                        currentPage = 2
                        return
                    }

                    if (currentPage === 2) {
                        currentPage = 3
                        return
                    }

                    if (currentPage === 3) {
                        var directories = gameDirectories
                        var currentGame = selectedGames[gameSetupIndex]
                        directories[currentGame] = gameDirectory
                        gameDirectories = directories

                        if (gameSetupIndex < selectedGames.length - 1) {
                            gameSetupIndex++
                            var nextGame = selectedGames[gameSetupIndex]
                            selectedGame = nextGame
                            gameSelected(nextGame)
                            setGameDirectory(gameDirectories[nextGame] || "")
                            return
                        }

                        if (selectedMode === "maker" && Qt.platform.os === "windows") {
                            currentPage = 4
                            checkAudioToolsRequested()
                        } else {
                            currentPage = 5
                        }
                        return
                    }

                    if (currentPage === 4) {
                        currentPage = 5
                    } else if (currentPage === 5) {
                        startTutorialRequested()
                        modeSelected(selectedMode)
                        hide()
                    }
                }
            }
        }

        Item {
            width: parent.width
            height: 30
            visible: currentPage === 1

            Text {
                text: qsTranslate("Application", "You can always change this later in settings")
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: 12
                font.italic: true
                anchors.centerIn: parent
            }

            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 6

                ComboBox {
                    id: welcomeLanguageCombo
                    width: 120
                    height: 28
                    model: translationManager ? translationManager.availableLanguages : []
                    textRole: "name"

                    currentIndex: {
                        if (!translationManager) return 0
                        var langs = translationManager.availableLanguages
                        for (var i = 0; i < langs.length; i++) {
                            if (langs[i].code === translationManager.currentLanguage) return i
                        }
                        return 0
                    }

                    onActivated: {
                        var selectedLang = translationManager.availableLanguages[index]
                        welcomeLanguageChanged(selectedLang.code)
                    }

                    background: Rectangle {
                        HoverHandler { id: welcomeLanguageBackgroundHover }
                        color: welcomeLanguageCombo.pressed ? Theme.panelPressed
                             : welcomeLanguageBackgroundHover.hovered ? Theme.panelHover
                             : Theme.panel
                        radius: 6
                        border.color: Theme.borderStrong
                        border.width: 1
                        Behavior on color { ColorAnimation { duration: 150 } }
                    }

                    contentItem: Text {
                        text: welcomeLanguageCombo.displayText
                        color: Theme.textBody
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: 8
                        rightPadding: 24
                    }

                    indicator: UiSvgIcon {
                        x: welcomeLanguageCombo.width - width - 6
                        y: Math.round((welcomeLanguageCombo.height - height) / 2)
                        name: "drop-down"
                        color: Theme.textDescription
                    }

                    delegate: ItemDelegate {
                        id: welcomeLangDelegate
                        width: welcomeLanguageCombo.width - 8
                        height: 30

                        HoverHandler { id: welcomeLangDelegateHover }

                        background: Rectangle {
                            color: {
                                if (welcomeLangDelegate.highlighted) return Theme.accent
                                if (welcomeLangDelegateHover.hovered) return Theme.fieldHover
                                return Theme.field
                            }
                            radius: 4
                            Behavior on color { ColorAnimation { duration: 100 } }
                        }

                        contentItem: Text {
                            text: modelData.name
                            color: welcomeLangDelegate.highlighted ? Theme.textOnAccent : Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 8
                        }
                    }

                    popup: Popup {
                        y: -contentItem.implicitHeight - 4
                        width: welcomeLanguageCombo.width
                        padding: 4

                        background: Rectangle {
                            color: Theme.field
                            radius: 6
                            border.color: Theme.borderStrong
                            border.width: 1
                        }

                        contentItem: ListView {
                            implicitHeight: contentHeight
                            model: welcomeLanguageCombo.popup.visible ? welcomeLanguageCombo.delegateModel : null
                            clip: true
                        }
                    }
                }
            }
        }
    }

    function show() {
        visible = true
        currentPage = 1
        selectedMode = ""
        selectedGame = ""
        selectedGames = []
        gameSetupIndex = 0
        gameDirectories = ({})
        gameDirectory = ""
        currentGameDisplayName = ""
    }

    function setGameDirectory(path) {
        gameDirectory = path
        if (gameDirInputWelcome) {
            gameDirInputWelcome.text = path
        }
    }
}
