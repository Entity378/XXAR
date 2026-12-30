import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15
import QtQuick.Effects
import "."
import "../components"
import "../dialogs"
import "../pages"

ApplicationWindow {
    id: mainWindow

    visible: true
    width: Math.min(1440, Math.max(1024, Math.round(Screen.desktopAvailableWidth * 0.85)))
    height: Math.min(1024, Math.max(768, Math.round(Screen.desktopAvailableHeight * 0.85)))
    minimumWidth: 1024
    minimumHeight: Math.min(768, Math.max(630, Screen.desktopAvailableHeight - 50))
    title: appName + " - " + activeAppFullName

    property int currentTab: 1
    property bool modCreationEnabled: false
    property bool hircEditorTabEnabled: false
    readonly property bool hircEditorTabShown: modCreationEnabled && hircEditorTabEnabled
    readonly property int hircChangesCount: hircEditorTabShown ? hircEditorBackend.changesCount : 0
    property bool horizontalGameSwapEnabled: false
    property bool gameSwitchInProgress: false
    readonly property bool gameSwapBlocked: audioBrowserPage.changesDialogOpen || gameSwitchInProgress
    property string activeGameShort: gameShort
    property string activeGameName: gameName
    property string activeModFileExt: modFileExt
    property string activeAppFullName: appFullName

    // Closing mid-write would hide the window while the write goes on, so the window stays until it ends.
    property bool closeWhenWriteEnds: false

    onClosing: function(close) {
        if (gameWriteState.busy) {
            close.accepted = false
            closeWhenWriteEnds = true
            showSuccessToast(qsTranslate("Application", "%1 will close as soon as it finishes writing the game files").arg(appName))
        }
    }

    Connections {
        target: gameWriteState
        function onBusyChanged() {
            if (mainWindow.closeWhenWriteEnds && !gameWriteState.busy)
                mainWindow.close()
        }
    }

    onModCreationEnabledChanged: {
        if (!modCreationEnabled && (currentTab === 2 || currentTab === 3 || currentTab === 5)) {
            currentTab = 1
        }
    }

    function showToast(message, isSuccess) {
        toastText.text = message
        toastBackground.color = isSuccess ? Theme.accent : Theme.danger
        toastText.color = isSuccess ? Theme.textOnAccent : Theme.textOnColor
        toastIcon.color = isSuccess ? Theme.textOnAccent : Theme.textOnColor
        toastAnimation.restart()
    }

    function showSuccessToast(message) {
        showToast(message, true)
    }

    function showErrorToast(message) {
        showToast(message, false)
    }

    signal dialogConfirmed(string actionId)
    signal dialogCancelled(string actionId)
    signal conflictsResolved()
    signal selectGameRequested(string gameID)

    function showConfirmDialog(title, message, actionId) {
        messageDialog.title = title
        messageDialog.message = message
        messageDialog.actionId = actionId
        messageDialog.isConfirmation = true
        messageDialog.confirmText = qsTranslate("Application", "Confirm")
        messageDialog.cancelText = qsTranslate("Application", "Cancel")
        messageDialog.stickerPath = Theme.sticker("confirm")
        messageDialog.visible = true
    }

    function showAlertDialog(title, message, sticker, linkUrl, linkText) {
        messageDialog.title = title
        messageDialog.message = message
        messageDialog.actionId = ""
        messageDialog.isConfirmation = false
        messageDialog.confirmText = qsTranslate("Application", "OK")
        messageDialog.stickerPath = Theme.sticker(sticker)
        messageDialog.linkUrl = linkUrl || ""
        messageDialog.linkText = linkText || ""
        messageDialog.visible = true
    }

    function showSuccessDialog(title, message, sticker) {
        successDialog.title = title
        successDialog.message = message
        successDialog.stickerPath = Theme.sticker(sticker)
        successDialog.visible = true
    }

    function showExportDialog() {
        exportModDialog.open()
    }

    function importModForEditing() {
        if (hircEditorTabShown && hircEditorBackend.scanning) {
            showErrorToast(qsTranslate("Application", "The game's music is still loading. Try again in a moment."))
            return
        }
        if (audioBrowserBackend.changesCount === 0 && hircChangesCount === 0) {
            modPackageBackend.importModForEditing()
            return
        }
        var question = qsTranslate("Application", "The imported mod takes the place of this draft, and its changes can't come back.")
        if (hircEditorTabShown)
            question += "\n\n" + qsTranslate("Application", "Changes in the Browser: %1\nChanges in the HIRC Editor: %2").arg(audioBrowserBackend.changesCount).arg(hircChangesCount)
        showConfirmDialog(qsTranslate("Application", "Replace the draft?"), question, "import_mod_for_editing")
    }

    function askToReset(actionId, changesCount, changesInGame) {
        if (changesCount === 0 && !changesInGame) {
            showSuccessToast(qsTranslate("Application", "Nothing to reset."))
            return
        }
        var question = qsTranslate("Application", "Every edit in this draft is dropped, and taken out of the game if it was applied. Mods from the Mod Manager are not touched.")
        showConfirmDialog(qsTranslate("Application", "Reset all changes?"), question, actionId)
    }

    onDialogConfirmed: function(actionId) {
        if (actionId === "import_mod_for_editing")
            modPackageBackend.importModForEditing()
        else if (actionId === "reset_browser_changes")
            audioBrowserBackend.resetAllChanges()
        else if (actionId === "reset_hirc_changes")
            hircEditorBackend.resetAllChanges()
    }

    function showWelcomeDialog() {
        welcomeDialog.show()
    }

    function showConflictDialog(conflicts) {
        conflictDialog.show(conflicts)
    }

    function showModConflictDialog(modConflicts) {
        modConflictDialog.show(modConflicts)
    }

    property bool tutorialActive: false
    property int pendingTagDatabaseCount: 0

    onPendingTagDatabaseCountChanged: pendingTagDatabaseTimer.restart()
    onTutorialActiveChanged: if (!tutorialActive) pendingTagDatabaseTimer.restart()

    Timer {
        id: pendingTagDatabaseTimer
        interval: 2000
        onTriggered: _tryShowPendingTagDatabase()
    }

    function _tryShowPendingTagDatabase() {
        if (pendingTagDatabaseCount > 0 && !tutorialActive && !welcomeDialog.visible && !tutorialOverlay.visible) {
            audioBrowserPage.showNewTagDatabase(pendingTagDatabaseCount)
            pendingTagDatabaseCount = 0
        }
    }

    function showUpdateDialog(version, changelog) {
        updateDialog.show(version, changelog)
    }

    function showTutorial() {
        tutorialActive = true
        tutorialOverlay.start()
    }

    function showLoadingPopup(message) {
        loadingPopup.message = message || qsTranslate("Application", "Processing...")
        loadingPopup.closing = false
        loadingPopup.visible = true
    }

    function hideLoadingPopup() {
        loadingPopup.closing = true
        loadingHideTimer.start()
    }

    property bool isDraggingMod: false

    function urlToLocalPath(url) {
        var path = url.toString()
        if (Qt.platform.os === "windows") {
            path = path.replace(/^file:\/\/\//, "").replace(/^file:/, "")
        } else {
            path = path.replace(/^file:\/\//, "")
        }
        return decodeURIComponent(path)
    }

    Rectangle {
        id: mainContent
        anchors.fill: parent
        color: Theme.window

        Column {
            anchors.fill: parent
            anchors.topMargin: 12
            spacing: 0

            Item {
                width: parent.width
                height: 87
                Row {
                    id: logoRow
                    anchors.left: parent.left
                    anchors.leftMargin: 40
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.spacingMedium

                    Image {
                        width: 75
                        height: 75
                        source: Theme.asset("logo-256.png")
                        sourceSize.width: width * Screen.devicePixelRatio
                        sourceSize.height: height * Screen.devicePixelRatio
                        fillMode: Image.PreserveAspectFit
                        smooth: true
                        mipmap: true
                        visible: !horizontalGameSwapEnabled
                    }

                    Repeater {
                        model: supportedGames

                        Rectangle {
                            id: swapTile
                            readonly property bool chipActive: modelData.shortLabel === activeGameShort
                            width: 75
                            height: 75
                            color: chipActive ? Theme.withAlpha(Theme.accent, 0.5) : Theme.withAlpha(Theme.text, 0.08)
                            Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                            radius: 15
                            border.color: chipActive ? Theme.accent : "transparent"
                            border.width: 2
                            visible: horizontalGameSwapEnabled
                            Image {
                                anchors.centerIn: parent
                                width: parent.width - 17
                                height: parent.height - 17
                                source: modelData.logo
                                // Decoding at the drawn size avoids the GPU minifying a 256px logo down to 58.
                                sourceSize.width: width * Screen.devicePixelRatio
                                sourceSize.height: height * Screen.devicePixelRatio
                                fillMode: Image.PreserveAspectFit
                                smooth: true
                                mipmap: true
                            }
                            UiMouseArea {
                                id: swapTileMouse
                                anchors.fill: parent
                                cursorShape: gameSwapBlocked || swapTile.chipActive ? Qt.ArrowCursor : Qt.PointingHandCursor
                                hoverEnabled: true
                                onClicked: {
                                    if (!gameSwapBlocked && !swapTile.chipActive)
                                        mainWindow.selectGameRequested(modelData.id)
                                }
                            }
                            ToolTip.visible: swapTileMouse.containsMouse && !chipActive
                            ToolTip.text: qsTranslate("Application", "Swap to %1").arg(modelData.displayName)
                        }
                    }
                }

                Column {
                    anchors.left: logoRow.right
                    anchors.right: navBarFrame.left
                    anchors.leftMargin: 20
                    anchors.rightMargin: 20
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 0

                    Text {
                        id: pageTitle
                        text: currentTab === 0 ? qsTranslate("Application", "GameBanana") :
                              currentTab === 1 ? qsTranslate("Application", "Mod Manager") :
                              currentTab === 2 ? qsTranslate("Application", "Browser") :
                              currentTab === 3 ? qsTranslate("Application", "Converter") :
                              currentTab === 5 ? qsTranslate("Application", "HIRC Editor") :
                              qsTranslate("Application", "Settings")
                        color: Theme.text
                        font.family: Theme.fontFamilyTitle
                        font.letterSpacing: 4
                        font.pixelSize: 40
                        horizontalAlignment: Text.AlignHCenter
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: parent.width
                        elide: Text.ElideRight
                    }

                    Text {
                        id: pageSubtitle
                        text: currentTab === 0 ? qsTranslate("Application", "Browse and download mods from GameBanana") :
                              currentTab === 1 ? qsTranslate("Application", "Install and manage %1 mods").arg(activeModFileExt) :
                              currentTab === 2 ? qsTranslate("Application", "Browse and manage audio files") :
                              currentTab === 3 ? qsTranslate("Application", "Convert audio files") :
                              currentTab === 5 ? qsTranslate("Application", "Inspect and edit Wwise music HIRC sections directly") :
                              qsTranslate("Application", "Configure application settings")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamilyTitle
                        font.letterSpacing: 1.60
                        font.pixelSize: 16
                        horizontalAlignment: Text.AlignHCenter
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: parent.width
                        elide: Text.ElideRight
                    }
                }

                Item {
                    id: discordButton
                    width: 60
                    height: 60
                    anchors.right: navBarFrame.left
                    anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter

                    property bool hovered: false

                    Image {
                        id: knockKnockImage
                        anchors.centerIn: parent
                        width: 52
                        height: 52
                        source: Theme.asset("Knock-Knock.png")
                        fillMode: Image.PreserveAspectFit
                        mipmap: true
                        transformOrigin: Item.Bottom
                        opacity: discordButton.hovered ? 1.0 : 0.75
                        scale: discordMouse.pressed ? 0.92 : (discordButton.hovered ? 1.08 : 1.0)
                        Behavior on opacity { NumberAnimation { duration: 150 } }
                        Behavior on scale { NumberAnimation { duration: 150; easing.type: Easing.OutBack } }

                        SequentialAnimation {
                            id: knockShakeAnim
                            loops: Animation.Infinite
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                            PauseAnimation { duration: 167 }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                            PauseAnimation { duration: 578 }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                            PauseAnimation { duration: 152 }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                            NumberAnimation { target: knockKnockImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                            PauseAnimation { duration: 1087 }
                        }
                    }

                    MouseArea {
                        id: discordMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onEntered: { discordButton.hovered = true; knockShakeAnim.start() }
                        onExited: {
                            discordButton.hovered = false
                            knockShakeAnim.stop()
                            knockKnockImage.rotation = 0
                        }
                        onClicked: discordDialog.visible = true
                    }
                }

                Rectangle {
                    id: navBarFrame
                    anchors.right: parent.right
                    anchors.rightMargin: 15
                    anchors.verticalCenter: parent.verticalCenter
                    height: 70
                    width: (modCreationEnabled ? 400 : 250) + (horizontalGameSwapEnabled ? 0 : 75) + (hircEditorTabShown ? 75 : 0)
                    color: Theme.frame
                    radius: 20

                    property bool ready: false

                    Timer {
                        interval: 0
                        running: true
                        onTriggered: navBarFrame.ready = true
                    }

                    Behavior on width {
                        enabled: navBarFrame.ready
                        NumberAnimation {
                            duration: 200
                            easing.type: Easing.OutQuad
                        }
                    }

                    Rectangle {
                        id: navPill
                        y: (navBarFrame.height - 50) / 2
                        height: 50
                        width: 60
                        radius: 12
                        color: Theme.navPill
                        x: {
                            // The visible tabs in on-screen order, with the pill at the slot of currentTab.
                            var order = [0, 1]                          // gamebanana, mod-manager
                            if (modCreationEnabled) order.push(2)       // browser
                            if (hircEditorTabShown) order.push(5)       // hirc editor
                            if (modCreationEnabled) order.push(3)       // conversion
                            order.push(4)                               // settings
                            var slot = Math.max(0, order.indexOf(currentTab))
                            return navBarButtons.x + slot * 75
                        }
                        Behavior on x { NumberAnimation { duration: 250; easing.type: Easing.OutCubic } }
                        z: 0
                    }

                    Row {
                        id: navBarButtons
                        anchors.centerIn: parent
                        spacing: 15
                        z: 1

                        Item {
                            id: gamebanana
                            height: 60
                            width: 60

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: "transparent"
                                radius: 15
                            }

                            Item {
                                anchors.centerIn: parent
                                height: 40
                                width: 40

                                Image {
                                    id: gamebananaImage
                                    anchors.fill: parent
                                    source: Theme.asset("Gamebanana.png")
                                    fillMode: Image.PreserveAspectFit
                                    visible: false
                                }

                                MultiEffect {
                                    anchors.fill: parent
                                    source: gamebananaImage
                                    colorization: 1.0
                                    colorizationColor: currentTab === 0 ? Theme.accent : (gamebanana.hovered ? Theme.accent : Theme.text)

                                    Behavior on colorizationColor {
                                        ColorAnimation {
                                            duration: Theme.animationDuration
                                            easing.type: Theme.easingStandard
                                        }
                                    }
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = true
                                onExited: parent.hovered = false
                                onClicked: currentTab = 0
                            }
                        }

                        Item {
                            id: modManagerNavButton
                            height: 60
                            width: 60

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: "transparent"
                                radius: 15
                            }

                            UiSvgIcon {
                                anchors.centerIn: parent
                                width: 35
                                height: 35
                                name: "mod-manager"
                                color: currentTab === 1 ? Theme.accent : (modManagerNavButton.hovered ? Theme.accent : Theme.text)
                                Behavior on color { ColorAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard } }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = true
                                onExited: parent.hovered = false
                                onClicked: currentTab = 1
                            }
                        }

                        Item {
                            id: browserNavButton
                            height: 60
                            width: 60
                            visible: modCreationEnabled

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: "transparent"
                                radius: 15
                            }

                            UiSvgIcon {
                                anchors.centerIn: parent
                                width: 35
                                height: 35
                                name: "browser"
                                color: currentTab === 2 ? Theme.accent : (browserNavButton.hovered ? Theme.accent : Theme.text)
                                Behavior on color { ColorAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard } }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = true
                                onExited: parent.hovered = false
                                onClicked: currentTab = 2
                            }
                        }

                        Item {
                            id: hircEditorNavButton
                            height: 60
                            width: 60
                            visible: hircEditorTabShown

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: "transparent"
                                radius: 15
                            }

                            UiSvgIcon {
                                anchors.centerIn: parent
                                width: 35
                                height: 35
                                name: "hirc-editor"
                                color: currentTab === 5 ? Theme.accent : (hircEditorNavButton.hovered ? Theme.accent : Theme.text)
                                Behavior on color { ColorAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard } }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = true
                                onExited: parent.hovered = false
                                onClicked: currentTab = 5
                            }
                        }

                        Item {
                            id: conversion
                            height: 60
                            width: 60
                            visible: modCreationEnabled

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: "transparent"
                                radius: 15
                            }

                            UiSvgIcon {
                                anchors.centerIn: parent
                                width: 35
                                height: 35
                                name: "converter"
                                color: currentTab === 3 ? Theme.accent : (conversion.hovered ? Theme.accent : Theme.text)
                                Behavior on color { ColorAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard } }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = true
                                onExited: parent.hovered = false
                                onClicked: currentTab = 3
                            }
                        }

                        Item {
                            id: settingsNavButton
                            height: 60
                            width: 60

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: "transparent"
                                radius: 15
                            }

                            UiSvgIcon {
                                anchors.centerIn: parent
                                width: 35
                                height: 35
                                name: "settings"
                                color: currentTab === 4 ? Theme.accent : (settingsNavButton.hovered ? Theme.accent : Theme.text)
                                Behavior on color { ColorAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard } }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = true
                                onExited: parent.hovered = false
                                onClicked: currentTab = 4
                            }
                        }

                        Item {
                            id: swapGame
                            height: 60
                            width: 60
                            visible: !horizontalGameSwapEnabled

                            property bool hovered: false

                            Rectangle {
                                anchors.fill: parent
                                color: swapGame.hovered ? Theme.navPill : Theme.withAlpha(Theme.navPill, 0)
                                radius: 15
                                border.color: Theme.accent
                                border.width: 1

                                Behavior on color {
                                    ColorAnimation {
                                        duration: Theme.animationDuration
                                        easing.type: Theme.easingStandard
                                    }
                                }
                            }

                            Rectangle {
                                anchors.centerIn: parent
                                width: 40
                                height: 40
                                radius: 20
                                color: Theme.withAlpha(Theme.accent, 0.5)
                                clip: true

                                Image {
                                    anchors.centerIn: parent
                                    width: 32
                                    height: 32
                                    source: Theme.asset("logo-256.png")
                                    sourceSize.width: width * Screen.devicePixelRatio
                                    sourceSize.height: height * Screen.devicePixelRatio
                                    fillMode: Image.PreserveAspectFit
                                    smooth: true
                                    mipmap: true
                                }
                            }

                            UiSvgIcon {
                                name: "drop-down"
                                color: Theme.accent
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.bottomMargin: 3
                            }

                            UiMenu {
                                id: gameMenu
                                width: 235
                                Instantiator {
                                    model: supportedGames
                                    delegate: MenuItem {
                                        id: gameItem
                                        readonly property color itemAccent: modelData.accent
                                        readonly property bool isActiveGame: modelData.shortLabel === activeGameShort
                                        implicitWidth: gameMenu.width
                                        implicitHeight: 52
                                        leftPadding: Theme.spacingMedium
                                        rightPadding: Theme.spacingMedium

                                        contentItem: Item {
                                            Rectangle {
                                                id: itemLogo
                                                anchors.left: parent.left
                                                anchors.verticalCenter: parent.verticalCenter
                                                width: 36
                                                height: 36
                                                radius: 18
                                                // Each game's own tint behind its logo, so a dark logo stays readable.
                                                color: Theme.withAlpha(gameItem.itemAccent, 0.5)
                                                border.color: gameItem.isActiveGame ? gameItem.itemAccent : "transparent"
                                                border.width: 2
                                                clip: true

                                                Image {
                                                    anchors.centerIn: parent
                                                    width: 28
                                                    height: 28
                                                    source: modelData.logo
                                                    sourceSize.width: width * Screen.devicePixelRatio
                                                    sourceSize.height: height * Screen.devicePixelRatio
                                                    fillMode: Image.PreserveAspectFit
                                                    smooth: true
                                                    mipmap: true
                                                }
                                            }

                                            UiSvgIcon {
                                                id: itemCheck
                                                anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                name: gameItem.isActiveGame ? "check" : ""
                                                color: gameItem.itemAccent
                                            }

                                            Text {
                                                anchors.left: itemLogo.right
                                                anchors.leftMargin: Theme.spacingMedium
                                                anchors.right: itemCheck.left
                                                anchors.rightMargin: Theme.spacingSmall
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: modelData.displayName
                                                elide: Text.ElideRight
                                                font.family: Theme.fontFamily
                                                font.pixelSize: Theme.fontSizeSmall
                                                color: Theme.text
                                            }
                                        }

                                        background: Rectangle {
                                            // Neutral hover: tinting with the theme accent painted every row in the active game's colour.
                                            color: gameItem.highlighted ? Theme.withAlpha(Theme.text, 0.10) : Theme.withAlpha(Theme.text, 0)
                                            radius: Theme.radiusSmall
                                            Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                                        }

                                        HoverHandler { cursorShape: Qt.PointingHandCursor }

                                        onTriggered: mainWindow.selectGameRequested(modelData.id)
                                    }
                                    onObjectAdded: (index, object) => gameMenu.insertItem(index, object)
                                    onObjectRemoved: (index, object) => gameMenu.removeItem(object)
                                }
                            }

                            UiMouseArea {
                                id: swapGameMouse
                                anchors.fill: parent
                                cursorShape: gameSwapBlocked ? Qt.ArrowCursor : Qt.PointingHandCursor
                                hoverEnabled: true
                                onEntered: parent.hovered = !gameSwapBlocked
                                onExited: parent.hovered = false
                                onClicked: {
                                    if (!gameSwapBlocked)
                                        gameMenu.popup(swapGame.width - gameMenu.width, swapGame.height + 6)
                                }
                            }

                            ToolTip.visible: swapGameMouse.containsMouse
                            ToolTip.text: qsTranslate("Application", "Select active game")
                        }
                    }
                }
            }

            Item {
                width: parent.width
                height: parent.height - 87

                StackLayout {
                    anchors.fill: parent
                    currentIndex: currentTab

                    GameBananaPage {
                        id: gameBananaPage
                    }

                    ModManagerPage {
                        id: modManagerPage
                    }

                    AudioBrowserPage {
                        id: audioBrowserPage
                    }

                    AudioConversionPage {
                        id: audioConversionPage
                    }

                    SettingsPage {
                        id: settingsPage
                    }

                    HircEditorPage {
                        id: hircEditorPage
                    }
                }
            }
        }

        ImportWizard {
            id: importWizard
            anchors.fill: parent
            z: 999
        }

        ModInfoDialog {
            id: modInfoDialog
            anchors.fill: parent
            z: 998
        }

        ExportModDialog {
            id: exportModDialog
            anchors.fill: parent
        }

        DiscordDialog {
            id: discordDialog
            anchors.fill: parent
            z: 2000
        }

        MessageDialog {
            id: messageDialog
            anchors.fill: parent
            z: 2000
            onConfirmed: {
                if (actionId !== "") {
                    mainWindow.dialogConfirmed(actionId)
                }
            }
            onCancelled: {
                if (actionId !== "") {
                    mainWindow.dialogCancelled(actionId)
                }
            }
        }

        WelcomeDialog {
            id: welcomeDialog
            anchors.fill: parent
            z: 1500
            onVisibleChanged: if (!visible) mainWindow._tryShowPendingTagDatabase()
        }

        SuccessDialog {
            id: successDialog
            anchors.fill: parent
            z: 2000
        }

        UpdateDialog {
            id: updateDialog
            objectName: "updateDialog"
            anchors.fill: parent
            z: 2100
        }

        ConflictDialog {
            id: conflictDialog
            anchors.fill: parent
            z: 2500
            property var modManager: null
            onResolved: {
                mainWindow.conflictsResolved()
            }
        }

        ModConflictDialog {
            id: modConflictDialog
            anchors.fill: parent
            z: 2500
            property var modManager: null
            onResolved: {
                mainWindow.conflictsResolved()
            }
        }

        TutorialOverlay {
            id: tutorialOverlay
            anchors.fill: parent
            z: 3000
            modCreationEnabled: mainWindow.modCreationEnabled
            appRoot: mainContent
            onRequestPageChange: mainWindow.currentTab = tabIndex
            onTutorialFinished: {
                mainWindow.tutorialActive = false
            }
        }

        Rectangle {
            id: toastContainer
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: -80
            width: toastContent.width + 48
            height: Math.max(56, toastText.height + 20)
            radius: 28
            color: "transparent"
            z: 1600

            Rectangle {
                id: toastBackground
                anchors.fill: parent
                radius: 28
                color: Theme.accent

                Rectangle {
                    anchors.fill: parent
                    anchors.topMargin: 4
                    radius: 28
                    color: Theme.withAlpha(Theme.shadow, 0.38)
                    z: -1
                }
            }

            Row {
                id: toastContent
                anchors.centerIn: parent
                spacing: 15

                Text {
                    id: toastIcon
                    color: Theme.textOnAccent
                    font.family: Theme.fontFamily
                    font.pixelSize: 28
                    font.bold: false
                    anchors.verticalCenter: parent.verticalCenter
                }

                Text {
                    id: toastText
                    text: ""
                    width: Math.min(implicitWidth, mainWindow.width - 160)
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    color: Theme.textOnAccent
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    font.bold: false
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            SequentialAnimation {
                id: toastAnimation

                NumberAnimation {
                    target: toastContainer
                    property: "anchors.topMargin"
                    to: 100
                    duration: 350
                    easing.type: Easing.OutBack
                }

                PauseAnimation {
                    // A long message stays long enough to be read.
                    duration: Math.max(3500, toastText.text.length * 50)
                }

                NumberAnimation {
                    target: toastContainer
                    property: "anchors.topMargin"
                    to: -toastContainer.height - 10
                    duration: 300
                    easing.type: Easing.InQuad
                }
            }
        }

        Item {
            id: loadingPopup
            anchors.fill: parent
            z: 2600
            visible: false

            property string message: qsTranslate("Application", "Processing...")
            property bool closing: false

            Timer {
                id: loadingHideTimer
                interval: 200
                onTriggered: {
                    loadingPopup.visible = false
                    loadingPopup.closing = false
                }
            }

            Rectangle {
                anchors.fill: parent
                color: Theme.withAlpha(Theme.shadow, 0.5)
                opacity: (!loadingPopup.closing && loadingPopup.visible) ? 1.0 : 0.0
                Behavior on opacity { NumberAnimation { duration: 200 } }

                UiOverlayBackdropMouseArea {}
            }

            Rectangle {
                width: Math.min(340, parent.width - 40)
                height: loadingColumn.height + 50
                anchors.centerIn: parent
                color: Theme.page
                radius: 20
                border.color: Theme.border
                border.width: 1
                scale: (!loadingPopup.closing && loadingPopup.visible) ? 1.0 : 0.9
                opacity: (!loadingPopup.closing && loadingPopup.visible) ? 1.0 : 0.0
                Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
                Behavior on opacity { NumberAnimation { duration: 200 } }

                Column {
                    id: loadingColumn
                    width: parent.width - 50
                    anchors.centerIn: parent
                    spacing: 18

                    Rectangle {
                        width: 40
                        height: 40
                        radius: 20
                        anchors.horizontalCenter: parent.horizontalCenter
                        color: "transparent"
                        border.color: Theme.border
                        border.width: 4

                        UiSpinner {
                            anchors.fill: parent
                            arcRadius: 18
                            lineWidth: 4
                            arcSpan: Math.PI * 0.75
                            roundCap: true
                            color: Theme.accent
                        }
                    }

                    Text {
                        text: loadingPopup.message
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: 17
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

        DropArea {
            id: globalDropArea
            anchors.fill: parent
            z: 900

            onEntered: {
                var hasMod = false
                if (drag.hasUrls) {
                    for (var i = 0; i < drag.urls.length; i++) {
                        if (drag.urls[i].toString().toLowerCase().endsWith(activeModFileExt)) {
                            hasMod = true
                            break
                        }
                    }
                }
                // No drop while a game-file write runs: installMods would only refuse it.
                if (hasMod && !gameWriteState.busy) {
                    drag.accept()
                    mainWindow.isDraggingMod = true
                } else {
                    drag.accepted = false
                }
            }

            onExited: {
                mainWindow.isDraggingMod = false
            }

            onDropped: {
                mainWindow.isDraggingMod = false
                if (drop.hasUrls) {
                    var modPaths = []
                    for (var i = 0; i < drop.urls.length; i++) {
                        var filePath = mainWindow.urlToLocalPath(drop.urls[i])
                        if (filePath.toLowerCase().endsWith(activeModFileExt)) {
                            modPaths.push(filePath)
                        }
                    }
                    if (modPaths.length > 0) {
                        modManagerBackend.installMods(modPaths)
                        currentTab = 1
                        drop.accept()
                    }
                }
            }
        }

        Rectangle {
            id: dropOverlay
            anchors.fill: parent
            z: 901
            visible: false
            opacity: 0
            color: Theme.withAlpha(Theme.window, 0.8)

            property bool showOverlay: mainWindow.isDraggingMod

            onShowOverlayChanged: {
                if (showOverlay) {
                    fadeOut.stop()
                    visible = true
                    fadeIn.start()
                } else {
                    fadeIn.stop()
                    fadeOut.start()
                }
            }

            NumberAnimation {
                id: fadeIn
                target: dropOverlay
                property: "opacity"
                to: 1.0
                duration: 200
                easing.type: Easing.OutQuad
            }

            SequentialAnimation {
                id: fadeOut
                NumberAnimation { target: dropOverlay; property: "opacity"; to: 0.0; duration: 250; easing.type: Easing.InQuad }
                ScriptAction { script: dropOverlay.visible = false }
            }

            Rectangle {
                anchors.fill: parent
                anchors.margins: 30
                color: "transparent"
                radius: 20
                border.color: Theme.accent
                border.width: 3

                Column {
                    anchors.centerIn: parent
                    spacing: 16

                    UiSvgIcon {
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: 64
                        height: 64
                        name: "download"
                        color: Theme.accent
                    }

                    Text {
                        text: qsTranslate("Application", "Drop %1 mods here to install").arg(activeModFileExt)
                        color: Theme.accent
                        font.family: Theme.fontFamily
                        font.pixelSize: 28
                        anchors.horizontalCenter: parent.horizontalCenter
                    }
                }
            }
        }
    }
}
