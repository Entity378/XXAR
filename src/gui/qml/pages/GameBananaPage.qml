import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Effects
import "../app"
import "../components"
import "../dialogs"

Item {
    id: gameBananaPage
    objectName: "gameBananaPage"

    property bool isLoading: false
    property var modsList: []
    property var installedModIds: []
    property var installedDownloadUrls: []
    property var installedModsByUrl: ({})
    property var modTotalsByUrl: ({})
    property int sortIndex: 0
    property string searchText: ""
    property bool gameBananaThumbnailsEnabled: false
    property int currentPage: 1
    property int totalPages: 1
    property string currentSort: "default"

    onGameBananaThumbnailsEnabledChanged: {
        if (gameBananaThumbnailsEnabled) {
            refreshThumbnails()
        }
    }

    function refreshThumbnails() {
        for (var i = 0; i < gridRepeater.count; i++) {
            var item = gridRepeater.itemAt(i)
            if (item) {
                item._thumbRequested = false
                item.checkVisible()
            }
        }
    }

    property var sortedModsList: {
        var query = searchText.trim().toLowerCase()
        var list = query
            ? modsList.filter(function(m) { return (m.name || "").toLowerCase().indexOf(query) !== -1 })
            : modsList.slice()
        if (sortIndex === 0) list.sort(function(a, b) {
            var modDiff = (b.mod_supported ? 1 : 0) - (a.mod_supported ? 1 : 0)
            if (modDiff !== 0) return modDiff
            return (b.date_added || 0) - (a.date_added || 0)
        })
        else if (sortIndex === 1) list.sort(function(a, b) { return (b.downloads || 0) - (a.downloads || 0) })
        else if (sortIndex === 2) list.sort(function(a, b) { return (b.likes || 0) - (a.likes || 0) })
        else if (sortIndex === 3) list.sort(function(a, b) { return (b.date_added || 0) - (a.date_added || 0) })
        return list
    }

    signal loadModsRequested(int page, string sort)
    signal modDetailsRequested(int modId)
    signal refreshRequested()

    property bool _hasLoaded: false

    onVisibleChanged: {
        if (visible && !_hasLoaded) {
            _hasLoaded = true
            currentPage = 1
            loadModsRequested(1, currentSort)
        }
    }
    signal downloadModRequested(string downloadUrl, string filename, string modName, int modId)
    signal installChosenModRequested(string zipPath, string modName)

    function reloadForActiveGame() {
        currentPage = 1
        totalPages = 1
        modsList = []
        // A hidden page loads the new game's mods when it shows, so a switch made offline reports no error on another page.
        _hasLoaded = visible
        isLoading = visible
        if (visible)
            loadModsRequested(1, currentSort)
    }

    function _refreshInstallState() {
        installedModIds = gameBananaBackend.getInstalledModIds()
        installedDownloadUrls = gameBananaBackend.getInstalledDownloadUrls()
        installedModsByUrl = gameBananaBackend.getInstalledModsByUrl()
        modTotalsByUrl = gameBananaBackend.getModTotalsByUrl()
        modDialog.installedDownloadUrls = installedDownloadUrls
        modDialog.installedModsByUrl = installedModsByUrl
        modDialog.modTotalsByUrl = modTotalsByUrl
        modDialog.installedVersion += 1
    }

    function showMods(mods) {
        modsList = mods
        isLoading = false
        _refreshInstallState()
    }

    function setTotalModsCount(count) {
        totalPages = Math.max(1, Math.ceil(count / 50))
    }

    function showModDetails(details) {
        if (details && details.thumbnail) {
            var newList = modsList.slice()
            for (var i = 0; i < newList.length; i++) {
                if (newList[i].id === details.id && !newList[i].thumbnail) {
                    newList[i] = Object.assign({}, newList[i], { thumbnail: details.thumbnail })
                    modsList = newList
                    break
                }
            }
        }
        _refreshInstallState()
        modDialog.showModDetails(details)
        isLoading = false
    }

    function refreshInstalledMods(names) {
        _refreshInstallState()
    }

    function setLoadingState(loading) {
        isLoading = loading
    }

    function setDownloadProgress(progress) {
        modDialog.setDownloadProgress(progress)
    }

    function setActiveDownload(url, installing) {
        modDialog.setActiveDownload(url, installing)
    }

    function showModChooser(names, zipPath) {
        modDialog.showModChooser(names, zipPath)
    }

    function setThumbnail(modId, thumbnailUrl) {
        var newList = modsList.slice()
        for (var i = 0; i < newList.length; i++) {
            if (newList[i].id === modId) {
                newList[i] = Object.assign({}, newList[i], { thumbnail: thumbnailUrl })
                modsList = newList
                return
            }
        }
    }

    function setModSupport(modId, supported) {
        var newList = modsList.slice()
        for (var i = 0; i < newList.length; i++) {
            if (newList[i].id === modId) {
                newList[i] = Object.assign({}, newList[i], { mod_supported: supported })
                modsList = newList
                return
            }
        }
    }

    UiPageFrame {
        radius: 36.44

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Theme.spacingMedium
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                Flow {
                id: toolbar
                objectName: "tutorialGameBananaToolbar"
                Layout.fillWidth: true
                spacing: 10

                Item {
                    height: Theme.buttonHeight
                    width: 260

                    Rectangle {
                        anchors.fill: parent
                        color: Theme.card
                        radius: Theme.radiusMedium

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 14
                            anchors.rightMargin: 10
                            spacing: Theme.spacingSmall

                            UiSvgIcon {
                                name: "search"
                                color: Theme.textOnCardMuted
                            }

                            TextInput {
                                id: searchInput
                                objectName: "tutorialGameBananaSearch"
                                Layout.fillWidth: true
                                color: Theme.textOnCard
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeNormal
                                verticalAlignment: TextInput.AlignVCenter
                                selectByMouse: true
                                clip: true
                                onTextChanged: gameBananaPage.searchText = text

                                Text {
                                    anchors.fill: parent
                                    text: qsTranslate("Application", "Search mods...")
                                    color: Theme.textOnCardMuted
                                    font: searchInput.font
                                    verticalAlignment: Text.AlignVCenter
                                    visible: !searchInput.text && !searchInput.activeFocus
                                }
                            }
                        }
                    }
                }

                UiComboBox {
                    id: sortComboBox
                    displayText: qsTranslate("Application", "Sort: %1").arg(currentText)
                    allowDuringWrite: true
                    objectName: "tutorialGameBananaSort"
                    height: Theme.buttonHeight
                    model: [qsTranslate("Application", "Default"), qsTranslate("Application", "Most Downloaded"), qsTranslate("Application", "Most Liked"), qsTranslate("Application", "Newest")]

                    onActivated: {
                        sortIndex = index
                        var sortKeys = ["default", "Downloads", "Likes", "DateAdded"]
                        currentSort = sortKeys[index] || "default"
                        currentPage = 1
                        loadModsRequested(1, currentSort)
                    }
                }

                UiButton {
                    implicitHeight: Theme.buttonHeight
                    implicitWidth: contentItem.implicitWidth + 32
                    text: qsTranslate("Application", "Refresh")
                    fontSize: Theme.fontSizeNormal
                    pressedScale: 0.95
                    allowDuringWrite: true
                    onClicked: refreshRequested()
                }
                }

                // Pagination controls
                Row {
                    id: paginationRow
                    spacing: 4
                    visible: true
                    Layout.alignment: Qt.AlignVCenter

                    // Prev button
                    UiGlyphButton {
                        implicitHeight: Theme.buttonHeight
                        visible: currentPage > 1
                        iconName: "previous"
                        allowDuringWrite: true
                        onClicked: {
                            currentPage = currentPage - 1
                            gridFlickable.contentY = 0
                            loadModsRequested(currentPage, gameBananaPage.currentSort)
                        }
                    }

                    // Page number buttons
                    Repeater {
                        model: {
                            var pages = []
                            var start = Math.max(1, currentPage - 2)
                            var end = Math.min(totalPages, start + 4)
                            start = Math.max(1, end - 4)
                            for (var i = start; i <= end; i++) pages.push(i)
                            return pages
                        }

                        UiGlyphButton {
                            implicitHeight: Theme.buttonHeight
                            text: modelData
                            checked: modelData === currentPage
                            fontFamily: Theme.fontFamily
                            fontSize: Theme.fontSizeSmall
                            fontBold: checked
                            // The page on show cannot be clicked but keeps its accent, not the faded look of a disabled button.
                            enabled: !checked
                            opacity: 1.0
                            allowDuringWrite: true
                            onClicked: {
                                currentPage = modelData
                                gridFlickable.contentY = 0
                                loadModsRequested(currentPage, gameBananaPage.currentSort)
                            }
                        }
                    }

                    // Next button
                    UiGlyphButton {
                        implicitHeight: Theme.buttonHeight
                        visible: currentPage < totalPages
                        iconName: "next"
                        allowDuringWrite: true
                        onClicked: {
                            currentPage = currentPage + 1
                            gridFlickable.contentY = 0
                            loadModsRequested(currentPage, gameBananaPage.currentSort)
                        }
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                Column {
                    anchors.centerIn: parent
                    spacing: Theme.spacingMedium
                    visible: isLoading && modsList.length === 0

                    UiSpinner {
                        size: 56
                        anchors.horizontalCenter: parent.horizontalCenter
                        arcRadius: 24
                        lineWidth: 5
                        arcStart: -Math.PI / 2
                        roundCap: true
                        color: Theme.accent
                        trackColor: Theme.track
                        running: isLoading
                    }

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: qsTranslate("Application", "Loading mods...")
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeNormal
                    }
                }

                Column {
                    anchors.centerIn: parent
                    spacing: 12
                    visible: !isLoading && modsList.length === 0

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: qsTranslate("Application", "No mods found")
                        color: Theme.text
                        font.family: Theme.fontFamilyTitle
                        font.pixelSize: Theme.fontSizeMedium
                    }

                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: qsTranslate("Application", "Try refreshing or check your connection")
                        color: Theme.textDescription
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                    }
                }

                Flickable {
                    id: gridFlickable
                    objectName: "tutorialGameBananaGrid"
                    anchors.fill: parent
                    visible: !isLoading || modsList.length > 0
                    clip: true
                    contentHeight: gridFlow.height
                    boundsBehavior: Flickable.DragOverBounds
                    flickDeceleration: 5000
                    maximumFlickVelocity: 2500

                    ScrollBar.vertical: UiScrollBar {}

                    Flow {
                        id: gridFlow
                        width: parent.width - 12
                        spacing: 16

                        property int cols: Math.max(2, Math.floor((width + 16) / (240 + 16)))
                        property int cardWidth: Math.floor((width - (cols - 1) * 16) / cols)

                        Repeater {
                            id: gridRepeater
                            model: sortedModsList

                            Item {
                                width: gridFlow.cardWidth
                                height: 300

                                property bool _thumbRequested: false

                                function checkVisible() {
                                    if (_thumbRequested || modelData.thumbnail) return
                                    if (!gameBananaPage.gameBananaThumbnailsEnabled) return
                                    var cardY = mapToItem(gridFlow, 0, 0).y
                                    var viewTop = gridFlickable.contentY - 320
                                    var viewBottom = gridFlickable.contentY + gridFlickable.height + 320
                                    if (cardY + height > viewTop && cardY < viewBottom) {
                                        _thumbRequested = true
                                        gameBananaBackend.fetchThumbnail(modelData.id)
                                    }
                                }

                                Component.onCompleted: checkVisible()
                                Connections {
                                    target: gridFlickable
                                    function onContentYChanged() { checkVisible() }
                                }

                                Rectangle {
                                    id: cardMaskShape
                                    anchors.fill: parent
                                    radius: Theme.radiusMedium
                                    visible: false
                                    layer.enabled: true
                                }

                                Rectangle {
                                    id: cardBackground
                                    anchors.fill: parent
                                    color: cardMouse.containsMouse ? Theme.cardHover : Theme.card
                                    radius: Theme.radiusMedium
                                    scale: cardMouse.pressed ? 0.97 : 1.0

                                    Behavior on color { ColorAnimation { duration: 120 } }
                                    Behavior on scale { NumberAnimation { duration: 100; easing.type: Easing.OutCubic } }

                                    layer.enabled: true
                                    layer.effect: MultiEffect {
                                        maskEnabled: true
                                        maskSource: cardMaskShape
                                    }

                                    ColumnLayout {
                                        anchors.fill: parent
                                        spacing: 0

                                        Rectangle {
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: 160
                                            color: Theme.thumbnail

                                            Image {
                                                anchors.fill: parent
                                                source: modelData.thumbnail || ""
                                                fillMode: Image.PreserveAspectCrop
                                                asynchronous: true

                                                Text {
                                                    anchors.centerIn: parent
                                                    text: modelData.name ? modelData.name.charAt(0).toUpperCase() : "?"
                                                    color: Theme.textDescription
                                                    font.family: Theme.fontFamily
                                                    font.pixelSize: 48
                                                    visible: parent.status !== Image.Ready
                                                }
                                            }

                                            Rectangle {
                                                anchors.top: parent.top
                                                anchors.left: parent.left
                                                anchors.margins: 8
                                                height: 22
                                                width: modBadgeLabel.implicitWidth + 14
                                                radius: Theme.radiusMedium
                                                color: Theme.accent
                                                visible: modelData.mod_supported === true

                                                Text {
                                                    id: modBadgeLabel
                                                    anchors.centerIn: parent
                                                    text: qsTranslate("Application", "%1 Native").arg(appName)
                                                    color: Theme.textOnAccent
                                                    font.family: Theme.fontFamilyTitle
                                                    font.pixelSize: 10
                                                }
                                            }

                                            Rectangle {
                                                anchors.top: parent.top
                                                anchors.right: parent.right
                                                anchors.margins: 8
                                                height: 22
                                                width: installedCardBadgeLabel.implicitWidth + 14
                                                radius: Theme.radiusMedium
                                                color: Theme.accent
                                                visible: gameBananaPage.installedModIds.indexOf(modelData.id) !== -1

                                                Text {
                                                    id: installedCardBadgeLabel
                                                    anchors.centerIn: parent
                                                    text: qsTranslate("Application", "Installed")
                                                    color: Theme.textOnAccent
                                                    font.family: Theme.fontFamilyTitle
                                                    font.pixelSize: 10
                                                }
                                            }
                                        }

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            Layout.fillHeight: true
                                            Layout.margins: 12
                                            spacing: 4

                                            Text {
                                                Layout.fillWidth: true
                                                text: modelData.name || qsTranslate("Application", "Unknown Mod")
                                                color: Theme.textOnCard
                                                font.family: Theme.fontFamily
                                                font.pixelSize: Theme.fontSizeNormal
                                                elide: Text.ElideRight
                                                maximumLineCount: 2
                                                wrapMode: Text.WordWrap
                                            }

                                            Text {
                                                Layout.fillWidth: true
                                                text: qsTranslate("Application", "by %1").arg(modelData.author || qsTranslate("Application", "Unknown"))
                                                color: Theme.textOnCardMuted
                                                font.family: Theme.fontFamily
                                                font.pixelSize: 13
                                                elide: Text.ElideRight
                                            }

                                            Item { Layout.fillHeight: true }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 10

                                                Row {
                                                    spacing: 4

                                                    UiSvgIcon {
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        width: 14
                                                        height: 14
                                                        name: "heart"
                                                        color: Theme.textOnCardMuted
                                                    }

                                                    Text {
                                                        text: modelData.likes || "0"
                                                        color: Theme.textOnCardMuted
                                                        font.family: Theme.fontFamily
                                                        font.pixelSize: 12
                                                    }
                                                }

                                                Item { Layout.fillWidth: true }

                                                Rectangle {
                                                    height: 20
                                                    width: catLabel.implicitWidth + 14
                                                    color: Theme.accent
                                                    radius: 10

                                                    Text {
                                                        id: catLabel
                                                        anchors.centerIn: parent
                                                        text: modelData.category || qsTranslate("Application", "Mod")
                                                        color: Theme.textOnAccent
                                                        font.family: Theme.fontFamily
                                                        font.pixelSize: 10
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    Rectangle {
                                        anchors.fill: parent
                                        radius: Theme.radiusMedium
                                        color: "transparent"
                                        border.color: Theme.accent
                                        border.width: 2
                                        opacity: cardMouse.containsMouse ? 1 : 0
                                        Behavior on opacity { NumberAnimation { duration: 150 } }
                                    }

                                    MouseArea {
                                        id: cardMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: modDetailsRequested(modelData.id)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    GameBananaModDialog {
        id: modDialog
        objectName: "modDialog"
        onDownloadRequested: {
            downloadModRequested(downloadUrl, filename, modName, modId)
        }
        onInstallChosenMod: {
            installChosenModRequested(zipPath, modName)
        }
    }
}
