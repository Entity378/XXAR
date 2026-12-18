import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15
import QtQuick.Effects
import "../app"
import "../components"
import "../dialogs"

Item {
    id: audioBrowser
    objectName: "audioBrowserPage"
    clip: true
    property bool changesDialogOpen: changesOverlay.visible && !changesOverlay.closing

    signal languageTabChanged(int index)
    signal searchRequested(string query)
    signal clearSearchRequested()
    signal mergeWemToggled(bool checked)
    signal hideUselessPckToggled(bool checked)
    signal hideEmptyBnkToggled(bool checked)
    signal normalizeAudioToggled(bool checked)
    signal normalizeTargetLufsSet(int lufs)
    signal changeLoopPointModeSet(string pckKey, string replacementKey, string mode)
    signal changeLoopPointManualMsSet(string pckKey, string replacementKey, string durationText)
    signal changeVolumeEnabledSet(string pckKey, string replacementKey, bool enabled)
    signal changeVolumeDbSet(string pckKey, string replacementKey, string volumeDb)
    signal treeItemExpanded(string itemId, string itemType, string pckPath, string langId)

    signal treeItemDoubleClicked(string itemId, string itemType, string pckPath)
    signal tagSoundRequested(string itemId, string itemType, string pckPath)
    signal importModForEditingRequested()
    signal showChangesRequested()
    signal applyChangesRequested()
    signal removeChangesFromGameRequested()
    signal exportModRequested()
    signal createModPackageRequested(string name, string author, string version, string description, string thumbnailPath)
    signal resetAllRequested()
    signal removeChangeRequested(string pckKey, string fileId)
    signal navigateToChangeRequested(string pckKey, string fileId, string itemType, string bnkId)
    signal playReplacementRequested(string wemPath)
    signal playOriginalRequested(string fileId, string itemType, string pckPath, string bnkId, string langId)
    signal playRequested()
    signal pauseRequested()
    signal stopRequested()
    signal volumeAdjusted(int value)
    signal seekRequested(real position)
    signal openAudioFolderRequested(string folderType)
    signal downloadOfficialTagDatabaseRequested()
    signal applyOfficialTagDatabaseRequested(bool merge)
    signal dismissTagDatabaseNoticeRequested(bool dontShowAgain)
    signal openTagDatabaseFolderRequested()

    property real contextMenuX: 0
    property real contextMenuY: 0
    property string gameDirectory: ""
    property string statusText: qsTranslate("Application", "Select a game audio directory to start")
    property string nowPlayingText: qsTranslate("Application", "Not playing")
    property real playbackProgress: 0.0
    property string timeText: "00:00 / 00:00"
    property int volume: 50
    property bool isPlaying: false
    property bool isPaused: false
    property bool playbackEnabled: false
    property bool mergeWemChecked: false
    property bool hideUselessPckChecked: true
    property bool hideEmptyBnkChecked: true
    property bool normalizeAudioChecked: true
    property int normalizeTargetLufs: -9
    property string highlightItemId: ""
    property int changesCount: 0
    property bool changesInGame: false
    property bool tagDatabaseDownloading: false
    property int tagDatabaseEntryCount: 0
    property bool tagDatabaseNoticeVisible: false
    property int tagDatabaseNewCount: 0

    property string highlightPckPath: ""
    property bool sortBySizeAsc: false
    property bool sortByDurationAsc: false

    function formatDurationMicros(totalMicros) {
        var micros = Math.max(0, Math.round(Number(totalMicros) || 0))
        var ms = Math.floor(micros / 1000)
        var minutes = Math.floor(ms / 60000)
        var seconds = Math.floor((ms % 60000) / 1000)
        var millis = ms % 1000
        var text = `${minutes.toString().padStart(2,'0')}:${seconds.toString().padStart(2,'0')}.${millis.toString().padStart(3,'0')}`
        var fraction = micros % 1000
        if (fraction > 0)
            text += fraction.toString().padStart(3, '0').replace(/0+$/, '')
        return text
    }

    function parseDurationMicros(text) {
        // Accept "mm:ss.SSSSSS", "mm:ss", or plain milliseconds; return whole microseconds or null.
        var raw = String(text || "").trim()
        if (raw === "") return null
        if (raw.indexOf(":") === -1) {
            var asMs = Number(raw)
            return isNaN(asMs) ? null : Math.round(asMs * 1000)
        }
        var mmss = raw.split(":")
        if (mmss.length !== 2) return null
        var secMs = mmss[1].split(".")
        var minutes = parseInt(mmss[0], 10)
        var seconds = parseInt(secMs[0], 10)
        var micros = secMs.length > 1 ? parseInt((secMs[1] + "000000").slice(0, 6), 10) : 0
        if (isNaN(minutes) || isNaN(seconds) || isNaN(micros)) return null
        return (minutes * 60 + seconds) * 1000000 + micros
    }

    ListModel { id: languageTabsModel }
    ListModel { id: treeModel }

    UiPageFrame {
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Theme.spacingMedium
            spacing: Theme.spacingSmall

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spacingSmall
                visible: languageTabsModel.count > 0

                Row {
                    id: langTabs
                    objectName: "tutorialLanguageTabs"
                    spacing: Theme.spacingSmall

                    property int currentIndex: 0

                    Repeater {
                        model: languageTabsModel

                        Item {
                            height: Theme.buttonHeight
                            width: tabLabel.implicitWidth + 28

                            Rectangle {
                                anchors.fill: parent
                                color: {
                                    var active = langTabs.currentIndex === index
                                    if (active) return Theme.accent
                                    return tabMouse.pressed ? Theme.cardPressed
                                         : tabMouse.containsMouse ? Theme.cardHover
                                         : Theme.card
                                }
                                radius: Theme.radiusMedium
                                Behavior on color { ColorAnimation { duration: 100 } }
                            }

                            Text {
                                id: tabLabel
                                anchors.centerIn: parent
                                text: model.label
                                color: langTabs.currentIndex === index ? Theme.textOnAccent : Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                            }

                            UiMouseArea {
                                id: tabMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    langTabs.currentIndex = index
                                    languageTabChanged(index)
                                }
                            }
                        }
                    }
                }

                Item { Layout.fillWidth: true }

                ComboBox {
                    id: openFolderCombo
                    visible: gameDirectory !== ""
                    implicitWidth: findMatchingSoundButton.width
                    Layout.preferredHeight: Theme.buttonHeight
                    model: ["StreamingAssets", "Persistent"]
                    displayText: qsTranslate("Application", "Open Game Folder")
                    z: 100

                    onActivated: {
                        var folderType = index === 0 ? "streaming" : "persistent"
                        openAudioFolderRequested(folderType)
                    }

                    background: Rectangle {
                        HoverHandler { id: openFolderBackgroundHover }
                        color: openFolderCombo.pressed ? Theme.accentDark
                             : openFolderBackgroundHover.hovered ? Theme.accentLight
                             : Theme.accent
                        radius: Theme.radiusMedium
                        Behavior on color { ColorAnimation { duration: Theme.animationDuration } }
                        scale: openFolderCombo.pressed ? 0.97 : 1.0
                        Behavior on scale {
                            NumberAnimation { duration: Theme.animationDuration; easing.type: Theme.easingStandard }
                        }
                    }

                    contentItem: Text {
                        text: openFolderCombo.displayText
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeMedium
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: 24
                        rightPadding: 20
                    }

                    indicator: Rectangle {
                        x: openFolderCombo.width - width - 10
                        y: (openFolderCombo.height - height) / 2
                        width: 20
                        height: 20
                        color: "transparent"

                        Text {
                            anchors.centerIn: parent
                            text: "\u25BC"
                            color: Theme.textOnAccent
                            font.pixelSize: 10
                        }
                    }

                    HoverHandler { cursorShape: Qt.PointingHandCursor }

                    delegate: ItemDelegate {
                        id: abFolderDelegate
                        width: openFolderCombo.width - 8
                        height: Theme.buttonHeight
                        highlighted: openFolderCombo.highlightedIndex === index

                        HoverHandler { id: abFolderDelegateHover }

                        background: Rectangle {
                            color: {
                                if (abFolderDelegate.highlighted) return Theme.accent
                                if (abFolderDelegateHover.hovered) return Theme.windowHover
                                return Theme.window
                            }
                            radius: Theme.radiusSmall
                            Behavior on color { ColorAnimation { duration: 100 } }
                        }

                        contentItem: Text {
                            text: modelData
                            color: abFolderDelegate.highlighted ? Theme.textOnAccent : Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 14
                        }
                    }

                    popup: Popup {
                        y: openFolderCombo.height + 4
                        width: openFolderCombo.width
                        padding: 4
                        z: 200

                        background: Rectangle {
                            color: Theme.window
                            radius: Theme.radiusMedium
                            border.color: Theme.withAlpha(Theme.text, 0.1)
                            border.width: 1

                            layer.enabled: true
                            layer.effect: MultiEffect {
                                shadowEnabled: true
                                shadowHorizontalOffset: 0
                                shadowVerticalOffset: 4
                                shadowBlur: 0.50
                                shadowColor: Theme.withAlpha(Theme.shadow, 0.5)
                            }
                        }

                        contentItem: ListView {
                            clip: true
                            implicitHeight: contentHeight
                            model: openFolderCombo.popup.visible ? openFolderCombo.delegateModel : null
                            currentIndex: openFolderCombo.highlightedIndex
                            spacing: 2

                            ScrollIndicator.vertical: ScrollIndicator {
                                active: true
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spacingSmall

                Rectangle {
                    Layout.fillWidth: true
                    height: Theme.buttonHeight
                    color: Theme.card
                    radius: Theme.radiusMedium

                    TextInput {
                        id: searchInput
                        objectName: "tutorialSearchInput"
                        anchors.fill: parent
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        selectByMouse: true
                        clip: true

                        Keys.onReturnPressed: searchRequested(text)

                        Text {
                            anchors.fill: parent
                            verticalAlignment: Text.AlignVCenter
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            text: qsTranslate("Application", "Search by ID, name, or tag")
                            visible: !searchInput.text && !searchInput.activeFocus
                        }
                    }
                }

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Search")
                    onClicked: searchRequested(searchInput.text)
                }
                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Clear")
                    onClicked: {
                        searchInput.text = ""
                        clearSearchRequested()
                    }
                }
                UiButton {
                    allowDuringWrite: true
                    id: findMatchingSoundButton
                    text: qsTranslate("Application", "Find Matching Sound")
                    buttonColor: Theme.accent
                    onClicked: audioBrowserMatchDialog.show()
                }
            }

            Item {
                width: optionsButton.width
                height: optionsButton.height

                UiButton {
                    id: optionsButton
                    text: qsTranslate("Application", "Options")
                    buttonColor: Theme.card
                    hoverColor: Theme.cardHover
                    pressedColor: Theme.cardPressed
                    textColor: Theme.text
                    allowDuringWrite: true
                    onClicked: optionsPopup.visible ? optionsPopup.close() : optionsPopup.open()
                }

                Popup {
                    id: optionsPopup
                    y: optionsButton.height + 4
                    padding: 0
                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent

                    enter: Transition {
                        ParallelAnimation {
                            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 200 }
                            NumberAnimation { property: "scale"; from: 0.9; to: 1.0; duration: 200; easing.type: Easing.OutBack }
                        }
                    }

                    exit: Transition {
                        ParallelAnimation {
                            NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 200 }
                            NumberAnimation { property: "scale"; from: 1.0; to: 0.9; duration: 200; easing.type: Easing.OutBack }
                        }
                    }

                    background: Item {}

                    contentItem: Rectangle {
                        color: Theme.window
                        radius: Theme.radiusMedium
                        border.color: Theme.withAlpha(Theme.text, 0.1)
                        border.width: 1
                        implicitWidth: optionsColumn.width + 24
                        implicitHeight: optionsColumn.height + 24
                        transformOrigin: Item.TopLeft

                        Column {
                            id: optionsColumn
                            anchors.centerIn: parent
                            spacing: 8

                        OptionCheck {
                            text: qsTranslate("Application", "Merge Streaming PCK")
                            checked: mergeWemChecked
                            onToggledByUser: function(on) {
                                mergeWemChecked = on
                                mergeWemToggled(on)
                            }
                        }

                        OptionCheck {
                            text: qsTranslate("Application", "Hide all non soundbank language PCK's")
                            checked: hideUselessPckChecked
                            onToggledByUser: function(on) {
                                hideUselessPckChecked = on
                                hideUselessPckToggled(on)
                            }
                        }

                        OptionCheck {
                            text: qsTranslate("Application", "Hide BNK files with no audio")
                            checked: hideEmptyBnkChecked
                            onToggledByUser: function(on) {
                                hideEmptyBnkChecked = on
                                hideEmptyBnkToggled(on)
                            }
                        }

                        OptionCheck {
                            text: qsTranslate("Application", "Normalize Audio on Replace")
                            checked: normalizeAudioChecked
                            allowDuringWrite: true
                            onToggledByUser: function(on) {
                                normalizeAudioChecked = on
                                normalizeAudioToggled(on)
                            }
                        }

                        Row {
                            spacing: Theme.spacingSmall
                            visible: normalizeAudioChecked
                            leftPadding: 28

                            Text {
                                text: qsTranslate("Application", "Target:")
                                color: Theme.textSecondary
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            UiSlider {
                                id: lufsSlider
                                fillOpacity: 0.7
                                handlePressedColor: Theme.accent
                                allowDuringWrite: true
                                from: -24
                                to: -5
                                stepSize: 1
                                value: normalizeTargetLufs
                                implicitWidth: 120
                                anchors.verticalCenter: parent.verticalCenter

                                onMoved: {
                                    normalizeTargetLufs = Math.round(value)
                                    normalizeTargetLufsSet(normalizeTargetLufs)
                                }
                            }

                            Text {
                                text: normalizeTargetLufs === -9 ? qsTranslate("Application", "Default") : (normalizeTargetLufs + " LUFS")
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        Rectangle {
                            width: parent.width
                            height: 1
                            color: Theme.card
                        }

                        Row {
                            spacing: 8

                            UiButton {
                                allowDuringWrite: true
                                text: tagDatabaseDownloading
                                    ? qsTranslate("Application", "Downloading...")
                                    : qsTranslate("Application", "Download Official Tags")
                                buttonColor: tagDatabaseDownloading ? Theme.accentDisabled : Theme.accentDark
                                hoverColor: Theme.accent
                                pressedColor: Theme.accentDark
                                enabled: !tagDatabaseDownloading
                                onClicked: {
                                    optionsPopup.close()
                                    downloadOfficialTagDatabaseRequested()
                                }
                            }

                            Rectangle {
                                id: tagInfoCircle
                                width: 20
                                height: 20
                                radius: 10
                                color: tagInfoMouse.containsMouse ? Theme.accent : Theme.button
                                anchors.verticalCenter: parent.verticalCenter
                                z: 200
                                Behavior on color { ColorAnimation { duration: 150 } }

                                property bool popupHovered: tagInfoMouse.containsMouse || tagInfoPopupMouse.containsMouse

                                Text {
                                    anchors.centerIn: parent
                                    text: "?"
                                    color: tagInfoMouse.containsMouse ? Theme.textOnAccent : Theme.textBody
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                    font.bold: true
                                }

                                MouseArea {
                                    id: tagInfoMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onEntered: {
                                        tagInfoHideTimer.stop()
                                        tagInfoPopup.visible = true
                                    }
                                    onExited: {
                                        tagInfoHideTimer.restart()
                                    }
                                }

                                Timer {
                                    id: tagInfoHideTimer
                                    interval: 100
                                    onTriggered: {
                                        if (!tagInfoCircle.popupHovered) {
                                            tagInfoPopup.visible = false
                                        }
                                    }
                                }

                                Rectangle {
                                    id: tagInfoPopup
                                    visible: false
                                    x: parent.width + 8
                                    y: -height / 2 + parent.height / 2 - 35
                                    width: 280
                                    height: tagInfoColumn.implicitHeight + 24
                                    color: Theme.field
                                    radius: 8
                                    border.color: Theme.borderStrong
                                    border.width: 1
                                    z: 1000

                                    MouseArea {
                                        id: tagInfoPopupMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        onEntered: {
                                            tagInfoHideTimer.stop()
                                            tagInfoPopup.visible = true
                                        }
                                        onExited: {
                                            tagInfoHideTimer.restart()
                                        }
                                    }

                                    Column {
                                        id: tagInfoColumn
                                        anchors.centerIn: parent
                                        width: parent.width - 20
                                        spacing: 12

                                        Text {
                                            id: tagInfoText
                                            width: parent.width
                                            text: qsTranslate("Application", "Tags help you identify and search\nfor audio files. The official tag\ndatabase provides community names\nand labels for game audio.")
                                            color: Theme.textBody
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 15
                                            lineHeight: 1.4
                                            wrapMode: Text.WordWrap
                                        }

                                        Text {
                                            id: contributeLink
                                            width: parent.width
                                            text: qsTranslate("Application", "Want to contribute?")
                                            color: Theme.link
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 15
                                            font.underline: contributeMouse.containsMouse
                                            horizontalAlignment: Text.AlignHCenter

                                            MouseArea {
                                                id: contributeMouse
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                cursorShape: Qt.PointingHandCursor
                                                onEntered: {
                                                    tagInfoHideTimer.stop()
                                                    tagInfoPopup.visible = true
                                                }
                                                onExited: {
                                                    tagInfoHideTimer.restart()
                                                }
                                                onClicked: Qt.openUrlExternally("https://github.com/Entity378/XXAR/blob/main/data/CONTRIBUTING_TAGS.md")
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        UiButton {
                            allowDuringWrite: true
                            text: qsTranslate("Application", "Open Tag Database Folder")
                            buttonColor: Theme.accentDisabled
                            hoverColor: Theme.accentDisabledHover
                            pressedColor: Theme.accentDisabledPressed
                            z: 10
                            onClicked: {
                                optionsPopup.close()
                                openTagDatabaseFolderRequested()
                            }
                        }
                    }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.window
                radius: Theme.radiusMedium

                Row {
                    id: treeHeader
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.spacingSmall
                    height: 28
                    spacing: 0

                    property real availableWidth: parent.width - 40

                    Text {
                        width: 40
                        text: "#"
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.bold: true
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: Text.AlignHCenter
                    }
                    Text {
                        width: treeHeader.availableWidth * 0.42
                        text: qsTranslate("Application", "File")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.bold: true
                        verticalAlignment: Text.AlignVCenter
                    }
                    Text {
                        width: treeHeader.availableWidth * 0.13
                        text: qsTranslate("Application", "ID")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.bold: true
                        verticalAlignment: Text.AlignVCenter
                    }
                    Rectangle {
                        width: treeHeader.availableWidth * 0.15
                        height: parent.height
                        color: sizeHeaderMouse.containsMouse ? Theme.withAlpha(Theme.text, 0.05) : "transparent"

                        Text {
                            anchors.fill: parent
                            text: qsTranslate("Application", "Size ") + (sortBySizeAsc ? "\u25B2" : "\u25BC")
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.bold: true
                            verticalAlignment: Text.AlignVCenter
                        }

                        MouseArea {
                            id: sizeHeaderMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                sortBySizeAsc = !sortBySizeAsc
                                sortTreeBySize()
                            }
                        }
                    }
                    Rectangle {
                        width: treeHeader.availableWidth * 0.13
                        height: parent.height
                        color: durationHeaderMouse.containsMouse ? Theme.withAlpha(Theme.text, 0.05) : "transparent"

                        Text {
                            anchors.fill: parent
                            text: qsTranslate("Application", "Duration ") + (sortByDurationAsc ? "\u25B2" : "\u25BC")
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.bold: true
                            verticalAlignment: Text.AlignVCenter
                        }

                        MouseArea {
                            id: durationHeaderMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                sortByDurationAsc = !sortByDurationAsc
                                sortTreeByDuration()
                            }
                        }
                    }
                    Text {
                        width: treeHeader.availableWidth * 0.17
                        text: qsTranslate("Application", "Type")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        font.bold: true
                        verticalAlignment: Text.AlignVCenter
                    }
                }

                Rectangle {
                    id: headerSep
                    anchors.top: treeHeader.bottom
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: Theme.spacingSmall
                    anchors.rightMargin: Theme.spacingSmall
                    height: 1
                    color: Theme.textSecondary
                    opacity: 0.3
                }

                ListView {
                    id: treeList
                    objectName: "tutorialTreeList"
                    anchors.top: headerSep.bottom
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.margins: Theme.spacingSmall
                    anchors.topMargin: 4
                    clip: true
                    model: treeModel
                    boundsBehavior: Flickable.DragOverBounds
                    flickDeceleration: 5000
                    maximumFlickVelocity: 2500

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                    }

                    Text {
                        anchors.centerIn: parent
                        text: qsTranslate("Application", "No audio files loaded.\nSelect a game directory to browse.")
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeNormal
                        horizontalAlignment: Text.AlignHCenter
                        visible: treeModel.count === 0
                    }

                    delegate: Rectangle {
                        id: treeItem
                        width: treeList.width
                        height: 30
                        property bool isHighlighted: highlightItemId !== "" && model.itemId === highlightItemId && model.pckPath === highlightPckPath
                        color: isHighlighted ? Theme.withAlpha(Theme.accent, 0.25)
                             : itemMouse.containsMouse ? Theme.browserRowHover : Theme.withAlpha(Theme.browserRowHover, 0)
                        radius: 4
                        Behavior on color { ColorAnimation { duration: 80 } }

                        Rectangle {
                            anchors.fill: parent
                            radius: parent.radius
                            color: (index % 2 === 1) ? Theme.withAlpha(Theme.text, 0.04) : Theme.withAlpha(Theme.text, 0.015)
                            visible: !isHighlighted && !itemMouse.containsMouse
                        }

                        property bool expanded: model.expanded || false
                        property int depth: model.depth || 0

                        Row {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.spacingSmall
                            spacing: 0

                            Text {
                                width: 40
                                height: parent.height
                                text: (index + 1)
                                color: Theme.textSecondary
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                verticalAlignment: Text.AlignVCenter
                                horizontalAlignment: Text.AlignHCenter
                                opacity: 0.6
                            }

                            Item {
                                width: parent.width - 40
                                height: parent.height

                                Row {
                                    anchors.fill: parent
                                    anchors.leftMargin: depth * 20
                                    spacing: 0

                                    Text {
                                        width: 20
                                        height: parent.height
                                        text: model.hasChildren ? (treeItem.expanded ? "\u25BC" : "\u25B6") : ""
                                        color: Theme.textSecondary
                                        font.pixelSize: 10
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                    }

                                    Text {
                                        width: (treeList.width - 40 - 20 - depth * 20) * 0.42
                                        height: parent.height
                                        text: {
                                            if (model.itemType && model.itemType.indexOf("WEM") !== -1 && model.tags && model.tags !== "") {
                                                return model.tags
                                            }
                                            return model.fileName || ""
                                        }
                                        color: model.isModified ? Theme.accent : Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                    }

                                    Text {
                                        width: (treeList.width - 40 - 20 - depth * 20) * 0.13
                                        height: parent.height
                                        text: model.itemId || ""
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                    }

                                    Text {
                                        width: (treeList.width - 40 - 20 - depth * 20) * 0.15
                                        height: parent.height
                                        text: model.fileSize || ""
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        verticalAlignment: Text.AlignVCenter
                                    }

                                    Text {
                                        width: (treeList.width - 40 - 20 - depth * 20) * 0.13
                                        height: parent.height
                                        text: model.duration || ""
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                        verticalAlignment: Text.AlignVCenter
                                    }

                                    Row {
                                        width: (treeList.width - 40 - 20 - depth * 20) * 0.17
                                        height: parent.height
                                        spacing: 6
                                        Text {
                                            height: parent.height
                                            text: model.itemType || ""
                                            color: Theme.textSecondary
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                        Text {
                                            visible: model.itemType === "WEM" && model.merged === true
                                            height: parent.height
                                            text: "merged"
                                            color: Theme.accent
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            font.bold: true
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                    }
                                }
                            }
                        }

                        UiMouseArea {
                            id: itemMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            cursorShape: Qt.PointingHandCursor

                            onDoubleClicked: {
                                treeItemDoubleClicked(model.itemId, model.itemType, model.pckPath || "")
                            }
                            onClicked: function(mouse) {
                                if (mouse.button === Qt.RightButton) {
                                    var isWem = model.itemType.indexOf("WEM") !== -1
                                    if (isWem) {
                                        contextMenu.contextItemId = model.itemId
                                        contextMenu.contextItemType = model.itemType
                                        contextMenu.contextPckPath = model.pckPath || ""
                                        contextMenu.contextParentBnk = model.parentBnk || ""

                                        var position = itemMouse.mapToItem(audioBrowser, mouse.x, mouse.y)
                                        contextMenuX = position.x
                                        contextMenuY = position.y
                                        contextMenu.visible = true
                                    }
                                } else if (mouse.button === Qt.LeftButton && (model.hasChildren || false)) {
                                    treeItem.expanded = !treeItem.expanded
                                    treeModel.setProperty(index, "expanded", treeItem.expanded)
                                    if (treeItem.expanded) {
                                        if (model.itemType === "PCK") {
                                            audioBrowserBackend.expandPckItem(model.pckPath)
                                        } else {
                                            treeItemExpanded(model.itemId, model.itemType, model.pckPath, model.langId)
                                        }
                                    } else {
                                        var parentDepth = model.depth || 0
                                        var removeStart = index + 1
                                        var removeCount = 0
                                        while (removeStart + removeCount < treeModel.count &&
                                               (treeModel.get(removeStart + removeCount).depth || 0) > parentDepth) {
                                            removeCount++
                                        }
                                        if (removeCount > 0) {
                                            treeModel.remove(removeStart, removeCount)
                                        }

                                        var collapseId = model.itemType === "PCK" ? model.pckPath : model.itemId
                                        audioBrowserBackend.onItemCollapsed(collapseId, model.itemType, model.pckPath, model.langId)
                                    }
                                }
                            }
                        }
                    }
                }

                QtObject {
                    id: contextMenu
                    property string contextItemId: ""
                    property string contextItemType: ""
                    property string contextPckPath: ""
                    property string contextParentBnk: ""
                    property bool visible: false
                    function close() { visible = false }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spacingSmall

                UiButton {
                    objectName: "tutorialImportModButton"
                    text: qsTranslate("Application", "Import %1 for Editing").arg(modFileExt)
                    buttonColor: Theme.accent
                    onClicked: importModForEditingRequested()
                }
                UiButton {
                    allowDuringWrite: true
                    objectName: "tutorialShowChangesButton"
                    text: changesCount > 0 ? qsTranslate("Application", "Show Changes (%1)").arg(changesCount) : qsTranslate("Application", "Show Changes")
                    onClicked: showChangesRequested()
                }
                UiButton {
                    objectName: "tutorialExportButton"
                    text: qsTranslate("Application", "Export as Mod Package")
                    onClicked: exportModRequested()
                }
                UiButton {
                    objectName: "tutorialResetButton"
                    text: qsTranslate("Application", "Reset All Changes")
                    buttonColor: Theme.accentDisabled
                    hoverColor: Theme.accentDisabledHover
                    pressedColor: Theme.accentDisabledPressed
                    textColor: Theme.text
                    onClicked: resetAllRequested()
                }
                Item { Layout.fillWidth: true }
            }

            Rectangle {
                objectName: "tutorialAudioPlayer"
                Layout.fillWidth: true
                height: 100
                color: Theme.window
                radius: Theme.radiusMedium

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme.spacingSmall
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spacingSmall

                        Text {
                            text: nowPlayingText
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.italic: true
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }

                        UiButton {
                            id: playerPlayButton
                            text: qsTranslate("Application", "Play")
                            enabled: playbackEnabled
                            buttonColor: enabled ? Theme.accent : Theme.accentDisabled
                            onClicked: playRequested()
                            contentItem: Item {
                                implicitWidth: playRow.implicitWidth
                                implicitHeight: playRow.implicitHeight
                                RowLayout {
                                    id: playRow
                                    anchors.centerIn: parent
                                    spacing: 6
                                    Canvas {
                                        Layout.alignment: Qt.AlignVCenter
                                        implicitWidth: 11
                                        implicitHeight: 13
                                        onPaint: {
                                            var context = getContext("2d")
                                            context.reset()
                                            context.fillStyle = playerPlayButton.textColor
                                            context.beginPath()
                                            context.moveTo(0, 0)
                                            context.lineTo(width, height / 2)
                                            context.lineTo(0, height)
                                            context.closePath()
                                            context.fill()
                                        }
                                    }
                                    Text {
                                        text: playerPlayButton.text
                                        color: playerPlayButton.textColor
                                        font.family: Theme.fontFamily
                                        font.pixelSize: playerPlayButton.fontSize
                                        Layout.alignment: Qt.AlignVCenter
                                    }
                                }
                            }
                        }
                        UiButton {
                            allowDuringWrite: true
                            id: playerPauseButton
                            text: qsTranslate("Application", "Pause")
                            enabled: isPlaying
                            buttonColor: enabled ? Theme.accent : Theme.accentDisabled
                            onClicked: pauseRequested()
                            contentItem: Item {
                                implicitWidth: pauseRow.implicitWidth
                                implicitHeight: pauseRow.implicitHeight
                                RowLayout {
                                    id: pauseRow
                                    anchors.centerIn: parent
                                    spacing: 6
                                    Row {
                                        Layout.alignment: Qt.AlignVCenter
                                        spacing: 3
                                        Rectangle { width: 4; height: 13; radius: 1; color: playerPauseButton.textColor }
                                        Rectangle { width: 4; height: 13; radius: 1; color: playerPauseButton.textColor }
                                    }
                                    Text {
                                        text: playerPauseButton.text
                                        color: playerPauseButton.textColor
                                        font.family: Theme.fontFamily
                                        font.pixelSize: playerPauseButton.fontSize
                                        Layout.alignment: Qt.AlignVCenter
                                    }
                                }
                            }
                        }
                        UiButton {
                            allowDuringWrite: true
                            id: playerStopButton
                            text: qsTranslate("Application", "Stop")
                            enabled: isPlaying || isPaused
                            buttonColor: enabled ? Theme.accent : Theme.accentDisabled
                            onClicked: stopRequested()
                            contentItem: Item {
                                implicitWidth: stopRow.implicitWidth
                                implicitHeight: stopRow.implicitHeight
                                RowLayout {
                                    id: stopRow
                                    anchors.centerIn: parent
                                    spacing: 6
                                    Rectangle {
                                        Layout.alignment: Qt.AlignVCenter
                                        width: 13
                                        height: 13
                                        radius: 1
                                        color: playerStopButton.textColor
                                    }
                                    Text {
                                        text: playerStopButton.text
                                        color: playerStopButton.textColor
                                        font.family: Theme.fontFamily
                                        font.pixelSize: playerStopButton.fontSize
                                        Layout.alignment: Qt.AlignVCenter
                                    }
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spacingSmall

                        UiSlider {
                            id: progressSlider
                            allowDuringWrite: true
                            Layout.fillWidth: true
                            from: 0
                            to: 1.0
                            value: playbackProgress
                            onMoved: seekRequested(value)
                        }

                        Text {
                            text: timeText
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            Layout.preferredWidth: 100
                            horizontalAlignment: Text.AlignRight
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.spacingSmall

                        Text {
                            text: qsTranslate("Application", "Volume:")
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                        }

                        UiSlider {
                            id: volumeSlider
                            handleSize: 12
                            allowDuringWrite: true
                            Layout.preferredWidth: 150
                            from: 0
                            to: 100
                            value: volume
                            onMoved: {
                                volume = value
                                volumeAdjusted(value)
                            }
                        }

                        Text {
                            text: Math.round(volumeSlider.value) + "%"
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            Layout.preferredWidth: 40
                        }

                        Item { Layout.fillWidth: true }
                    }
                }
            }

            Text {
                text: statusText
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
        }
    }

    function setGameDirectory(path) {
        gameDirectory = path
    }

    function setLanguageTabs(tabs) {
        var previousIndex = langTabs.currentIndex
        var previousLabel = ""
        if (previousIndex >= 0 && previousIndex < languageTabsModel.count) {
            previousLabel = languageTabsModel.get(previousIndex).label
        }

        languageTabsModel.clear()
        for (var i = 0; i < tabs.length; i++) {
            languageTabsModel.append({ "label": tabs[i] })
        }

        var restoredIndex = 0
        if (previousLabel !== "") {
            for (var j = 0; j < tabs.length; j++) {
                if (tabs[j] === previousLabel) {
                    restoredIndex = j
                    break
                }
            }
        }
        langTabs.currentIndex = restoredIndex
    }

    function relabelLanguageTabs(labels) {
        if (labels.length !== languageTabsModel.count) {
            return
        }
        for (var i = 0; i < labels.length; i++) {
            languageTabsModel.setProperty(i, "label", labels[i])
        }
    }

    function clearTree() {
        treeModel.clear()
    }

    function addTreeItems(items) {
        if (items.length === 0) return

        var firstItem = items[0]
        var insertIndex = -1

        if (firstItem.parentBnk) {
            for (var k = 0; k < treeModel.count; k++) {
                if (treeModel.get(k).itemId === firstItem.parentBnk &&
                    treeModel.get(k).pckPath === firstItem.pckPath &&
                    treeModel.get(k).langId === (firstItem.parentLang || "")) {
                    insertIndex = k + 1

                    while (insertIndex < treeModel.count &&
                           treeModel.get(insertIndex).depth > treeModel.get(k).depth) {
                        insertIndex++
                    }
                    break
                }
            }
        } else if (firstItem.parentPck) {
            for (var j = 0; j < treeModel.count; j++) {
                if (treeModel.get(j).pckPath === firstItem.parentPck &&
                    treeModel.get(j).itemType === "PCK") {
                    insertIndex = j + 1

                    while (insertIndex < treeModel.count &&
                           treeModel.get(insertIndex).depth > 0) {
                        insertIndex++
                    }
                    break
                }
            }
        }

        for (var i = 0; i < items.length; i++) {
            var row = {
                "fileName": items[i].fileName || "",
                "itemId": items[i].itemId || "",
                "fileSize": items[i].fileSize || "",
                "duration": items[i].duration || "",
                "itemType": items[i].itemType || "",
                "merged": items[i].merged || false,
                "tags": items[i].tags || "",
                "hasChildren": items[i].hasChildren || false,
                "expanded": false,
                "depth": items[i].depth || 0,
                "pckPath": items[i].pckPath || "",
                "isModified": items[i].isModified || false,
                "parentBnk": items[i].parentBnk || "",
                "parentPck": items[i].parentPck || "",
                "langId": items[i].langId || ""
            }
            if (insertIndex >= 0) {
                treeModel.insert(insertIndex + i, row)
            } else {
                treeModel.append(row)
            }
        }
    }

    function setPlaybackState(playing, paused, enabled) {
        isPlaying = playing
        isPaused = paused
        playbackEnabled = enabled
    }

    function setProgress(position, text) {
        playbackProgress = position
        timeText = text
    }

    function scrollToItem(fileId, pckPath, bnkId) {
        for (var i = 0; i < treeModel.count; i++) {
            var item = treeModel.get(i)
            if (item.itemId === fileId && item.pckPath === pckPath) {
                if (bnkId && item.parentBnk && item.parentBnk !== bnkId)
                    continue
                treeList.positionViewAtIndex(i, ListView.Center)
                highlightItemId = fileId
                highlightPckPath = pckPath
                highlightClearTimer.restart()
                return
            }
        }
    }

    Timer {
        id: highlightClearTimer
        interval: 3000
        onTriggered: {
            highlightItemId = ""
            highlightPckPath = ""
        }
    }

    function showTagDialog(soundInfo) {
        tagNameInput.text = soundInfo.name || ""
        tagTagsInput.text = soundInfo.tags || ""
        tagNotesInput.text = soundInfo.notes || ""
        tagHashLabel.text = qsTranslate("Application", "Hash: %1").arg(soundInfo.hash || qsTranslate("Application", "Unknown"))

        tagOverlay.currentItemId = soundInfo.itemId || ""
        tagOverlay.currentItemType = soundInfo.itemType || ""
        tagOverlay.currentPckPath = soundInfo.pckPath || ""

        tagOverlay.visible = true
        tagOverlay.closing = false
        tagNameInput.forceActiveFocus()
    }

    function showMetadataDialog(metadata) {
        if (metadata && Object.keys(metadata).length > 0) {
            metadataNameInput.text = metadata.name || ""
            metadataAuthorInput.text = metadata.author || ""
            metadataVersionInput.text = metadata.version || "1.0.0"
            metadataDescriptionInput.text = metadata.description || ""
            metadataThumbnailPathInput.text = metadata.thumbnail || ""
        } else {
            metadataNameInput.text = ""
            metadataAuthorInput.text = ""
            metadataVersionInput.text = "1.0.0"
            metadataDescriptionInput.text = ""
            metadataThumbnailPathInput.text = ""
        }

        metadataOverlay.visible = true
        metadataOverlay.closing = false
        metadataNameInput.forceActiveFocus()
    }

    function setThumbnailPath(path) {
        metadataThumbnailPathInput.text = path
    }

    function showChanges(changes) {
        var opening = !changesOverlay.visible || changesOverlay.closing
        var infoByRowKey = {}
        for (var j = 0; j < changesModel.count; j++) {
            var shownRow = changesModel.get(j)
            if (shownRow.infoReady)
                infoByRowKey[shownRow.rowKey] = { originalMs: shownRow.originalMs, replacementMs: shownRow.replacementMs, replacementFormat: shownRow.replacementFormat }
        }
        changesModel.clear()
        for (var i = 0; i < changes.length; i++) {
            var info = infoByRowKey[changes[i].rowKey]
            changesModel.append({
                "rowKey": changes[i].rowKey || "",
                "location": changes[i].location || "",
                "inGame": changes[i].inGame === true,
                "originalMs": info ? info.originalMs : -1,
                "replacementMs": info ? info.replacementMs : -1,
                "replacementFormat": info ? info.replacementFormat : "",
                "infoReady": info !== undefined,
                "fileId": changes[i].fileId || "",
                "replacementKey": changes[i].replacementKey || changes[i].fileId || "",
                "pckKey": changes[i].pckKey || "",
                "pckPath": changes[i].pckPath || "",
                "fileType": changes[i].fileType || "",
                "itemType": changes[i].itemType || "",
                "bnkId": changes[i].bnkId || "",
                "langId": changes[i].langId || "0",
                "dateModified": changes[i].dateModified || "",
                "taggedName": changes[i].taggedName || "",
                "sourceFile": changes[i].sourceFile || "",
                "wemPath": changes[i].wemPath || "",
                "loopPointEditable": changes[i].loopPointEditable || false,
                "loopPointMode": changes[i].loopPointMode || "auto",
                "loopPointManualMs": changes[i].loopPointManualMs || 0,
                "loopPointSuggestedMs": changes[i].loopPointSuggestedMs || 0,
                "volumeEditable": changes[i].volumeEditable || false,
                "volumeEnabled": changes[i].volumeEnabled !== false,
                "volumeDb": changes[i].volumeDb || 0.0
            })
        }
        if (opening)
            changesOverlay.searchText = ""
        changesOverlay.countShown()
        changesOverlay.visible = true
        changesOverlay.closing = false
    }

    function setChangeInfo(rowKey, originalMs, replacementMs, replacementFormat) {
        for (var i = 0; i < changesModel.count; i++) {
            if (changesModel.get(i).rowKey !== rowKey)
                continue
            changesModel.setProperty(i, "originalMs", originalMs)
            changesModel.setProperty(i, "replacementMs", replacementMs)
            changesModel.setProperty(i, "replacementFormat", replacementFormat)
            changesModel.setProperty(i, "infoReady", true)
            return
        }
    }

    function lengthText(ms, ready) {
        if (!ready)
            return "…"
        if (ms < 0)
            return "—"
        var seconds = Math.round(ms / 100) / 10
        if (seconds < 60)
            return qsTranslate("Application", "%1 s").arg(seconds.toFixed(1))
        var wholeSeconds = Math.floor(seconds)
        return Math.floor(wholeSeconds / 60) + ":" + String(wholeSeconds % 60).padStart(2, "0")
    }

    function closeChangesDialog() {
        changesOverlay.hide()
    }

    function showSearchResults(query, results) {
        searchResultsModel.clear()
        for (var i = 0; i < results.length; i++) {
            searchResultsModel.append({
                "name": results[i].name || "",
                "fileId": results[i].fileId || "",
                "tags": results[i].tags || "",
                "itemType": results[i].type || "",
                "pckPath": results[i].pckPath || "",
                "bnkId": results[i].bnkId || ""
            })
        }
        searchResultsTitle.text = qsTranslate("Application", "Search Results for '%1' (%2 found)").arg(query).arg(results.length)
        searchResultsOverlay.visible = true
        searchResultsOverlay.closing = false
    }

    function showMatchResults(results) {
        matchResultsModel.clear()
        for (var i = 0; i < results.length; i++) {
            var item = results[i]
            var score = parseFloat(item.score) || 0
            matchResultsModel.append({
                "score": score,
                "name": String(item.name || ""),
                "fileId": String(item.fileId || ""),
                "pckName": String(item.pckName || ""),
                "pckPath": String(item.pckPath || ""),
                "itemType": String(item.itemType || ""),
                "bnkId": String(item.bnkId || ""),
                "langId": String(item.langId || "0")
            })
        }
        matchResultsOverlay.visible = true
        matchResultsOverlay.closing = false
    }

    function updateTreeItemTag(itemId, itemType, pckPath, tagText) {
        for (var i = 0; i < treeModel.count; i++) {
            var item = treeModel.get(i)
            if (item.itemId === itemId && item.itemType === itemType && item.pckPath === pckPath) {
                treeModel.setProperty(i, "tags", tagText)
                break
            }
        }
    }

    function showTagDatabaseDownloading() {
        tagDatabaseDownloading = true
    }

    function showTagDatabaseDownloaded(entryCount) {
        tagDatabaseDownloading = false
        tagDatabaseEntryCount = entryCount
        tagDatabaseOverlay.visible = true
        tagDatabaseOverlay.closing = false
    }

    function showTagDatabaseDownloadFailed(message) {
        tagDatabaseDownloading = false
    }

    function showTagDatabaseImported(count) {
    }

    function showNewTagDatabase(entryCount) {
        tagDatabaseNewCount = entryCount
        tagDatabaseNoticeVisible = true
        tagDatabaseNoticeOverlay.closing = false
        notifyDontShowBox.checked = false
    }

    function sortTreeBySize() {
        function parseSizeToBytes(sizeText) {
            if (!sizeText || sizeText === "") return 0
            var parts = sizeText.trim().split(' ')
            if (parts.length !== 2) return 0
            var amount = parseFloat(parts[0])
            var unit = parts[1].toUpperCase()

            switch(unit) {
                case "B": return amount
                case "KB": return amount * 1024
                case "MB": return amount * 1024 * 1024
                case "GB": return amount * 1024 * 1024 * 1024
                default: return 0
            }
        }

        sortTreeRows(function(row) { return parseSizeToBytes(row.fileSize) }, sortBySizeAsc)
    }

    function sortTreeByDuration() {
        function parseDurationToSeconds(durationText) {
            if (!durationText || durationText === "") return -1
            var clean = durationText.replace("~", "")
            var parts = clean.split(":")
            if (parts.length !== 2) return -1
            var mins = parseInt(parts[0])
            var secs = parseInt(parts[1])
            if (isNaN(mins) || isNaN(secs)) return -1
            return mins * 60 + secs
        }

        sortTreeRows(function(row) { return parseDurationToSeconds(row.duration) }, sortByDurationAsc)
    }

    function sortTreeRows(sortValueOf, ascending) {
        // Each row moves with the rows under it, so a sort orders the rows of each parent and never puts a row under another.
        var rootNodes = []
        var openNodes = []
        for (var i = 0; i < treeModel.count; i++) {
            var row = treeModel.get(i)
            var node = {
                row: {
                    fileName: row.fileName,
                    itemId: row.itemId,
                    fileSize: row.fileSize,
                    duration: row.duration,
                    itemType: row.itemType,
                    merged: row.merged,
                    tags: row.tags,
                    hasChildren: row.hasChildren,
                    expanded: row.expanded,
                    depth: row.depth,
                    pckPath: row.pckPath,
                    isModified: row.isModified,
                    parentPck: row.parentPck || "",
                    parentBnk: row.parentBnk || "",
                    langId: row.langId || ""
                },
                sortValue: sortValueOf(row),
                children: []
            }
            while (openNodes.length > 0 && openNodes[openNodes.length - 1].row.depth >= node.row.depth)
                openNodes.pop()
            if (openNodes.length > 0)
                openNodes[openNodes.length - 1].children.push(node)
            else
                rootNodes.push(node)
            openNodes.push(node)
        }

        var sortedRows = []
        function appendSortedRows(nodes) {
            nodes.sort(function(a, b) { return ascending ? a.sortValue - b.sortValue : b.sortValue - a.sortValue })
            for (var n = 0; n < nodes.length; n++) {
                sortedRows.push(nodes[n].row)
                appendSortedRows(nodes[n].children)
            }
        }
        appendSortedRows(rootNodes)

        treeModel.clear()
        for (var m = 0; m < sortedRows.length; m++)
            treeModel.append(sortedRows[m])
    }

    Item {
        id: contextMenuPopup
        anchors.fill: parent
        visible: contextMenu.visible
        z: 5000

        MouseArea {
            anchors.fill: parent
            onClicked: contextMenu.close()
        }

        Rectangle {
            id: menuPanel
            x: contextMenuX
            y: contextMenuY
            width: 260
            implicitHeight: menuColumn.implicitHeight + 8
            color: Theme.window
            border.color: Theme.withAlpha(Theme.text, 0.1)
            border.width: 1
            radius: Theme.radiusMedium

            layer.enabled: true
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowHorizontalOffset: 0
                shadowVerticalOffset: 4
                shadowBlur: 0.50
                shadowColor: Theme.withAlpha(Theme.shadow, 0.5)
            }

            MouseArea { anchors.fill: parent }

            Column {
                id: menuColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 4
                spacing: 2

                MenuRow {
                    objectName: "tutorialReplaceArea"
                    label: qsTranslate("Application", "Replace with Custom Audio...")
                    onActivated: {
                        contextMenu.close()
                        audioBrowserBackend.replaceAudio(
                            contextMenu.contextItemId, contextMenu.contextItemType, contextMenu.contextPckPath, normalizeAudioChecked, contextMenu.contextParentBnk)
                    }
                }

                MenuRow {
                    label: qsTranslate("Application", "Tag This Sound...")
                    allowDuringWrite: true
                    onActivated: {
                        contextMenu.close()
                        tagSoundRequested(
                            contextMenu.contextItemId, contextMenu.contextItemType, contextMenu.contextPckPath)
                    }
                }

                MenuRow {
                    label: qsTranslate("Application", "Mute Audio")
                    onActivated: {
                        contextMenu.close()
                        audioBrowserBackend.muteAudio(
                            contextMenu.contextItemId, contextMenu.contextItemType, contextMenu.contextPckPath, contextMenu.contextParentBnk)
                    }
                }

                Item {
                    width: parent.width
                    height: 1
                }

                MenuRow {
                    label: qsTranslate("Application", "Play")
                    onActivated: {
                        contextMenu.close()
                        treeItemDoubleClicked(
                            contextMenu.contextItemId, contextMenu.contextItemType, contextMenu.contextPckPath)
                    }
                }

                MenuRow {
                    objectName: "tutorialExportArea"
                    label: qsTranslate("Application", "Export as WAV...")
                    onActivated: {
                        contextMenu.close()
                        audioBrowserBackend.exportAsWav(
                            contextMenu.contextItemId, contextMenu.contextItemType, contextMenu.contextPckPath, contextMenu.contextParentBnk)
                    }
                }

                Item {
                    width: parent.width
                    height: 1
                }

                MenuRow {
                    label: qsTranslate("Application", "Copy ID")
                    allowDuringWrite: true
                    onActivated: {
                        contextMenu.close()
                        clipboardHelper.setText(contextMenu.contextItemId)
                    }
                }
            }
        }
    }

    UiOverlayDialog {
        id: searchResultsOverlay
        cardWidth: Math.min(650, width - 60)
        cardHeight: Math.min(500, height - 80)
        cardRadius: Theme.radiusLarge
        cardBorderColor: Theme.card
        backdropGradient: false
        onDismissed: hide()

        ListModel { id: searchResultsModel }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12

            Text {
                id: searchResultsTitle
                text: qsTranslate("Application", "Search Results")
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
                Layout.fillWidth: true
            }

            ListView {
                id: searchResultsList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: searchResultsModel
                spacing: 2
                boundsBehavior: Flickable.DragOverBounds
                flickDeceleration: 5000
                maximumFlickVelocity: 2500

                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                delegate: Rectangle {
                    width: searchResultsList.width
                    height: 36
                    color: resultMouse.containsMouse ? Theme.windowHover : Theme.window
                    radius: 6
                    Behavior on color { ColorAnimation { duration: 80 } }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        spacing: 10

                        Text {
                            text: model.name
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        Text {
                            text: model.fileId
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            Layout.preferredWidth: 100
                        }
                        Text {
                            visible: model.bnkId !== ""
                            text: model.bnkId !== "" ? qsTranslate("Application", "BNK: %1").arg(model.bnkId) : ""
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall - 1
                            elide: Text.ElideRight
                            Layout.preferredWidth: model.bnkId !== "" ? 130 : 0
                        }
                        Text {
                            text: model.tags
                            color: Theme.accentDark
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            elide: Text.ElideRight
                            Layout.preferredWidth: 140
                        }
                    }

                    UiMouseArea {
                        id: resultMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            audioBrowserBackend.navigateToSearchResult(
                                model.fileId, model.itemType, model.pckPath, model.bnkId)
                            searchResultsOverlay.hide()
                        }
                    }
                }

                Text {
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "No results found.")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeNormal
                    visible: searchResultsModel.count === 0
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Close")
                    onClicked: {
                        searchResultsOverlay.hide()
                    }
                }
            }
        }
    }

    UiOverlayDialog {
        id: matchResultsOverlay
        cardWidth: Math.min(750, width - 60)
        cardHeight: Math.min(550, height - 80)
        cardRadius: Theme.radiusLarge
        cardBorderColor: Theme.card
        backdropGradient: false
        onDismissed: hide()

        ListModel { id: matchResultsModel }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12

            Text {
                id: matchResultsTitle
                text: qsTranslate("Application", "Match Results (%1 found)").arg(matchResultsModel.count)
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
                Layout.fillWidth: true
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                visible: matchResultsModel.count > 0

                Text {
                    text: qsTranslate("Application", "Score")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.bold: true
                    Layout.preferredWidth: 60
                }
                Text {
                    text: qsTranslate("Application", "Sound")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.bold: true
                    Layout.fillWidth: true
                }
                Text {
                    text: qsTranslate("Application", "File ID")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.bold: true
                    Layout.preferredWidth: 100
                }
                Text {
                    text: qsTranslate("Application", "PCK")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.bold: true
                    Layout.preferredWidth: 160
                }
            }

            ListView {
                id: matchResultsList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: matchResultsModel
                spacing: 2
                boundsBehavior: Flickable.DragOverBounds
                flickDeceleration: 5000
                maximumFlickVelocity: 2500

                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                delegate: Rectangle {
                    width: matchResultsList.width
                    height: 40
                    color: matchResultMouse.containsMouse ? Theme.windowHover : Theme.window
                    radius: 6
                    Behavior on color { ColorAnimation { duration: 80 } }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        spacing: 10

                        UiButton {
                            text: "▶"
                            Layout.preferredWidth: 45
                            Layout.preferredHeight: 28
                            buttonColor: Theme.accent
                            fontSize: 12
                            onClicked: {
                                treeItemDoubleClicked(model.fileId, model.itemType, model.pckPath)
                            }
                        }

                        Rectangle {
                            width: 50
                            height: 22
                            radius: 11
                            color: {
                                var s = model.score
                                if (s >= 70) return Theme.scoreHigh
                                if (s >= 50) return Theme.scoreMedium
                                if (s >= 30) return Theme.scoreLow
                                return Theme.scorePoor
                            }
                            Layout.preferredWidth: 60
                            Layout.alignment: Qt.AlignVCenter

                            Text {
                                anchors.centerIn: parent
                                text: model.score + "%"
                                color: Theme.textOnColor
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                font.bold: true
                            }
                        }
                        Text {
                            text: model.name
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }
                        Text {
                            text: model.fileId
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            Layout.preferredWidth: 100
                        }
                        Text {
                            text: model.pckName
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            elide: Text.ElideRight
                            Layout.preferredWidth: 160
                        }
                    }

                    UiMouseArea {
                        dimParentWhileLocked: false
                        id: matchResultMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        propagateComposedEvents: true
                        onPressed: function(mouse) {
                            if (mouse.x <= 70) {
                                mouse.accepted = false
                            }
                        }
                        onClicked: function(mouse) {
                            if (mouse.x > 70) {
                                audioBrowserBackend.navigateToSearchResult(
                                    model.fileId, model.itemType, model.pckPath, model.bnkId)
                                matchResultsOverlay.hide()
                            }
                        }
                    }
                }

                Text {
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "No matches found.")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeNormal
                    visible: matchResultsModel.count === 0
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Close")
                    onClicked: {
                        matchResultsOverlay.hide()
                    }
                }
            }
        }
    }

    UiOverlayDialog {
        id: changesOverlay
        readonly property int controlHeight: 28
        readonly property bool compact: cardWidth < 1240
        readonly property int playButtonRoom: compact ? 32 : 36
        readonly property int rowPadding: compact ? 10 : 14
        readonly property int columnGap: compact ? 6 : 10
        readonly property int lengthColumnWidth: compact ? 118 : 150
        readonly property int lengthPartWidth: compact ? 48 : 64
        readonly property var loopModes: [
            { key: "auto", text: qsTranslate("Application", "Automatic") },
            { key: "manual", text: qsTranslate("Application", "Manual") },
            { key: "disabled", text: qsTranslate("Application", "Disabled") }
        ]
        readonly property int loopTabWidth: {
            var widest = 0
            for (var i = 0; i < loopModes.length; i++)
                widest = Math.max(widest, loopTabMetrics.advanceWidth(loopModes[i].text))
            return Math.max(64, Math.ceil(widest) + 8)
        }
        readonly property int loopColumnWidth: loopTabWidth * 3 + 12 + 8 + loopValueWidth
        readonly property int loopValueWidth: compact ? 116 : 124
        readonly property int switchHeight: 22
        readonly property int volumeColumnWidth: compact ? 128 : 136
        readonly property int volumeValueWidth: compact ? 76 : 84
        readonly property int statusColumnWidth: compact ? 24 : 92
        readonly property int actionsColumnWidth: 62
        readonly property int fixedColumnsWidth: lengthColumnWidth + loopColumnWidth + volumeColumnWidth + statusColumnWidth + actionsColumnWidth
        readonly property int textColumnWidth: Math.max(90, Math.floor((cardWidth - 40 - rowPadding * 2 - fixedColumnsWidth - columnGap * 6) / 2))
        property string searchText: ""
        property int shownCount: 0
        property int inGameCount: 0
        cardWidth: Math.min(width - 40, 1340)
        cardHeight: Math.min(height - 60, 170 + Math.max(1, shownCount) * 48)
        cardRadius: Theme.radiusLarge
        cardBorderColor: Theme.card
        onDismissed: hide()
        onSearchTextChanged: countShown()

        ListModel { id: changesModel }

        FontMetrics {
            id: loopTabMetrics
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }

        function matches(row) {
            var query = searchText.trim().toLowerCase()
            if (query === "")
                return true
            var haystack = (row.taggedName + " " + row.fileId + " " + row.sourceFile + " " + row.location).toLowerCase()
            return haystack.indexOf(query) !== -1
        }

        function countShown() {
            var shown = 0
            var inGame = 0
            for (var i = 0; i < changesModel.count; i++) {
                var row = changesModel.get(i)
                if (matches(row))
                    shown++
                if (row.inGame)
                    inGame++
            }
            shownCount = shown
            inGameCount = inGame
        }

        function markStaged(rowIndex) {
            changesModel.setProperty(rowIndex, "inGame", false)
            countShown()
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: 30
                spacing: 8

                Text {
                    text: qsTranslate("Application", "Current Changes")
                    color: Theme.accent
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeNormal
                    font.bold: true
                }
                Text {
                    text: changesModel.count === 1 ? qsTranslate("Application", "1 replacement") : qsTranslate("Application", "%1 replacements").arg(changesModel.count)
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeNormal
                }
                Item { Layout.fillWidth: true }
                UiTextBox {
                    id: changesSearch
                    visible: changesModel.count > 6
                    Layout.preferredWidth: 280
                    boxHeight: 30
                    allowDuringWrite: true
                    placeholder: qsTranslate("Application", "Search by name, ID or file")
                    value: changesOverlay.searchText
                    onCommitted: function(text) { changesOverlay.searchText = text }
                    Connections {
                        target: changesSearch.input
                        function onTextEdited() { changesOverlay.searchText = changesSearch.text }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 32
                color: Theme.window
                radius: 6

                Row {
                    x: changesOverlay.rowPadding
                    height: parent.height
                    spacing: changesOverlay.columnGap

                    Repeater {
                        model: [
                            { label: qsTranslate("Application", "Sound"), columnWidth: changesOverlay.textColumnWidth, afterPlay: true },
                            { label: qsTranslate("Application", "Replaced By"), columnWidth: changesOverlay.textColumnWidth, afterPlay: true },
                            { label: qsTranslate("Application", "Duration"), columnWidth: changesOverlay.lengthColumnWidth },
                            { label: qsTranslate("Application", "Loop"), columnWidth: changesOverlay.loopColumnWidth },
                            { label: qsTranslate("Application", "Vol (dB)"), columnWidth: changesOverlay.volumeColumnWidth },
                            { label: changesOverlay.compact ? "" : qsTranslate("Application", "Status"), columnWidth: changesOverlay.statusColumnWidth },
                            { label: qsTranslate("Application", "Actions"), columnWidth: changesOverlay.actionsColumnWidth }
                        ]
                        Text {
                            width: modelData.columnWidth
                            height: parent.height
                            leftPadding: modelData.afterPlay ? changesOverlay.playButtonRoom : 0
                            text: modelData.label
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            font.bold: true
                            verticalAlignment: Text.AlignVCenter
                            horizontalAlignment: modelData.afterPlay ? Text.AlignLeft : Text.AlignHCenter
                            elide: Text.ElideRight
                        }
                    }
                }
            }

            ListView {
                id: changesList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: changesModel
                spacing: 0
                boundsBehavior: Flickable.DragOverBounds
                flickDeceleration: 5000
                maximumFlickVelocity: 2500

                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                // The 2 px between rows belong to each row, since the list's spacing would also stand around the rows the search hides.
                delegate: Item {
                    id: changeRow
                    property int rowIndex: index
                    readonly property bool shown: changesOverlay.matches(model)
                    width: changesList.width
                    height: shown ? 48 : 0
                    visible: shown

                    Rectangle {
                        width: parent.width
                        height: 46
                        color: rowHover.hovered ? Theme.windowHover : Theme.window
                        radius: 6
                        HoverHandler { id: rowHover }
                        Behavior on color { ColorAnimation { duration: 80 } }

                        Row {
                            x: changesOverlay.rowPadding
                            height: parent.height
                            spacing: changesOverlay.columnGap

                            Item {
                                width: changesOverlay.textColumnWidth
                                height: parent.height
                                Row {
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: changesOverlay.playButtonRoom - 28
                                    UiIconButton {
                                        compact: true
                                        allowDuringWrite: true
                                        icon: "play"
                                        tip: qsTranslate("Application", "Play the original")
                                        enabled: model.pckPath !== ""
                                        anchors.verticalCenter: parent.verticalCenter
                                        onClicked: playOriginalRequested(model.fileId, model.itemType, model.pckPath, model.bnkId, model.langId)
                                    }
                                    Column {
                                        width: changesOverlay.textColumnWidth - changesOverlay.playButtonRoom
                                        anchors.verticalCenter: parent.verticalCenter
                                        Text {
                                            width: parent.width
                                            text: model.taggedName || qsTranslate("Application", "Untagged")
                                            color: model.taggedName ? Theme.accent : Theme.textMuted
                                            font.italic: !model.taggedName
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            width: parent.width
                                            text: model.location
                                            color: Theme.textMuted
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 12
                                            elide: Text.ElideRight
                                            UiTipArea { text: parent.truncated ? model.location : "" }
                                        }
                                    }
                                }
                            }

                            Item {
                                width: changesOverlay.textColumnWidth
                                height: parent.height
                                Row {
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: changesOverlay.playButtonRoom - 28
                                    UiIconButton {
                                        compact: true
                                        primary: true
                                        allowDuringWrite: true
                                        icon: "play"
                                        tip: qsTranslate("Application", "Play the replacement")
                                        enabled: model.wemPath !== ""
                                        anchors.verticalCenter: parent.verticalCenter
                                        onClicked: playReplacementRequested(model.wemPath)
                                    }
                                    Column {
                                        width: changesOverlay.textColumnWidth - changesOverlay.playButtonRoom
                                        anchors.verticalCenter: parent.verticalCenter
                                        Text {
                                            width: parent.width
                                            text: model.sourceFile || "-"
                                            color: Theme.text
                                            font.family: Theme.fontFamily
                                            font.pixelSize: Theme.fontSizeSmall
                                            elide: Text.ElideMiddle
                                        }
                                        Text {
                                            width: parent.width
                                            visible: text !== ""
                                            text: model.replacementFormat
                                            color: Theme.textMuted
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 12
                                            elide: Text.ElideRight
                                        }
                                    }
                                }
                            }

                            // The arrow is drawn, since Alatsi has none and the font standing in for it puts it a pixel above the digits.
                            Item {
                                width: changesOverlay.lengthColumnWidth
                                height: parent.height
                                Row {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    height: parent.height
                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: changesOverlay.lengthPartWidth
                                        horizontalAlignment: Text.AlignRight
                                        text: lengthText(model.originalMs, model.infoReady)
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                    }
                                    Item {
                                        width: 22
                                        height: parent.height
                                        UiSvgIcon {
                                            anchors.centerIn: parent
                                            width: 14
                                            height: 14
                                            name: "arrow"
                                            color: Theme.textMuted
                                        }
                                    }
                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: changesOverlay.lengthPartWidth
                                        text: lengthText(model.replacementMs, model.infoReady)
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fontSizeSmall
                                    }
                                }
                            }

                            Item {
                                width: changesOverlay.loopColumnWidth
                                height: parent.height

                                Row {
                                    anchors.centerIn: parent
                                    spacing: 8
                                    visible: model.loopPointEditable

                                    UiPillTabs {
                                        anchors.verticalCenter: parent.verticalCenter
                                        tabWidth: changesOverlay.loopTabWidth
                                        tabHeight: changesOverlay.controlHeight - 6
                                        fontSize: 12
                                        current: model.loopPointMode
                                        items: changesOverlay.loopModes
                                        onPicked: function(mode) {
                                            if (mode === model.loopPointMode)
                                                return
                                            changesModel.setProperty(changeRow.rowIndex, "loopPointMode", mode)
                                            changeLoopPointModeSet(model.pckKey, model.replacementKey, mode)
                                            changesOverlay.markStaged(changeRow.rowIndex)
                                            if (mode !== "manual")
                                                return
                                            var suggestedMicros = Math.max(1000, Math.round((model.loopPointSuggestedMs || model.loopPointManualMs || 0) * 1000))
                                            changesModel.setProperty(changeRow.rowIndex, "loopPointManualMs", suggestedMicros / 1000)
                                            rowLoopManualSpin.value = suggestedMicros
                                            changeLoopPointManualMsSet(model.pckKey, model.replacementKey, formatDurationMicros(suggestedMicros))
                                        }
                                    }

                                    Item {
                                        width: changesOverlay.loopValueWidth
                                        height: changesOverlay.controlHeight
                                        anchors.verticalCenter: parent.verticalCenter

                                        Rectangle {
                                            anchors.fill: parent
                                            visible: model.loopPointMode !== "manual"
                                            radius: height / 2
                                            color: Theme.inset
                                            Text {
                                                anchors.centerIn: parent
                                                text: model.loopPointMode === "auto" ? formatDurationMicros(Math.round((model.loopPointSuggestedMs || 0) * 1000)) : qsTranslate("Application", "game timing")
                                                color: Theme.textMuted
                                                font.family: Theme.fontFamily
                                                font.pixelSize: 12
                                            }
                                        }

                                        // It counts in microseconds, so its 32-bit range ends near 35:47, past any loop point, and - and + step by a millisecond.
                                        UiSpinBox {
                                            id: rowLoopManualSpin
                                            anchors.fill: parent
                                            visible: model.loopPointMode === "manual"
                                            fontSize: 12
                                            from: 1000
                                            to: 2147483647
                                            stepSize: 1000
                                            editable: true
                                            locale: Qt.locale("C")
                                            value: Math.max(1000, Math.round((model.loopPointManualMs || 0) * 1000))
                                            textFromValue: function(value, locale) {
                                                return formatDurationMicros(value)
                                            }
                                            valueFromText: function(text, locale) {
                                                var micros = parseDurationMicros(text)
                                                return micros === null ? rowLoopManualSpin.value : micros
                                            }
                                            validator: RegularExpressionValidator { regularExpression: /^(\d{0,7}(\.\d{0,3})?|\d{0,2}:\d{0,2}(\.\d{0,6})?)$/ }
                                            // Each key saves what the text reads so far but leaves the shown value, which would rewrite the text under the cursor, to Enter or leaving the field.
                                            onTextEdited: function(text) {
                                                var micros = parseDurationMicros(text)
                                                if (micros !== null && micros >= rowLoopManualSpin.from) {
                                                    changeLoopPointManualMsSet(model.pckKey, model.replacementKey, formatDurationMicros(micros))
                                                    changesOverlay.markStaged(changeRow.rowIndex)
                                                }
                                            }
                                            onValueChanged: {
                                                var storedMicros = Math.round((model.loopPointManualMs || 0) * 1000)
                                                if (model.loopPointMode === "manual" && value !== storedMicros) {
                                                    changesModel.setProperty(changeRow.rowIndex, "loopPointManualMs", value / 1000)
                                                    changeLoopPointManualMsSet(model.pckKey, model.replacementKey, formatDurationMicros(value))
                                                    changesOverlay.markStaged(changeRow.rowIndex)
                                                }
                                            }
                                        }
                                    }
                                }

                                Text {
                                    anchors.centerIn: parent
                                    visible: !model.loopPointEditable
                                    text: "—"
                                    color: Theme.textFaint
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    UiTipArea { text: qsTranslate("Application", "Only for sounds a music track plays") }
                                }
                            }

                            Item {
                                width: changesOverlay.volumeColumnWidth
                                height: parent.height

                                Row {
                                    anchors.centerIn: parent
                                    spacing: 8
                                    visible: model.volumeEditable

                                    UiSwitch {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: changesOverlay.switchHeight * 2
                                        height: changesOverlay.switchHeight
                                        checked: model.volumeEnabled !== false
                                        onClicked: {
                                            var newState = !model.volumeEnabled
                                            changesModel.setProperty(changeRow.rowIndex, "volumeEnabled", newState)
                                            changeVolumeEnabledSet(model.pckKey, model.replacementKey, newState)
                                            changesOverlay.markStaged(changeRow.rowIndex)
                                        }
                                    }

                                    Item {
                                        width: changesOverlay.volumeValueWidth
                                        height: changesOverlay.controlHeight
                                        anchors.verticalCenter: parent.verticalCenter
                                        opacity: model.volumeEnabled !== false ? 1 : 0.35

                                        UiSpinBox {
                                            anchors.fill: parent
                                            enabled: model.volumeEnabled !== false
                                            fontSize: 12
                                            from: -960
                                            to: 240
                                            stepSize: 5
                                            value: Math.round((model.volumeDb || 0.0) * 10)
                                            editable: true
                                            locale: Qt.locale("C")
                                            textFromValue: function(value, locale) {
                                                return (value / 10.0).toFixed(1)
                                            }
                                            valueFromText: function(text, locale) {
                                                var decibels = parseFloat(text.replace("−", "-").replace(",", "."))
                                                if (isNaN(decibels))
                                                    return value
                                                return Math.round(decibels * 10)
                                            }
                                            validator: RegularExpressionValidator { regularExpression: /^[-−]?\d{0,2}([.,]\d?)?$/ }
                                            onValueModified: {
                                                var dbValue = value / 10.0
                                                changesModel.setProperty(changeRow.rowIndex, "volumeDb", dbValue)
                                                changeVolumeDbSet(model.pckKey, model.replacementKey, dbValue.toFixed(1))
                                                changesOverlay.markStaged(changeRow.rowIndex)
                                            }
                                        }
                                    }
                                }

                                Text {
                                    anchors.centerIn: parent
                                    visible: !model.volumeEditable
                                    text: "—"
                                    color: Theme.textFaint
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    UiTipArea { text: qsTranslate("Application", "Only for sounds a music track plays") }
                                }
                            }

                            Item {
                                width: changesOverlay.statusColumnWidth
                                height: parent.height
                                Rectangle {
                                    readonly property string stateText: model.inGame ? qsTranslate("Application", "In game") : qsTranslate("Application", "Staged")
                                    readonly property string modifiedWhen: {
                                        var date = new Date(model.dateModified)
                                        if (isNaN(date.getTime()))
                                            return qsTranslate("Application", "Unknown")
                                        var diffMins = Math.floor((new Date() - date) / 60000)
                                        var diffHours = Math.floor(diffMins / 60)
                                        var diffDays = Math.floor(diffHours / 24)
                                        if (diffMins < 1)
                                            return qsTranslate("Application", "Just now")
                                        if (diffMins < 60)
                                            return qsTranslate("Application", "%1m ago").arg(diffMins)
                                        if (diffHours < 24)
                                            return qsTranslate("Application", "%1h ago").arg(diffHours)
                                        if (diffDays < 7)
                                            return qsTranslate("Application", "%1d ago").arg(diffDays)
                                        return date.toLocaleDateString(Qt.locale(), Locale.ShortFormat)
                                    }
                                    readonly property string modifiedLine: qsTranslate("Application", "Modified %1").arg(modifiedWhen)
                                    anchors.centerIn: parent
                                    width: changesOverlay.compact ? 10 : 84
                                    height: changesOverlay.compact ? 10 : changesOverlay.controlHeight
                                    radius: height / 2
                                    color: {
                                        if (changesOverlay.compact)
                                            return model.inGame ? Theme.accent : Theme.textFaint
                                        return model.inGame ? Theme.accentWash : Theme.inset
                                    }
                                    Text {
                                        anchors.centerIn: parent
                                        visible: !changesOverlay.compact
                                        text: parent.stateText
                                        color: model.inGame ? Theme.textAccent : Theme.textMuted
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 12
                                    }
                                    UiTipArea { text: changesOverlay.compact ? parent.stateText + "\n" + parent.modifiedLine : parent.modifiedLine }
                                }
                            }

                            Item {
                                width: changesOverlay.actionsColumnWidth
                                height: parent.height
                                Row {
                                    anchors.centerIn: parent
                                    spacing: 6
                                    UiIconButton {
                                        compact: true
                                        allowDuringWrite: true
                                        icon: "reveal"
                                        tip: qsTranslate("Application", "Show it in the Browser")
                                        onClicked: {
                                            navigateToChangeRequested(model.pckKey, model.fileId, model.itemType, model.bnkId)
                                            closeChangesDialog()
                                        }
                                    }
                                    UiIconButton {
                                        compact: true
                                        icon: "remove"
                                        tip: qsTranslate("Application", "Remove from the stage")
                                        onClicked: removeChangeRequested(model.pckKey, model.replacementKey)
                                    }
                                }
                            }
                        }
                    }
                }

                Text {
                    anchors.centerIn: parent
                    text: changesModel.count === 0 ? qsTranslate("Application", "No changes yet.\nReplace some audio files to see them here.") : qsTranslate("Application", "No replacement matches.")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeNormal
                    horizontalAlignment: Text.AlignHCenter
                    visible: changesOverlay.shownCount === 0
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spacingSmall

                Text {
                    text: {
                        var inGame = changesOverlay.inGameCount
                        var staged = changesModel.count - inGame
                        var inGameText = inGame === 1 ? qsTranslate("Application", "1 in game") : qsTranslate("Application", "%1 in game").arg(inGame)
                        var stagedText = staged === 1 ? qsTranslate("Application", "1 staged") : qsTranslate("Application", "%1 staged").arg(staged)
                        return inGameText + " · " + stagedText
                    }
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                }

                Item { Layout.fillWidth: true }

                UiButton {
                    text: qsTranslate("Application", "Remove from Game")
                    buttonColor: Theme.accentDisabled
                    hoverColor: Theme.accentDisabledHover
                    pressedColor: Theme.accentDisabledPressed
                    textColor: Theme.text
                    visible: changesInGame
                    onClicked: {
                        removeChangesFromGameRequested()
                        changesOverlay.hide()
                    }
                }

                UiButton {
                    text: qsTranslate("Application", "Apply Changes")
                    buttonColor: Theme.accent
                    visible: changesModel.count > 0
                    onClicked: {
                        applyChangesRequested()
                        changesOverlay.hide()
                    }
                }

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Close")
                    onClicked: {
                        changesOverlay.hide()
                    }
                }
            }
        }
    }

    UiOverlayDialog {
        id: tagOverlay
        cardWidth: Math.min(450, width - 60)
        cardHeight: Math.min(400, height - 80)
        cardRadius: Theme.radiusLarge
        cardBorderColor: Theme.card
        backdropGradient: false
        onDismissed: hide()
        property string currentItemId: ""
        property string currentItemType: ""
        property string currentPckPath: ""
        z: 2001

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 20
            spacing: 12

            Text {
                text: qsTranslate("Application", "Tag Sound")
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
                Layout.fillWidth: true
            }

            Text {
                text: qsTranslate("Application", "Name:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                height: Theme.buttonHeight
                color: Theme.card
                radius: Theme.radiusMedium

                TextInput {
                    id: tagNameInput
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 14
                    verticalAlignment: Text.AlignVCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    clip: true
                    selectByMouse: true

                    Text {
                        anchors.fill: parent
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "e.g., Astra Ultimate Voice")
                        visible: !tagNameInput.text && !tagNameInput.activeFocus
                    }
                }
            }

            Text {
                text: qsTranslate("Application", "Tags (comma-separated):")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                height: Theme.buttonHeight
                color: Theme.card
                radius: Theme.radiusMedium

                TextInput {
                    id: tagTagsInput
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 14
                    verticalAlignment: Text.AlignVCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    clip: true
                    selectByMouse: true

                    Text {
                        anchors.fill: parent
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "e.g., astra, ultimate, voice")
                        visible: !tagTagsInput.text && !tagTagsInput.activeFocus
                    }
                }
            }

            Text {
                text: qsTranslate("Application", "Notes:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 80
                color: Theme.card
                radius: Theme.radiusMedium

                TextEdit {
                    id: tagNotesInput
                    anchors.fill: parent
                    anchors.margins: 14
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    clip: true

                    Text {
                        anchors.fill: parent
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "Additional notes...")
                        visible: !tagNotesInput.text && !tagNotesInput.activeFocus
                    }
                }
            }

            Text {
                id: tagHashLabel
                text: qsTranslate("Application", "Hash: ")
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: 9
                Layout.fillWidth: true
            }

            Item { Layout.fillHeight: true }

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
                    onClicked: {
                        tagOverlay.hide()
                    }
                }

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Save")
                    buttonColor: Theme.accent
                    onClicked: {
                        var name = tagNameInput.text.trim()
                        if (!name) {
                            return
                        }

                        var tagsText = tagTagsInput.text.trim()
                        var tags = []
                        if (tagsText) {
                            var tagParts = tagsText.split(',')
                            for (var i = 0; i < tagParts.length; i++) {
                                var tag = tagParts[i].trim()
                                if (tag) tags.push(tag)
                            }
                        }

                        var notes = tagNotesInput.text.trim()

                        audioBrowserBackend.saveTag(
                            tagOverlay.currentItemId,
                            tagOverlay.currentItemType,
                            tagOverlay.currentPckPath,
                            name,
                            tags.join(', '),
                            notes
                        )

                        tagOverlay.hide()
                    }
                }
            }
        }
    }

    UiOverlayDialog {
        id: metadataOverlay
        cardWidth: Math.min(500, width - 60)
        cardHeight: Math.min(550, height - 80)
        cardRadius: Theme.radiusLarge
        cardBorderColor: Theme.card
        onDismissed: hide()
        z: 2001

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

            Text {
                text: qsTranslate("Application", "Name*:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                height: Theme.buttonHeight
                color: Theme.card
                radius: Theme.radiusMedium

                TextInput {
                    id: metadataNameInput
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 14
                    verticalAlignment: Text.AlignVCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    selectByMouse: true
                    clip: true

                    Text {
                        anchors.fill: parent
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "My Awesome Mod")
                        visible: !metadataNameInput.text && !metadataNameInput.activeFocus
                    }
                }
            }

            Text {
                text: qsTranslate("Application", "Author*:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                height: Theme.buttonHeight
                color: Theme.card
                radius: Theme.radiusMedium

                TextInput {
                    id: metadataAuthorInput
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 14
                    verticalAlignment: Text.AlignVCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    selectByMouse: true
                    clip: true

                    Text {
                        anchors.fill: parent
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "Your Name")
                        visible: !metadataAuthorInput.text && !metadataAuthorInput.activeFocus
                    }
                }
            }

            Text {
                text: qsTranslate("Application", "Version:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                height: Theme.buttonHeight
                color: Theme.card
                radius: Theme.radiusMedium

                TextInput {
                    id: metadataVersionInput
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 14
                    verticalAlignment: Text.AlignVCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    text: "1.0.0"
                    selectByMouse: true
                    clip: true
                }
            }

            Text {
                text: qsTranslate("Application", "Description:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 100
                color: Theme.card
                radius: Theme.radiusMedium

                TextEdit {
                    id: metadataDescriptionInput
                    anchors.fill: parent
                    anchors.margins: 14
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    clip: true

                    Text {
                        anchors.fill: parent
                        color: Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "Describe what your mod does...")
                        visible: !metadataDescriptionInput.text && !metadataDescriptionInput.activeFocus
                    }
                }
            }

            Text {
                text: qsTranslate("Application", "Thumbnail:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Rectangle {
                    Layout.fillWidth: true
                    height: Theme.buttonHeight
                    color: Theme.card
                    radius: Theme.radiusMedium

                    TextInput {
                        id: metadataThumbnailPathInput
                        anchors.fill: parent
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        readOnly: true
                        selectByMouse: true
                        clip: true

                        Text {
                            anchors.fill: parent
                            verticalAlignment: Text.AlignVCenter
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            text: qsTranslate("Application", "Optional: Select thumbnail image")
                            visible: !metadataThumbnailPathInput.text
                        }
                    }
                }

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Browse")
                    onClicked: audioBrowserBackend.browseThumbnail()
                }
            }

            Item { Layout.fillHeight: true }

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
                    onClicked: {
                        metadataOverlay.hide()
                    }
                }

                UiButton {
                    text: qsTranslate("Application", "Create Package")
                    buttonColor: Theme.accent
                    onClicked: {
                        var name = metadataNameInput.text.trim()
                        var author = metadataAuthorInput.text.trim()

                        if (!name || !author) {
                            return
                        }

                        var version = metadataVersionInput.text.trim() || "1.0.0"
                        var description = metadataDescriptionInput.text.trim()
                        var thumbnailPath = metadataThumbnailPathInput.text.trim()

                        createModPackageRequested(name, author, version, description, thumbnailPath)

                        metadataOverlay.hide()
                    }
                }
            }
        }
    }

    UiOverlayDialog {
        id: tagDatabaseOverlay
        cardWidth: Math.min(500, width - 40)
        cardHeight: tagDatabaseColumn.height + 60
        onDismissed: hide()
        z: 2003

        Column {
            id: tagDatabaseColumn
            width: parent.width - 60
            anchors.centerIn: parent
            spacing: 25

            Item { height: 10; width: 1 }

            Image {
                source: Theme.asset("ZhuYuanWrite.png")
                width: 160
                height: 160
                fillMode: Image.PreserveAspectFit
                mipmap: true
                anchors.horizontalCenter: parent.horizontalCenter
            }

            Text {
                text: qsTranslate("Application", "Official Tag Database")
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: 24
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }

            Text {
                text: (tagDatabaseEntryCount !== 1 ? qsTranslate("Application", "Downloaded %1 tag entries.\n\nHow would you like to apply them?") : qsTranslate("Application", "Downloaded %1 tag entry.\n\nHow would you like to apply it?")).arg(tagDatabaseEntryCount)
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 16
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.4
            }

            Text {
                text: qsTranslate("Application", "Merge adds new entries and updates existing ones.\nReplace completely replaces your local database.")
                color: Theme.textNote
                font.family: Theme.fontFamily
                font.pixelSize: 13
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.3
            }

            RowLayout {
                spacing: 20
                width: parent.width

                Item { Layout.fillWidth: true }

                UiButton {
                    implicitWidth: 120
                    implicitHeight: 45
                    text: qsTranslate("Application", "Cancel")
                    buttonColor: Theme.accentDisabled
                    hoverColor: Theme.accentDisabled
                    pressedColor: Theme.accentDisabled
                    textColor: Theme.text
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: {
                        tagDatabaseOverlay.hide()
                    }
                }

                UiButton {
                    implicitWidth: 120
                    implicitHeight: 45
                    text: qsTranslate("Application", "Replace")
                    buttonColor: Theme.danger
                    hoverColor: Theme.danger
                    pressedColor: Theme.danger
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: {
                        tagDatabaseOverlay.hide()
                        applyOfficialTagDatabaseRequested(false)
                    }
                }

                UiButton {
                    implicitWidth: 120
                    implicitHeight: 45
                    text: qsTranslate("Application", "Merge")
                    hoverColor: Theme.accent
                    pressedColor: Theme.accent
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: {
                        tagDatabaseOverlay.hide()
                        applyOfficialTagDatabaseRequested(true)
                    }
                }

                Item { Layout.fillWidth: true }
            }

            Item { height: 5; width: 1 }
        }
    }

    UiOverlayDialog {
        id: tagDatabaseNoticeOverlay
        cardWidth: Math.min(500, width - 40)
        cardHeight: notifyColumn.height + 60
        // Esc answers as a click outside always did: the notice goes, to show again next time.
        onDismissed: {
            tagDatabaseNoticeOverlay.closing = true
            tagDatabaseNoticeHideTimer.start()
            dismissTagDatabaseNoticeRequested(false)
        }
        visible: tagDatabaseNoticeVisible
        z: 2004

        Timer {
            id: tagDatabaseNoticeHideTimer
            interval: 200
            onTriggered: {
                tagDatabaseNoticeVisible = false
                tagDatabaseNoticeOverlay.closing = false
            }
        }

        Column {
            id: notifyColumn
            width: parent.width - 60
            anchors.centerIn: parent
            spacing: 25

            Item { height: 10; width: 1 }

            Image {
                source: Theme.asset("EvelynCall.png")
                width: 160
                height: 160
                fillMode: Image.PreserveAspectFit
                mipmap: true
                anchors.horizontalCenter: parent.horizontalCenter
            }

            Text {
                text: qsTranslate("Application", "New Official Tags Available!")
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: 22
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }

            Text {
                text: (tagDatabaseNewCount !== 1 ? qsTranslate("Application", "%1 tag entries are available for download.") : qsTranslate("Application", "%1 tag entry is available for download.")).arg(tagDatabaseNewCount)
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 15
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.4
            }

            Text {
                text: qsTranslate("Application", "You can always download them later from the Options menu on this page.")
                color: Theme.textNote
                font.family: Theme.fontFamily
                font.pixelSize: 12
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.3
            }

            UiCheckLabel {
                id: notifyDontShowBox
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTranslate("Application", "Don't show this again")
                fontSize: 14
                boxHeight: 20
                spacing: 8
                allowDuringWrite: true
                indicator: UiCheckMark {
                    y: (notifyDontShowBox.height - height) / 2
                    checked: notifyDontShowBox.checked
                }
            }

            RowLayout {
                spacing: 20
                width: parent.width

                Item { Layout.fillWidth: true }

                UiButton {
                    implicitWidth: 120
                    implicitHeight: 45
                    text: qsTranslate("Application", "Dismiss")
                    buttonColor: Theme.accentDisabled
                    hoverColor: Theme.accentDisabled
                    pressedColor: Theme.accentDisabled
                    textColor: Theme.text
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: {
                        var dontShow = notifyDontShowBox.checked
                        tagDatabaseNoticeOverlay.closing = true
                        tagDatabaseNoticeHideTimer.start()
                        dismissTagDatabaseNoticeRequested(dontShow)
                    }
                }

                UiButton {
                    implicitWidth: 150
                    implicitHeight: 45
                    text: qsTranslate("Application", "Download Now")
                    hoverColor: Theme.accent
                    pressedColor: Theme.accent
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: {
                        var dontShow = notifyDontShowBox.checked
                        tagDatabaseNoticeOverlay.closing = true
                        tagDatabaseNoticeHideTimer.start()
                        dismissTagDatabaseNoticeRequested(dontShow)
                        downloadOfficialTagDatabaseRequested()
                    }
                }

                Item { Layout.fillWidth: true }
            }

            Item { height: 5; width: 1 }
        }
    }

    AudioBrowserMatchDialog {
        id: audioBrowserMatchDialog
        objectName: "audioBrowserMatchDialog"
    }

    // The Options popup's checks keep the large tick they always had: a filled 20 px box, 8 px from the label.
    component OptionCheck: UiCheckLabel {
        fontSize: Theme.fontSizeSmall
        boxHeight: 20
        spacing: 8
        tick.size: 20
        tick.radius: 4
        tick.fill: Theme.card
        tick.borderColor: Theme.textSecondary
        tick.tickSize: 14
        tick.tickFamily: Qt.application.font.family
        tick.fadeDuration: 100
        tick.checkedBorderWidth: 1
    }

    // A row of the sounds' context menu: the window color, lighter under the mouse and the accent while pressed.
    component MenuRow: Rectangle {
        id: menuRow

        property string label: ""
        property bool allowDuringWrite: false
        signal activated()

        width: parent.width
        height: Theme.buttonHeightLarge
        color: rowArea.containsMouse ? (rowArea.pressed ? Theme.accent : Theme.windowHover) : Theme.window
        radius: Theme.radiusSmall
        Behavior on color { ColorAnimation { duration: 100 } }

        Text {
            anchors.fill: parent
            leftPadding: 14
            text: menuRow.label
            color: rowArea.containsMouse && rowArea.pressed ? Theme.textOnAccent : Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
            verticalAlignment: Text.AlignVCenter
        }

        UiMouseArea {
            id: rowArea
            anchors.fill: parent
            hoverEnabled: true
            allowDuringWrite: menuRow.allowDuringWrite
            cursorShape: Qt.PointingHandCursor
            onClicked: menuRow.activated()
        }
    }
}
