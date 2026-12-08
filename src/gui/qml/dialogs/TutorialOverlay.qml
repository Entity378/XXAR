import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Item {
    id: tutorialRoot
    visible: false
    anchors.fill: parent

    property bool modCreationEnabled: false
    property var appRoot: null
    readonly property bool inZenlessZoneZero: gameShort === "ZZZ"

    property bool showingIntro: false
    property int currentSection: 0
    property int currentMessageIndex: 0

    signal requestPageChange(int tabIndex)
    signal tutorialFinished()

    function modManagerMessages() {
        var messages = [
            { text: qsTranslate("Application", "You're here. i'll show you how this works."), highlight: "" },
            { text: qsTranslate("Application", "These buttons. use them."), highlight: "tutorialButtonRow" },
            { text: qsTranslate("Application", "This installs %1 mod packages. self explanatory.").arg(modFileExt), highlight: "tutorialInstallButton" },
            { text: qsTranslate("Application", "This one imports non-%1 mods and converts them.").arg(appName), highlight: "tutorialImportButton" },
            { text: qsTranslate("Application", "Remove button. select a mod first, then press it."), highlight: "tutorialRemoveButton" },
            { text: qsTranslate("Application", "When you're done picking mods, apply. nothing happens until you do."), highlight: "tutorialApplyButton" },
            { text: "", highlight: "tutorialApplyButton", sticker: "MiyabiMelon.png" },
            { text: qsTranslate("Application", "Oh and if you ever wanted to ask me something, im all ears (DM Entity378 on Discord or make an issue on the github)."), highlight: "tutorialApplyButton" },
        ]
        if (!inZenlessZoneZero) {
            messages.unshift({ text: qsTranslate("Application", "Oh hey... looks like i'm in the wrong game."), highlight: "" },
                             { text: qsTranslate("Application", "Doesn't matter i know how audio mods work. i trained for this."), highlight: "" })
        }
        return messages
    }

    property var tutorialData: [
        {
            tabIndex: 1,
            sectionTitle: qsTranslate("Application", "Mod Manager"),
            messages: modManagerMessages()
        },
        {
            tabIndex: 0,
            sectionTitle: qsTranslate("Application", "GameBanana"),
            messages: [
                { text: qsTranslate("Application", "GameBanana. browse and download mods made by the community."), highlight: "" },
                { text: qsTranslate("Application", "Search by name, or sort by downloads, likes, or newest."), highlight: "tutorialGameBananaToolbar" },
                { text: qsTranslate("Application", "The search bar. type anything."), highlight: "tutorialGameBananaSearch" },
                { text: qsTranslate("Application", "Sort options. default puts %1-native mods first.").arg(appName), highlight: "tutorialGameBananaSort" },
                { text: qsTranslate("Application", "The mod grid. click a card to see details, screenshots, and files."), highlight: "tutorialGameBananaGrid" },
                { text: qsTranslate("Application", "Mods with the %1 badge install directly. others you download and install manually.").arg(appName), highlight: "tutorialGameBananaGrid" },
            ]
        },
        {
            tabIndex: 2,
            sectionTitle: qsTranslate("Application", "Audio Browser"),
            messages: [
                { text: qsTranslate("Application", "Audio Browser. Yanagi's favorite tab, apparently."), highlight: "" },
                { text: qsTranslate("Application", "These tabs switch between music / sfx, and voice audio. pick one."), highlight: "tutorialLanguageTabs" },
                { text: qsTranslate("Application", "Search bar. type an ID, name, or tag. it finds things."), highlight: "tutorialSearchInput" },
                { text: qsTranslate("Application", "The audio tree. every sound file in the game is in here."), highlight: "tutorialTreeList" },
                { text: qsTranslate("Application", "Open a PCK File then a BNK file and then play a WEM file (WEM files are the audio)."), highlight: "tutorialTreeList" },
                { text: qsTranslate("Application", "Right-click a file to replace it or mute it."), highlight: "tutorialTreeList" },
                { text: qsTranslate("Application", "You can also rename and tag a sound by right-clicking."), highlight: "tutorialTreeList" },
                { text: qsTranslate("Application", "Audio player. play, pause, stop. you've seen one before."), highlight: "tutorialAudioPlayer" },
                { text: qsTranslate("Application", "Got a %1 mod already? import it here if you want to keep editing it.").arg(modFileExt), highlight: "tutorialImportModButton" },
                { text: qsTranslate("Application", "Shows your changes. also where you apply them for in-game testing."), highlight: "tutorialShowChangesButton" },
                { text: qsTranslate("Application", "Export. packages everything into a %1 mod.").arg(modFileExt), highlight: "tutorialExportButton" },
                { text: qsTranslate("Application", "Reset. wipes all changes. also required if you have mods enabled in the mod manager."), highlight: "tutorialResetButton" }
            ]
        },
        {
            tabIndex: 3,
            sectionTitle: qsTranslate("Application", "Audio Conversion"),
            messages: [
                { text: qsTranslate("Application", "Audio Converter. last one."), highlight: "" },
                { text: qsTranslate("Application", "Conversion mode. WEM to WAV, WAV to WEM. pick whichever."), highlight: "tutorialModeCombo" },
                { text: qsTranslate("Application", "Input goes here. file or folder, doesn't matter."), highlight: "tutorialInputField" },
                { text: qsTranslate("Application", "Or just use these."), highlight: "tutorialBrowseRow" },
                { text: qsTranslate("Application", "Output directory. leave it empty and it saves next to the original."), highlight: "tutorialOutputField" },
                { text: qsTranslate("Application", "Sample rate. 48000 is fine. don't change it unless you actually know why."), highlight: "tutorialSampleRate" },
                { text: qsTranslate("Application", "Press convert. done."), highlight: "tutorialConvertButton" },
                { text: qsTranslate("Application", "..that's everything."), highlight: "" }
            ]
        }
    ]

    function getVisibleSections() {
        if (modCreationEnabled) return tutorialData

        return [tutorialData[0], tutorialData[1]]
    }

    function getCurrentMessage() {
        var sections = getVisibleSections()
        if (currentSection >= sections.length) return null
        var sec = sections[currentSection]
        if (currentMessageIndex >= sec.messages.length) return null
        return sec.messages[currentMessageIndex]
    }

    function getCurrentSection() {
        var sections = getVisibleSections()
        if (currentSection >= sections.length) return null
        return sections[currentSection]
    }

    function getTotalSections() {
        return getVisibleSections().length
    }

    function start() {
        currentSection = 0
        currentMessageIndex = 0
        chatListModel.clear()
        visible = true
        showingIntro = true
        var sndUrl = Qt.resolvedUrl(Theme.asset("Knock-Knock-audio.wav")).toString()
        if (modManagerBackend) modManagerBackend.playSound(sndUrl)
        knockLoopTimer.restart()
    }

    function answerCall() {
        showingIntro = false
        knockLoopTimer.stop()

        var sec = getCurrentSection()
        if (sec) requestPageChange(sec.tabIndex)

        updateTimer.start()
    }

    function advance() {
        var sections = getVisibleSections()
        var sec = sections[currentSection]

        if (currentMessageIndex < sec.messages.length - 1) {
            currentMessageIndex++
            addCurrentMessageToChat()
            updateSpotlight()
        } else if (currentSection < sections.length - 1) {
            currentSection++
            currentMessageIndex = 0
            chatListModel.clear()

            var nextSec = sections[currentSection]
            requestPageChange(nextSec.tabIndex)

            updateTimer.start()
        } else {
            finish()
        }
    }

    function finish() {
        visible = false
        currentSection = 0
        currentMessageIndex = 0
        chatListModel.clear()
        tutorialFinished()
    }

    function addCurrentMessageToChat() {
        var message = getCurrentMessage()
        if (message) {
            chatListModel.append({
                messageText: message.text || "",
                stickerSource: message.sticker || ""
            })
            chatListView.positionViewAtEnd()
        }
    }

    Timer {
        id: updateTimer
        interval: 300
        onTriggered: {
            addCurrentMessageToChat()
            updateSpotlight()
        }
    }

    property real spotX: 0
    property real spotY: 0
    property real spotW: 0
    property real spotH: 0
    property bool hasSpotlight: false

    Behavior on spotX { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    Behavior on spotY { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    Behavior on spotW { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    Behavior on spotH { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }

    function findItemByObjectName(root, name) {
        if (!root) return null
        if (root.objectName === name) return root
        for (var i = 0; i < root.children.length; i++) {
            var found = findItemByObjectName(root.children[i], name)
            if (found) return found
        }
        return null
    }

    function updateSpotlight() {
        var message = getCurrentMessage()
        if (!message || !message.highlight || message.highlight === "") {
            hasSpotlight = false
            return
        }

        var item = findItemByObjectName(appRoot, message.highlight)
        if (!item) {
            hasSpotlight = false
            return
        }

        var mapped = item.mapToItem(tutorialRoot, 0, 0)
        var pad = 8
        spotX = mapped.x - pad
        spotY = mapped.y - pad
        spotW = item.width + pad * 2
        spotH = item.height + pad * 2
        hasSpotlight = true
    }

    Rectangle {
        id: topDark
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: hasSpotlight ? spotY : parent.height
        color: Theme.withAlpha(Theme.shadow, 0.8)
        Behavior on height { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }

        MouseArea { anchors.fill: parent; onClicked: {} }
    }

    Rectangle {
        id: leftDark
        anchors.left: parent.left
        anchors.top: topDark.bottom
        width: hasSpotlight ? spotX : 0
        height: hasSpotlight ? spotH : 0
        color: Theme.withAlpha(Theme.shadow, 0.8)
        Behavior on width { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }

        MouseArea { anchors.fill: parent; onClicked: {} }
    }

    Rectangle {
        id: rightDark
        anchors.right: parent.right
        anchors.top: topDark.bottom
        width: hasSpotlight ? (parent.width - spotX - spotW) : 0
        height: hasSpotlight ? spotH : 0
        color: Theme.withAlpha(Theme.shadow, 0.8)
        Behavior on width { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }

        MouseArea { anchors.fill: parent; onClicked: {} }
    }

    Rectangle {
        id: bottomDark
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: hasSpotlight ? (parent.height - spotY - spotH) : 0
        color: Theme.withAlpha(Theme.shadow, 0.8)
        Behavior on height { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }

        MouseArea { anchors.fill: parent; onClicked: {} }
    }

    Rectangle {
        x: spotX
        y: spotY
        width: spotW
        height: spotH
        color: "transparent"
        border.color: Theme.accent
        border.width: 2
        radius: 8
        visible: hasSpotlight
        opacity: pulseAnim.running ? pulseAnim._opacity : 1.0

        property real _pulseOpacity: 1.0

        SequentialAnimation {
            id: pulseAnim
            running: hasSpotlight
            loops: Animation.Infinite
            property real _opacity: 1.0

            NumberAnimation { target: pulseAnim; property: "_opacity"; from: 1.0; to: 0.3; duration: 800; easing.type: Easing.InOutSine }
            NumberAnimation { target: pulseAnim; property: "_opacity"; from: 0.3; to: 1.0; duration: 800; easing.type: Easing.InOutSine }
        }

        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    }

    Timer {
        id: knockLoopTimer
        interval: 2345
        repeat: true
        running: showingIntro
        onTriggered: if (modManagerBackend) modManagerBackend.playSound(Qt.resolvedUrl(Theme.asset("Knock-Knock-audio.wav")).toString())
    }

    Rectangle {
        id: introOverlay
        anchors.fill: parent
        color: Theme.withAlpha(Theme.shadow, 0.8)
        visible: showingIntro
        z: 100

        MouseArea { anchors.fill: parent; onClicked: {} }

        Column {
            anchors.centerIn: parent
            spacing: 28

            Item {
                width: 140
                height: 140
                anchors.horizontalCenter: parent.horizontalCenter
                clip: false

                Image {
                    id: phoneImage
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.verticalCenterOffset: bobOffset
                    width: 120
                    height: 120
                    source: Theme.asset("Knock-Knock.png")
                    fillMode: Image.PreserveAspectFit
                    mipmap: true
                    transformOrigin: Item.Bottom

                    property real bobOffset: 0
                }

                // In ZZZ Miyabi calls, so the phone knocks like the game's own incoming calls.
                SequentialAnimation {
                    running: showingIntro && inZenlessZoneZero
                    loops: Animation.Infinite
                    // Knock 1 (~0ms)
                    NumberAnimation { target: phoneImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                    // Gap to knock 2 (~257ms)
                    PauseAnimation { duration: 167 }
                    // Knock 2 (~257ms)
                    NumberAnimation { target: phoneImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                    // Gap to knock 3 (~925ms)
                    PauseAnimation { duration: 578 }
                    // Knock 3 (~925ms)
                    NumberAnimation { target: phoneImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                    // Gap to knock 4 (~1167ms)
                    PauseAnimation { duration: 152 }
                    // Knock 4 (~1167ms)
                    NumberAnimation { target: phoneImage; property: "rotation"; to: -6; duration: 30; easing.type: Easing.OutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  6; duration: 35; easing.type: Easing.InOutQuad }
                    NumberAnimation { target: phoneImage; property: "rotation"; to:  0; duration: 25; easing.type: Easing.InQuad }
                    // Tail silence to match 2345ms total loop
                    PauseAnimation { duration: 1087 }
                }

                // In the other games she sends a message instead: the phone bobs once and a badge pops in.
                SequentialAnimation {
                    running: showingIntro && !inZenlessZoneZero
                    loops: 1
                    NumberAnimation { target: phoneImage; property: "bobOffset"; to: -14; duration: 220; easing.type: Easing.OutQuad }
                    NumberAnimation { target: phoneImage; property: "bobOffset"; to: 3;   duration: 360; easing.type: Easing.InQuad }
                    NumberAnimation { target: phoneImage; property: "bobOffset"; to: 0;   duration: 160; easing.type: Easing.OutQuad }
                    PauseAnimation { duration: 100 }
                    NumberAnimation { target: notifBadge; property: "badgeScale"; from: 0; to: 1.3; duration: 150; easing.type: Easing.OutBack }
                    NumberAnimation { target: notifBadge; property: "badgeScale"; to: 1.0; duration: 120; easing.type: Easing.InQuad }
                }

                Rectangle {
                    id: notifBadge
                    visible: !inZenlessZoneZero
                    width: 30
                    height: 30
                    radius: 13
                    color: Theme.badge
                    x: parent.width - 26
                    y: 4

                    property real badgeScale: inZenlessZoneZero ? 1 : 0
                    transform: Scale {
                        origin.x: notifBadge.width / 2
                        origin.y: notifBadge.height / 2
                        xScale: notifBadge.badgeScale
                        yScale: notifBadge.badgeScale
                    }

                    Text {
                        anchors.centerIn: parent
                        text: "1"
                        color: Theme.textOnColor
                        font.pixelSize: 13
                        font.bold: true
                    }
                }
            }

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "Hoshimi Miyabi"
                color: Theme.accent
                font.family: Theme.fontFamilyChat
                font.pixelSize: 18
            }

            Row {
                anchors.horizontalCenter: parent.horizontalCenter

                property int dotCount: 0

                Timer {
                    interval: 600
                    running: true
                    repeat: true
                    onTriggered: parent.dotCount = (parent.dotCount + 1) % 3
                }

                Text {
                    text: inZenlessZoneZero ? qsTranslate("Application", "incoming call") : qsTranslate("Application", "new message")
                    color: Theme.textDescription
                    font.family: Theme.fontFamilyChat
                    font.pixelSize: 14
                }

                // Fixed-width dot area sized to "..."
                Item {
                    width: callDotRef.implicitWidth
                    height: callDotRef.implicitHeight

                    Text {
                        id: callDotRef
                        visible: false
                        text: "..."
                        font.family: Theme.fontFamilyChat
                        font.pixelSize: 14
                    }

                    Text {
                        anchors.left: parent.left
                        text: ".".repeat(parent.parent.dotCount + 1)
                        color: Theme.textDescription
                        font.family: Theme.fontFamilyChat
                        font.pixelSize: 14
                    }
                }
            }

            UiButton {
                anchors.horizontalCenter: parent.horizontalCenter
                implicitWidth: 160
                implicitHeight: 50
                text: inZenlessZoneZero ? qsTranslate("Application", "Answer") : qsTranslate("Application", "Open")
                buttonRadius: 25
                fontFamily: Theme.fontFamilyChat
                fontSize: 18
                pressedScale: 0.95
                allowDuringWrite: true
                onClicked: answerCall()
            }
        }
    }

    ListModel {
        id: chatListModel
    }

    property bool chatOnRight: hasSpotlight ? (spotX < tutorialRoot.width / 2) : true
    Behavior on chatOnRight { enabled: false }

    Rectangle {
        id: chatPanel
        width: Math.min(520, tutorialRoot.width * 0.45)
        height: Math.min(600, tutorialRoot.height * 0.75)

        x: chatOnRight ? (tutorialRoot.width - width - 40) : 40
        y: Math.max(40, (tutorialRoot.height - height) / 2)

        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.chatPanelTop }
            GradientStop { position: 1.0; color: Theme.chatPanelBottom }
        }
        radius: 20
        border.color: Theme.border
        border.width: 1

        visible: !showingIntro
        opacity: 0
        scale: 0.88

        Behavior on x { NumberAnimation { duration: 400; easing.type: Easing.OutCubic } }

        onVisibleChanged: {
            if (visible) {
                panelEnterAnim.start()
            }
        }

        ParallelAnimation {
            id: panelEnterAnim
            NumberAnimation { target: chatPanel; property: "opacity"; from: 0; to: 1; duration: 350; easing.type: Easing.OutCubic }
            NumberAnimation { target: chatPanel; property: "scale";   from: 0.88; to: 1.0; duration: 350; easing.type: Easing.OutBack }
        }

        MouseArea { anchors.fill: parent; onClicked: {} }

        Column {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12

            Row {
                width: parent.width
                spacing: 10

                Image {
                    width: 38
                    height: 38
                    source: Theme.asset("IconMessageRoleCircle07.png")
                    fillMode: Image.PreserveAspectFit
                    mipmap: true
                }

                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 48
                    spacing: 2

                    Text {
                        text: "Hoshimi Miyabi"
                        color: Theme.accent
                        font.family: Theme.fontFamilyChat
                        font.pixelSize: 16
                        font.bold: false
                    }

                    Text {
                        text: qsTranslate("Application", "%1 Expert - Chief of Hollow Special Operations Section 6").arg(appName)
                        color: Theme.textDescription
                        font.family: Theme.fontFamilyChat
                        font.pixelSize: 12
                        width: parent.width
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 8

                Repeater {
                    model: getTotalSections()
                    Rectangle {
                        width: index === currentSection ? 24 : 8
                        height: 8
                        radius: 4
                        color: index <= currentSection ? Theme.accent : Theme.controlOff
                        Behavior on width { NumberAnimation { duration: 200 } }
                        Behavior on color { ColorAnimation { duration: 200 } }
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 1
                color: Theme.border
            }

            ListView {
                id: chatListView
                width: parent.width
                height: parent.height - 185
                clip: true
                spacing: 12
                model: chatListModel
                boundsBehavior: Flickable.StopAtBounds

                delegate: Row {
                    width: chatListView.width
                    spacing: 8
                    leftPadding: 4

                    Image {
                        width: 40
                        height: 40
                        source: Theme.asset("IconMessageRoleCircle07.png")
                        fillMode: Image.PreserveAspectFit
                        mipmap: true
                        anchors.top: parent.top
                    }

                    Item {
                        property real maxBubbleWidth: chatListView.width - 52
                        width: maxBubbleWidth
                        height: bubbleRectangle.height

                        Image {
                            x: -10
                            y: 0
                            width: 14
                            height: 16
                            source: Theme.asset("chat_message_arrow_left_.png")
                            fillMode: Image.PreserveAspectFit
                        }

                        Rectangle {
                            id: bubbleRectangle
                            width: model.stickerSource !== "" ? (stickerImage.width + 20) : Math.min(bubbleText.implicitWidth + 24, parent.maxBubbleWidth)
                            height: model.stickerSource !== "" ? (stickerImage.height + 20) : (bubbleText.height + 20)
                            color: Theme.bubble
                            radius: 15

                            Text {
                                id: bubbleText
                                anchors.left: parent.left
                                anchors.top: parent.top
                                anchors.margins: 10
                                width: parent.parent.maxBubbleWidth - 24
                                text: model.messageText
                                color: Theme.bubbleText
                                font.family: Theme.fontFamilyChat
                                font.pixelSize: 14
                                wrapMode: Text.WordWrap
                                visible: model.stickerSource === ""
                            }

                            Image {
                                id: stickerImage
                                anchors.centerIn: parent
                                width: 120
                                height: 120
                                // Miyabi tells the tutorial in every game and theme, so her stickers are always ZZZ's.
                                source: model.stickerSource !== "" ? Theme.gameAsset("zzz", model.stickerSource) : ""
                                fillMode: Image.PreserveAspectFit
                                mipmap: true
                                visible: model.stickerSource !== ""
                            }
                        }
                    }
                }

                add: Transition {
                    NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 200 }
                    NumberAnimation { property: "y"; from: 20; duration: 200; easing.type: Easing.OutQuad }
                }
            }

            Column {
                width: parent.width
                spacing: 8

                UiButton {
                    id: nextButton
                    implicitWidth: parent.width
                    implicitHeight: 44
                    text: {
                        var sections = getVisibleSections()
                        var sec = sections[currentSection]
                        if (!sec) return qsTranslate("Application", "Got it!")

                        if (currentMessageIndex < sec.messages.length - 1) {
                            return qsTranslate("Application", "Next")
                        } else if (currentSection < sections.length - 1) {
                            return qsTranslate("Application", "Next Page") + " \u2192"
                        } else {
                            return qsTranslate("Application", "Got it!")
                        }
                    }
                    buttonRadius: 22
                    fontFamily: Theme.fontFamilyChat
                    fontSize: 16
                    allowDuringWrite: true
                    onClicked: advance()
                }

                Text {
                    text: qsTranslate("Application", "Skip tutorial")
                    color: Theme.textDescription
                    font.family: Theme.fontFamilyChat
                    font.pixelSize: 12
                    topPadding: 12
                    anchors.horizontalCenter: parent.horizontalCenter

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        hoverEnabled: true
                        onEntered: parent.color = Theme.accent
                        onExited: parent.color = Theme.textDescription
                        onClicked: finish()
                    }
                }
            }
        }
    }
}
