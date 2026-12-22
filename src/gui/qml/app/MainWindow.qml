import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15
import QtQuick.Shapes 1.15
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
    minimumHeight: 768
    title: appName + " - " + activeAppFullName

    property int currentTab: 1
    property bool modCreationEnabled: false
    property bool hircEditorTabEnabled: false
    readonly property bool hircEditorTabShown: modCreationEnabled && hircEditorTabEnabled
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

    function showConfirmDialog(title, message, actionId, customSticker) {
        messageDialog.title = title
        messageDialog.message = message
        messageDialog.actionId = actionId
        messageDialog.isConfirmation = true
        messageDialog.confirmText = qsTranslate("Application", "Confirm")
        messageDialog.cancelText = qsTranslate("Application", "Cancel")
        messageDialog.customStickerPath = customSticker || ""
        messageDialog.visible = true
    }

    function showAlertDialog(title, message, customSticker, linkUrl, linkText) {
        messageDialog.title = title
        messageDialog.message = message
        messageDialog.actionId = ""
        messageDialog.isConfirmation = false
        messageDialog.confirmText = qsTranslate("Application", "OK")
        messageDialog.customStickerPath = customSticker || ""
        messageDialog.linkUrl = linkUrl || ""
        messageDialog.linkText = linkText || ""
        messageDialog.visible = true
    }

    function showSuccessDialog(title, message, customSticker) {
        successDialog.title = title
        successDialog.message = message
        successDialog.customStickerPath = customSticker || ""
        successDialog.visible = true
    }

    function showWelcomeDialog() {
        welcomeDialog.show()
    }

    function showConflictDialog(conflicts) {
        conflictDialog.show(conflicts)
    }

    function showModConflictDialog(modConflicts, fileConflicts) {
        modConflictDialog.show(modConflicts, fileConflicts)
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

                            Item {
                                anchors.centerIn: parent
                                height: 35
                                width: 35

                                Item {
                                    anchors.fill: parent

                                    Shape {
                                        anchors.centerIn: parent
                                        height: 24
                                        width: 33

                                        ShapePath {
                                            fillColor: currentTab === 1 ? Theme.accent : (modManagerNavButton.hovered ? Theme.accent : Theme.text)
                                            fillRule: ShapePath.WindingFill
                                            joinStyle: ShapePath.MiterJoin
                                            strokeColor: "transparent"
                                            strokeStyle: ShapePath.SolidLine
                                            strokeWidth: 0.03

                                            PathSvg {
                                                path: "M 5.468463665316678 24 C 3.979931519078866 24 2.7090024100179892 23.46771708811362 1.6556766990428873 22.403150183009352 C 0.6023509880677851 21.338583277905084 0.050458721218285624 20.05039341243233 0 18.538582388810283 C 0 18.31181072625588 0.012614677484971103 18.088189568106582 0.037844038094113915 17.867717112143207 C 0.06307339870325673 17.647244656179833 0.10091743115817003 17.42362205625519 0.15137615237645566 17.19685039370079 L 3.330275487622839 4.497638011541892 C 3.696101191079007 3.174803365872601 4.408830621238291 2.0944882190133645 5.468463665316678 1.2566929314080186 C 6.528096709395065 0.4188976438026729 7.7391061088611295 0 9.101491502806033 0 L 23.86066648357287 0 C 25.223051877517776 0 26.434061637892682 0.4188976438026729 27.493694681971068 1.2566929314080186 C 28.553327726049453 2.0944882190133645 29.266057517117577 3.174803365872601 29.631883220573744 4.497638011541892 L 32.81077982644703 17.19685039370079 C 32.861238547665316 17.42362205625519 32.90539221965657 17.653543592437984 32.943236257750684 17.886614461583417 C 32.9810802958448 18.11968533072885 33 18.349606866911643 33 18.576378529466044 C 33 20.088189553088093 32.463876325311944 21.370078950416385 31.391628524799774 22.422047532449557 C 30.31938072428761 23.47401611448273 29.020070917055797 24 27.493694681971068 24 C 26.44667630409925 24 25.47849873286 23.729134702307032 24.589163863024726 23.187402439868357 C 23.699828993189453 22.645670177429682 23.03440422295277 21.902362493079476 22.592890454586776 20.957480603315698 L 21.533257771417226 18.7653549074188 C 21.39449629652574 18.500787982790488 21.19266061088611 18.299212313073824 20.927752349866516 18.160629632904772 C 20.66284408884692 18.02204695273572 20.37901387363107 17.95275590551181 20.07626156887816 17.95275590551181 L 12.885894973865387 17.95275590551181 C 12.583142669112476 17.95275590551181 12.29931245389663 18.02204695273572 12.034404192877032 18.160629632904772 C 11.769495931857435 18.299212313073824 11.567660968035485 18.500787982790488 11.428899493144 18.7653549074188 L 10.388188538602678 20.957480603315698 C 9.934060104030113 21.902362493079476 9.262328271371775 22.645670177429682 8.372993401536501 23.187402439868357 C 7.483658531701227 23.729134702307032 6.515482043188495 24 5.468463665316678 24 Z M 19.754587851292257 9.977952611727977 C 20.032110801075227 9.70078725138987 20.170871655654643 9.366929121843473 20.170871655654643 8.976377952755906 C 20.170871655654643 8.585826783668338 20.032110801075227 8.251968654121939 19.754587851292257 7.974803293783833 C 19.477064901509287 7.697637933445727 19.142775412433497 7.559055118110236 18.751720354007386 7.559055118110236 C 18.360665295581274 7.559055118110236 18.026377250140843 7.697637933445727 17.748854300357873 7.974803293783833 C 17.471331350574903 8.251968654121939 17.332569052360128 8.585826783668338 17.332569052360128 8.976377952755906 C 17.332569052360128 9.366929121843473 17.471331350574903 9.70078725138987 17.748854300357873 9.977952611727977 C 18.026377250140843 10.255117972066083 18.360665295581274 10.393700787401574 18.751720354007386 10.393700787401574 C 19.142775412433497 10.393700787401574 19.477064901509287 10.255117972066083 19.754587851292257 9.977952611727977 Z M 22.78211062813974 6.954330564483882 C 23.05963357792271 6.677165204145776 23.198395876137486 6.3433070745993785 23.198395876137486 5.952755905511811 C 23.198395876137486 5.562204736424244 23.05963357792271 5.228346606877845 22.78211062813974 4.951181246539739 C 22.50458767835677 4.674015886201633 22.17029963291634 4.535433070866142 21.779244574490228 4.535433070866142 C 21.388189516064116 4.535433070866142 21.053900026988327 4.674015886201633 20.776377077205357 4.951181246539739 C 20.498854127422387 5.228346606877845 20.36009182920761 5.562204736424244 20.36009182920761 5.952755905511811 C 20.36009182920761 6.3433070745993785 20.498854127422387 6.677165204145776 20.776377077205357 6.954330564483882 C 21.053900026988327 7.2314959248219886 21.388189516064116 7.3700787401574805 21.779244574490228 7.3700787401574805 C 22.17029963291634 7.3700787401574805 22.50458767835677 7.2314959248219886 22.78211062813974 6.954330564483882 Z M 22.78211062813974 13.001575379859744 C 23.05963357792271 12.724410019521638 23.198395876137486 12.390551169087567 23.198395876137486 12 C 23.198395876137486 11.609448830912433 23.05963357792271 11.275590701366035 22.78211062813974 10.998425341027929 C 22.50458767835677 10.721259980689823 22.17029963291634 10.58267716535433 21.779244574490228 10.58267716535433 C 21.388189516064116 10.58267716535433 21.053900026988327 10.721259980689823 20.776377077205357 10.998425341027929 C 20.498854127422387 11.275590701366035 20.36009182920761 11.609448830912433 20.36009182920761 12 C 20.36009182920761 12.390551169087567 20.498854127422387 12.724410019521638 20.776377077205357 13.001575379859744 C 21.053900026988327 13.27874074019785 21.388189516064116 13.417322834645669 21.779244574490228 13.417322834645669 C 22.17029963291634 13.417322834645669 22.50458767835677 13.27874074019785 22.78211062813974 13.001575379859744 Z M 25.809633404987224 9.977952611727977 C 26.087156354770194 9.70078725138987 26.22591720934961 9.366929121843473 26.22591720934961 8.976377952755906 C 26.22591720934961 8.585826783668338 26.087156354770194 8.251968654121939 25.809633404987224 7.974803293783833 C 25.532110455204254 7.697637933445727 25.197820966128464 7.559055118110236 24.806765907702353 7.559055118110236 C 24.41571084927624 7.559055118110236 24.08142280383581 7.697637933445727 23.80389985405284 7.974803293783833 C 23.52637690426987 8.251968654121939 23.387616049690454 8.585826783668338 23.387616049690454 8.976377952755906 C 23.387616049690454 9.366929121843473 23.52637690426987 9.70078725138987 23.80389985405284 9.977952611727977 C 24.08142280383581 10.255117972066083 24.41571084927624 10.393700787401574 24.806765907702353 10.393700787401574 C 25.197820966128464 10.393700787401574 25.532110455204254 10.255117972066083 25.809633404987224 9.977952611727977 Z M 11.949254970414662 12.387402151513287 C 12.157397188391089 12.179528131259708 12.26146782368645 11.924409453324447 12.26146782368645 11.622047244094489 L 12.26146782368645 10.053543451264149 L 13.831995841630226 10.053543451264149 C 14.134748146383137 10.053543451264149 14.390195903997462 9.949606159540611 14.598338121973889 9.741732139287032 C 14.806480339950316 9.533858119033454 14.910551697063356 9.278740161985862 14.910551697063356 8.976377952755906 C 14.910551697063356 8.674015743525949 14.806480339950316 8.418897786478357 14.598338121973889 8.211023766224779 C 14.390195903997462 8.0031497459712 14.134748146383137 7.899212454247662 13.831995841630226 7.899212454247662 L 12.26146782368645 7.899212454247662 L 12.26146782368645 6.330708661417323 C 12.26146782368645 6.028346452187366 12.157397188391089 5.773228495139775 11.949254970414662 5.565354474886195 C 11.741112752438235 5.357480454632616 11.48566571664159 5.253543523352916 11.182913411888679 5.253543523352916 C 10.880161107135768 5.253543523352916 10.624713349521443 5.357480454632616 10.416571131545016 5.565354474886195 C 10.20842891356859 5.773228495139775 10.104358278273226 6.028346452187366 10.104358278273226 6.330708661417323 L 10.104358278273226 7.899212454247662 L 8.53383026032945 7.899212454247662 C 8.23107795557654 7.899212454247662 7.975630919779896 8.0031497459712 7.767488701803468 8.211023766224779 C 7.55934648382704 8.418897786478357 7.455275848531678 8.674015743525949 7.455275848531678 8.976377952755906 C 7.455275848531678 9.278740161985862 7.55934648382704 9.533858119033454 7.767488701803468 9.741732139287032 C 7.975630919779896 9.949606159540611 8.23107795557654 10.053543451264149 8.53383026032945 10.053543451264149 L 10.104358278273226 10.053543451264149 L 10.104358278273226 11.622047244094489 C 10.104358278273226 11.924409453324447 10.20842891356859 12.179528131259708 10.416571131545016 12.387402151513287 C 10.624713349521443 12.595276171766866 10.880161107135768 12.699213463490404 11.182913411888679 12.699213463490404 C 11.48566571664159 12.699213463490404 11.741112752438235 12.595276171766866 11.949254970414662 12.387402151513287 Z"
                                            }

                                            Behavior on fillColor {
                                                ColorAnimation {
                                                    duration: Theme.animationDuration
                                                    easing.type: Theme.easingStandard
                                                }
                                            }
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

                            Item {
                                id: audio_file
                                anchors.centerIn: parent
                                height: 35
                                width: 35

                                Shape {
                                    x: 5.03
                                    y: 1.86
                                    height: 31.28
                                    width: 24.95

                                    ShapePath {
                                        id: audio_file_1_ShapePath0
                                        fillColor: currentTab === 2 ? Theme.accent : (browserNavButton.hovered ? Theme.accent : Theme.text)
                                        fillRule: ShapePath.WindingFill
                                        joinStyle: ShapePath.MiterJoin
                                        strokeColor: "transparent"
                                        strokeStyle: ShapePath.SolidLine
                                        strokeWidth: 0.03

                                        PathSvg {
                                            id: audio_file_1_ShapePath0_PathSvg0
                                            path: "M 10.4671878180575 26.9299485286077 C 11.4965280865709 26.9299485286077 12.3687935627801 26.5756944380701 13.0839845813404 25.8671875 C 13.7991755999006 25.1586805619299 14.1567707506215 24.2964407491187 14.1567707506215 23.2804684440295 L 14.1567707506215 16.9440104166667 L 18.8489586305899 16.9440104166667 L 18.8489586305899 13.8559892773628 L 12.5927083789408 13.8559892773628 L 12.5927083789408 20.2927092512449 C 12.2852431026885 20.0520842416833 11.9510417164971 19.8749572083664 11.5901041964626 19.761328736941 C 11.2291666764281 19.6477002655156 10.8570006361038 19.5908863345782 10.4736047846765 19.5908863345782 C 9.43330264439604 19.5908863345782 8.55729419263456 19.9484814796597 7.84557890350522 20.663672486941 C 7.13359622483079 21.3788634942224 6.77760412056729 22.2477870893975 6.77760412056729 23.2704433202744 C 6.77760412056729 24.2930995511512 7.1352000362145 25.1586805619299 7.85039105477473 25.8671875 C 8.56558207333496 26.5756944380701 9.43784754954414 26.9299485286077 10.4671878180575 26.9299485286077 Z M 3.00781254743456 31.28125 C 2.18059726145576 31.28125 1.47249127701013 30.9867505636066 0.88349473752134 30.3977540334066 C 0.294498198032554 29.8087575032065 0 29.1006527729332 0 28.2734375 L 0 3.0078125 C 0 2.18059722706676 0.294498198032554 1.47249249679347 0.88349473752134 0.883495966593424 C 1.47249127701013 0.29449943639338 2.18059726145576 0 3.00781254743456 0 L 15.6807303318704 0 L 24.9447923660278 9.24401087562243 L 24.9447923660278 28.2734375 C 24.9447923660278 29.1006527729332 24.6502929249901 29.8087575032065 24.0612963855013 30.3977540334066 C 23.4722998460125 30.9867505636066 22.7641951045721 31.28125 21.9369798185933 31.28125 L 3.00781254743456 31.28125 Z M 14.1968758358322 10.7479171256224 L 21.9369798185933 10.7479171256224 L 14.1968758358322 3.0078125 L 14.1968758358322 10.7479171256224 Z"
                                        }

                                        Behavior on fillColor {
                                            ColorAnimation {
                                                duration: Theme.animationDuration
                                                easing.type: Theme.easingStandard
                                            }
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

                            Item {
                                id: instant_mix
                                anchors.centerIn: parent
                                height: 35
                                width: 35

                                Shape {
                                    x: 2.29
                                    y: 3.98
                                    height: 27.03
                                    width: 30.41

                                    ShapePath {
                                        id: instant_mix_1_ShapePath0
                                        fillColor: currentTab === 5 ? Theme.accent : (hircEditorNavButton.hovered ? Theme.accent : Theme.text)
                                        fillRule: ShapePath.WindingFill
                                        joinStyle: ShapePath.MiterJoin
                                        strokeColor: "transparent"
                                        strokeStyle: ShapePath.SolidLine
                                        strokeWidth: 0.03

                                        PathSvg {
                                            id: instant_mix_1_ShapePath0_PathSvg0
                                            path: "M 3.3792 27.0333 L 3.3792 15.2062 L 0 15.2062 L 0 11.8271 L 10.1375 11.8271 L 10.1375 15.2062 L 6.7583 15.2062 L 6.7583 27.0333 L 3.3792 27.0333 Z M 3.3792 8.4479 L 3.3792 0 L 6.7583 0 L 6.7583 8.4479 L 3.3792 8.4479 Z M 10.1375 8.4479 L 10.1375 5.0687 L 13.5167 5.0687 L 13.5167 0 L 16.8958 0 L 16.8958 5.0687 L 20.275 5.0687 L 20.275 8.4479 L 10.1375 8.4479 Z M 13.5167 27.0333 L 13.5167 11.8271 L 16.8958 11.8271 L 16.8958 27.0333 L 13.5167 27.0333 Z M 23.6542 27.0333 L 23.6542 21.9646 L 20.275 21.9646 L 20.275 18.5854 L 30.4125 18.5854 L 30.4125 21.9646 L 27.0333 21.9646 L 27.0333 27.0333 L 23.6542 27.0333 Z M 23.6542 15.2062 L 23.6542 0 L 27.0333 0 L 27.0333 15.2062 L 23.6542 15.2062 Z"
                                        }

                                        Behavior on fillColor {
                                            ColorAnimation {
                                                duration: Theme.animationDuration
                                                easing.type: Theme.easingStandard
                                            }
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

                            Item {
                                id: conversion_icon
                                anchors.centerIn: parent
                                height: 34
                                width: 34

                                Image {
                                    id: conversion_image
                                    anchors.fill: parent
                                    source: Theme.asset("ConversionPageIcon.png")
                                    fillMode: Image.PreserveAspectFit
                                    visible: false
                                }

                                MultiEffect {
                                    anchors.fill: parent
                                    source: conversion_image
                                    colorization: 1.0
                                    colorizationColor: currentTab === 3 ? Theme.accent : (conversion.hovered ? Theme.accent : Theme.text)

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

                            Item {
                                anchors.centerIn: parent
                                height: 27
                                width: 30.37

                                Item {
                                    id: filter
                                    height: 27
                                    width: 30.37

                                    Shape {
                                        id: _vector
                                        height: 27
                                        width: 30.37

                                        ShapePath {
                                            id: _vector_ShapePath0
                                            fillColor: currentTab === 4 ? Theme.accent : (settingsNavButton.hovered ? Theme.accent : Theme.text)
                                            fillRule: ShapePath.WindingFill
                                            joinStyle: ShapePath.MiterJoin
                                            strokeColor: "transparent"
                                            strokeStyle: ShapePath.SolidLine
                                            strokeWidth: 1

                                            PathSvg {
                                                id: _vector_ShapePath0_PathSvg0
                                                path: "M 25.15221540344901 16.735964430047776 C 28.037824253720522 16.735964430047776 30.374998092651367 19.03380828413089 30.374998092651367 21.8688106957049 C 30.374998092651367 24.70215524067138 28.037824253720522 27 25.15221540344901 27 C 22.268294111811908 27 19.92943126585387 24.70215524067138 19.92943126585387 21.8688106957049 C 19.92943126585387 19.03380828413089 22.268294111811908 16.735964430047776 25.15221540344901 16.735964430047776 Z M 12.276493171855146 19.679889420037775 C 13.540423533182787 19.679889420037775 14.56641808475897 20.687890693899238 14.56641808475897 21.929654780404338 C 14.56641808475897 23.169761181351006 13.540423533182787 24.179420140770905 12.276493171855146 24.179420140770905 L 2.289924550805631 24.179420140770905 C 1.0259941894779898 24.179420140770905 0 23.169761181351006 0 21.929654780404338 C 0 20.687890693899238 1.0259941894779898 19.679889420037775 2.289924550805631 19.679889420037775 L 12.276493171855146 19.679889420037775 Z M 5.222783051300553 0 C 8.108391901572066 0 10.445566102601106 2.2978440351322154 10.445566102601106 5.131188580098696 C 10.445566102601106 7.966190991672706 8.108391901572066 10.264034845755823 5.222783051300553 10.264034845755823 C 2.3388617596634504 10.264034845755823 4.518884982224506e-14 7.966190991672706 4.518884982224506e-14 5.131188580098696 C 4.518884982224506e-14 2.2978440351322154 2.3388617596634504 0 5.222783051300553 0 Z M 28.086760557332855 2.8830812673887602 C 29.349003450550637 2.8830812673887602 30.374998092651367 3.8910822696765766 30.374998092651367 5.131188580098696 C 30.374998092651367 6.372952757128345 29.349003450550637 7.380953216268862 28.086760557332855 7.380953216268862 L 18.100192298381533 7.380953216268862 C 16.83626193705389 7.380953216268862 15.81026738547771 6.372952757128345 15.81026738547771 5.131188580098696 C 15.81026738547771 3.8910822696765766 16.83626193705389 2.8830812673887602 18.100192298381533 2.8830812673887602 L 28.086760557332855 2.8830812673887602 Z"
                                            }

                                            Behavior on fillColor {
                                                ColorAnimation {
                                                    duration: Theme.animationDuration
                                                    easing.type: Theme.easingStandard
                                                }
                                            }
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

                            Text {
                                text: "▾"
                                color: Theme.accent
                                font.pixelSize: 11
                                font.bold: true
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.margins: 4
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

                                            Text {
                                                id: itemCheck
                                                anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                text: gameItem.isActiveGame ? "✓" : ""
                                                color: gameItem.itemAccent
                                                font.pixelSize: 14
                                                font.bold: true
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
            width: toastContent.width + 50
            height: Math.max(70, toastText.height + 24)
            radius: 35
            color: "transparent"
            z: 1000

            Rectangle {
                id: toastBackground
                anchors.fill: parent
                radius: 35
                color: Theme.accent

                Rectangle {
                    anchors.fill: parent
                    anchors.topMargin: 4
                    radius: 35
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
                    font.pixelSize: 22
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
                    to: -80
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

                    Text {
                        text: "\u2B07"
                        color: Theme.accent
                        font.pixelSize: 64
                        anchors.horizontalCenter: parent.horizontalCenter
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
