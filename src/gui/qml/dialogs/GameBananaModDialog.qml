import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Effects
import "../app"
import "../components"

UiOverlayDialog {
    id: modDialog
    cardWidth: Math.min(width - 80, 860)
    cardHeight: Math.min(height - 80, 720)
    cardShadow: true
    // Esc and a click outside close the chooser of files when it shows, else the dialog, which a click outside always closed.
    onDismissed: {
        if (modChooser.visible) {
            modChooser.closing = true
            chooserHideTimer.start()
        } else {
            hide()
        }
    }
    z: 1000

    property var modData: null
    property int downloadProgress: 0
    property bool isDownloading: false
    property bool isInstalling: false
    property int previewIndex: 0
    property bool audioPreviewPlaying: false
    property bool audioPreviewLoading: false

    property var pendingModNames: []
    property string pendingZipPath: ""
    property string activeDownloadUrl: ""
    property var installedDownloadUrls: []
    property var installedModsByUrl: ({})
    property var modTotalsByUrl: ({})
    property int installedVersion: 0

    signal downloadRequested(string downloadUrl, string filename, string modName, int modId)
    signal downloadToPathRequested(string downloadUrl, string filename)
    signal installChosenMod(string zipPath, string modName)

    function showModDetails(details) {
        modData = details
        previewIndex = 0
        closing = false
        audioPreviewPlaying = false
        audioPreviewLoading = false
        visible = true
        if (details.preview_audio_url)
            gameBananaBackend.fetchPreview(details.preview_audio_url)
    }

    function setDownloadProgress(progress) {
        downloadProgress = progress
    }

    function setActiveDownload(url, installing) {
        activeDownloadUrl = url
        isDownloading = url !== "" && !installing
        isInstalling = installing
        downloadProgress = 0
    }

    function showModChooser(names, zipPath) {
        pendingModNames = names
        pendingZipPath = zipPath
        closing = false
        visible = true
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.spacingMedium
        spacing: 14

            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                Text {
                    Layout.fillWidth: true
                    text: modData ? modData.name : qsTranslate("Application", "Mod Details")
                    color: Theme.text
                    font.family: Theme.fontFamilyTitle
                    font.pixelSize: 22
                    elide: Text.ElideRight
                    verticalAlignment: Text.AlignVCenter
                }

                Rectangle {
                    height: 24
                    width: modDialogBadgeText.implicitWidth + 16
                    radius: Theme.radiusMedium
                    color: Theme.accent
                    visible: modData && modData.mod_supported === true

                    Text {
                        id: modDialogBadgeText
                        anchors.centerIn: parent
                        text: qsTranslate("Application", "%1 Native").arg(appName)
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamilyTitle
                        font.pixelSize: 11
                    }
                }
            }

            Flickable {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentHeight: contentColumn.height
                boundsBehavior: Flickable.DragOverBounds
                flickDeceleration: 5000

                ScrollBar.vertical: UiScrollBar {
                    anchors.right: parent.right
                    anchors.rightMargin: 0
                }

                ColumnLayout {
                    id: contentColumn
                    width: parent.width - 12
                    spacing: Theme.spacingMedium

                    Rectangle {
                        id: previewContainer
                        Layout.fillWidth: true
                        Layout.preferredHeight: 260
                        color: Theme.card
                        radius: Theme.radiusMedium
                        clip: true

                        property var mediaList: {
                            if (!modData) return []
                            var list = []
                            var images = modData.description_images || []
                            var vids = modData.description_videos || []

                            if (modData.thumbnail && (images.length === 0 || images[0] !== modData.thumbnail))
                                list.push({ url: modData.thumbnail, type: "image" })

                            for (var i = 0; i < images.length; i++)
                                list.push({ url: images[i], type: "image" })
                            for (var j = 0; j < vids.length; j++)
                                list.push({ url: vids[j], type: "video" })

                            return list
                        }

                        property var currentMedia: mediaList.length > 0 ? mediaList[modDialog.previewIndex] : null

                        AnimatedImage {
                            anchors.fill: parent
                            source: previewContainer.currentMedia && previewContainer.currentMedia.type === "image" ? previewContainer.currentMedia.url : ""
                            fillMode: Image.PreserveAspectFit
                            asynchronous: true
                            playing: visible
                            visible: !previewContainer.currentMedia || previewContainer.currentMedia.type === "image"

                            Text {
                                anchors.centerIn: parent
                                text: qsTranslate("Application", "No Preview Available")
                                color: Theme.textOnCardMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeNormal
                                visible: parent.status !== Image.Ready && previewContainer.mediaList.length === 0
                            }
                        }

                        Loader {
                            id: videoLoader
                            anchors.fill: parent
                            source: "../components/UiVideoPreview.qml"

                            Binding {
                                target: videoLoader.item
                                property: "videoSource"
                                value: previewContainer.currentMedia && previewContainer.currentMedia.type === "video"
                                       ? previewContainer.currentMedia.url : ""
                                when: videoLoader.status === Loader.Ready
                            }

                            Binding {
                                target: videoLoader.item
                                property: "isVideoMedia"
                                value: !!(previewContainer.currentMedia && previewContainer.currentMedia.type === "video")
                                when: videoLoader.status === Loader.Ready
                            }
                        }

                        UiGlyphButton {
                            anchors.left: parent.left
                            anchors.leftMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            visible: previewContainer.mediaList.length > 1
                            iconName: "previous"
                            buttonRadius: 16
                            buttonColor: Theme.withAlpha(Theme.shadow, 0.6)
                            hoverColor: Theme.withAlpha(Theme.shadow, 0.8)
                            allowDuringWrite: true
                            onClicked: {
                                var mediaCount = previewContainer.mediaList.length
                                modDialog.previewIndex = (modDialog.previewIndex - 1 + mediaCount) % mediaCount
                            }
                        }

                        UiGlyphButton {
                            anchors.right: parent.right
                            anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            visible: previewContainer.mediaList.length > 1
                            iconName: "next"
                            buttonRadius: 16
                            buttonColor: Theme.withAlpha(Theme.shadow, 0.6)
                            hoverColor: Theme.withAlpha(Theme.shadow, 0.8)
                            allowDuringWrite: true
                            onClicked: modDialog.previewIndex = (modDialog.previewIndex + 1) % previewContainer.mediaList.length
                        }

                        Row {
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 8
                            spacing: 6
                            visible: previewContainer.mediaList.length > 1

                            Repeater {
                                model: previewContainer.mediaList.length

                                Rectangle {
                                    width: 8; height: 8; radius: 4
                                    color: index === modDialog.previewIndex ? Theme.accent : Theme.withAlpha(Theme.textOnColor, 0.5)
                                    Behavior on color { ColorAnimation { duration: 150 } }
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 20

                        RowLayout {
                            spacing: 10

                            Rectangle {
                                width: 44
                                height: 44
                                radius: 22
                                color: Theme.frame

                                Rectangle {
                                    id: authorAvatarMask
                                    anchors.fill: parent
                                    radius: 22
                                    visible: false
                                    layer.enabled: true
                                }

                                Image {
                                    anchors.fill: parent
                                    source: modData ? modData.author_avatar : ""
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    layer.enabled: true
                                    layer.effect: MultiEffect {
                                        maskEnabled: true
                                        maskSource: authorAvatarMask
                                    }

                                    Text {
                                        anchors.centerIn: parent
                                        text: modData && modData.author ? modData.author.charAt(0).toUpperCase() : "?"
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 18
                                        visible: parent.status !== Image.Ready
                                    }
                                }
                            }

                            Column {
                                spacing: 2
                                Text {
                                    text: modData ? modData.author : qsTranslate("Application", "Unknown")
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeNormal
                                }
                                Text {
                                    text: qsTranslate("Application", "Mod Author")
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                }
                            }
                        }

                        Connections {
                            target: audioBrowserBackend
                            function onPlaybackStateUpdate(playing, paused, enabled) {
                                if (!playing && !paused)
                                    modDialog.audioPreviewPlaying = false
                            }
                        }

                        Connections {
                            target: gameBananaBackend
                            function onPreviewFetched(url, file, error) {
                                if (!modDialog.audioPreviewLoading || url !== modData.preview_audio_url)
                                    return
                                modDialog.audioPreviewLoading = false
                                if (error) {
                                    gameBananaBackend.errorOccurred(qsTranslate("Application", "Preview Error"), error)
                                } else {
                                    audioBrowserBackend.playFile(file)
                                    modDialog.audioPreviewPlaying = true
                                }
                            }
                        }

                        UiGlyphButton {
                            visible: modData && modData.preview_audio_url && modData.preview_audio_url !== ""
                            iconName: modDialog.audioPreviewLoading ? "" : modDialog.audioPreviewPlaying ? "stop" : "play"
                            buttonRadius: 16
                            buttonColor: Theme.accent
                            hoverColor: Theme.accentLight
                            textColor: Theme.textOnAccent
                            busy: modDialog.audioPreviewLoading
                            spinner.color: Theme.textOnAccent
                            spinnerSpacing: 0
                            allowDuringWrite: true
                            onClicked: {
                                if (modDialog.audioPreviewPlaying) {
                                    audioBrowserBackend.stop()
                                    modDialog.audioPreviewPlaying = false
                                } else {
                                    modDialog.audioPreviewLoading = true
                                    gameBananaBackend.fetchPreview(modData.preview_audio_url)
                                }
                            }
                        }

                        UiSlider {
                            id: previewVolumeSlider
                            handleSize: 12
                            allowDuringWrite: true
                            visible: modData && modData.preview_audio_url && modData.preview_audio_url !== ""
                            Layout.preferredWidth: 100
                            from: 0; to: 100; value: audioBrowserBackend.volume
                            onMoved: audioBrowserBackend.setVolume(Math.round(value))
                        }

                        Text {
                            visible: modData && modData.preview_audio_url && modData.preview_audio_url !== ""
                            text: Math.round(previewVolumeSlider.value) + "%"
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }

                        Item { Layout.fillWidth: true }

                        Text {
                            text: qsTranslate("Application", "View on GameBanana")
                            rightPadding: 18
                            color: gameBananaLinkHover.hovered ? Theme.accent : Theme.textSecondary
                            font.family: Theme.fontFamilyTitle
                            font.pixelSize: 12
                            font.underline: gameBananaLinkHover.hovered
                            verticalAlignment: Text.AlignVCenter
                            visible: modData && modData.id > 0

                            Behavior on color { ColorAnimation { duration: 120 } }

                            UiSvgIcon {
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                width: 14
                                height: 14
                                name: "reveal"
                                color: parent.color
                            }

                            HoverHandler { id: gameBananaLinkHover }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Qt.openUrlExternally(modData.profile_url || ("https://gamebanana.com/sounds/" + modData.id))
                            }
                        }

                        Row {
                            spacing: 10

                            Repeater {
                                model: [
                                    { label: qsTranslate("Application", "Downloads"), value: modData ? modData.downloads.toLocaleString() : "0" },
                                    { label: qsTranslate("Application", "Likes"),     value: modData ? modData.likes.toLocaleString()     : "0" },
                                    { label: qsTranslate("Application", "Views"),     value: modData ? modData.views.toLocaleString()     : "0" }
                                ]

                                Rectangle {
                                    height: 50
                                    width: Math.max(statValueText.implicitWidth + 28, 70)
                                    color: Theme.frame
                                    radius: Theme.radiusMedium

                                    Column {
                                        anchors.centerIn: parent
                                        spacing: 2

                                        Text {
                                            id: statValueText
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            text: modelData.value
                                            color: Theme.accent
                                            font.family: Theme.fontFamilyTitle
                                            font.pixelSize: 16
                                        }

                                        Text {
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            text: modelData.label
                                            color: Theme.textDescription
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 11
                                        }
                                    }
                                }
                            }
                        }
                    }

                    Column {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            text: qsTranslate("Application", "Description")
                            color: Theme.accent
                            font.family: Theme.fontFamilyTitle
                            font.pixelSize: 15
                        }

                        Rectangle {
                            width: parent.width
                            height: descriptionText.height + 24
                            color: Theme.frame
                            radius: Theme.radiusMedium

                            TextEdit {
                                id: descriptionText
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                // The links of a description take the accent, as rich text ignores an item's own link color.
                                text: modData ? modData.description.replace(/<a\s/gi, '<a style="color:' + Theme.accent + ';text-decoration:underline;" ')
                                              : qsTranslate("Application", "No description available")
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                                wrapMode: TextEdit.WordWrap
                                textFormat: TextEdit.RichText
                                readOnly: true
                                selectByMouse: true
                                onLinkActivated: Qt.openUrlExternally(link)
                                MouseArea {
                                    anchors.fill: parent
                                    acceptedButtons: Qt.NoButton
                                    cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor
                                }
                            }
                        }
                    }

                    Column {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            text: qsTranslate("Application", "Available Files")
                            color: Theme.accent
                            font.family: Theme.fontFamilyTitle
                            font.pixelSize: 15
                        }

                        Row {
                            visible: modData && modData.files && modData.files.some(function(f) { return f.has_mod_file })
                            spacing: 8

                            Text {
                                text: qsTranslate("Application", "%1 Files").arg(appName)
                                color: Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                opacity: 0.7
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Text {
                                visible: {
                                    modDialog.installedVersion
                                    if (!modData || !modData.files) return false
                                    var modFiles = modData.files.filter(function(f) { return f.has_mod_file })
                                    var installedCount = modFiles.filter(function(f) {
                                        return modDialog.installedDownloadUrls.indexOf(f.download_url) !== -1
                                    }).length
                                    return installedCount > 0 && modFiles.length > 1
                                }
                                text: {
                                    modDialog.installedVersion
                                    if (!modData || !modData.files) return ""
                                    var modFiles = modData.files.filter(function(f) { return f.has_mod_file })
                                    var installedCount = modFiles.filter(function(f) {
                                        return modDialog.installedDownloadUrls.indexOf(f.download_url) !== -1
                                    }).length
                                    return "(" + qsTranslate("Application", "%1/%2 installed").arg(installedCount).arg(modFiles.length) + ")"
                                }
                                color: Theme.textLabel
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }

                        Repeater {
                            model: modData ? modData.files.filter(function(f) { return f.has_mod_file }) : []

                            Rectangle {
                                width: parent.width
                                height: 72
                                color: fileRowMouse.containsMouse ? Theme.cardHover : Theme.card
                                radius: Theme.radiusMedium
                                Behavior on color { ColorAnimation { duration: 100 } }

                                property bool isActiveRow: modDialog.activeDownloadUrl === modelData.download_url
                                property bool rowDownloading: isActiveRow && modDialog.isDownloading
                                property bool rowInstalling: isActiveRow && modDialog.isInstalling
                                property bool isInstalled: {
                                    modDialog.installedVersion
                                    return modDialog.installedDownloadUrls.indexOf(modelData.download_url) !== -1
                                }
                                property int modTotal: {
                                    modDialog.installedVersion
                                    return modDialog.modTotalsByUrl[modelData.download_url] || 0
                                }
                                property int modInstalledCount: {
                                    modDialog.installedVersion
                                    var installedMods = modDialog.installedModsByUrl[modelData.download_url]
                                    return installedMods ? installedMods.length : 0
                                }
                                property bool partiallyInstalled: modTotal > 1 && modInstalledCount > 0 && !isInstalled

                                MouseArea {
                                    id: fileRowMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                }

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 12
                                    anchors.topMargin: 10
                                    anchors.bottomMargin: 10
                                    spacing: 14

                                    Column {
                                        Layout.fillWidth: true
                                        Layout.alignment: Qt.AlignVCenter
                                        spacing: 3

                                        Text {
                                            width: parent.width
                                            text: modelData.name
                                            color: Theme.textOnAccent
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 15
                                            elide: Text.ElideRight
                                        }

                                        Row {
                                            spacing: 8

                                            Text {
                                                text: (modelData.size / 1024 / 1024).toFixed(2) + " MB"
                                                color: Theme.textOnCardMuted
                                                font.family: Theme.fontFamily
                                                font.pixelSize: 12
                                            }
                                            Text {
                                                text: "\u2022"
                                                color: Theme.textOnCardMuted
                                                font.pixelSize: 12
                                            }
                                            Text {
                                                text: (modelData.downloads !== 1 ? qsTranslate("Application", "%1 downloads") : qsTranslate("Application", "%1 download")).arg(modelData.downloads)
                                                color: Theme.textOnCardMuted
                                                font.family: Theme.fontFamily
                                                font.pixelSize: 12
                                            }
                                        }
                                    }

                                    UiButton {
                                        property bool busy: parent.parent.rowDownloading || parent.parent.rowInstalling
                                        property bool installed: parent.parent.isInstalled
                                        property bool partial: parent.parent.partiallyInstalled

                                        implicitHeight: Theme.buttonHeightLarge
                                        implicitWidth: Math.max(contentItem.implicitWidth, installingLabel.implicitWidth) + 32
                                        text: {
                                            var row = parent.parent
                                            if (row.rowDownloading) return downloadProgress + "%"
                                            if (row.rowInstalling) return qsTranslate("Application", "Installing...")
                                            if (installed) return qsTranslate("Application", "Installed")
                                            if (partial) return qsTranslate("Application", "%1/%2 installed").arg(row.modInstalledCount).arg(row.modTotal)
                                            return qsTranslate("Application", "Install")
                                        }
                                        leadingIcon: busy || installed || partial ? "" : "download"
                                        buttonColor: installed ? Theme.withAlpha(Theme.button, 0.5) : Theme.accent
                                        fontSize: Theme.fontSizeNormal
                                        pressedScale: 0.95
                                        enabled: !busy && !installed
                                        opacity: 1.0
                                        allowDuringWrite: true
                                        onClicked: downloadRequested(
                                            modelData.download_url,
                                            modelData.name,
                                            modData.name,
                                            modData.id
                                        )

                                        Text { id: installingLabel; text: qsTranslate("Application", "Installing..."); font.family: Theme.fontFamily; font.pixelSize: Theme.fontSizeNormal; visible: false }
                                    }
                                }
                            }
                        }

                        Text {
                            visible: modData && modData.files && modData.files.some(function(f) { return f.has_mod_file }) && modData.files.some(function(f) { return !f.has_mod_file })
                            text: qsTranslate("Application", "Other Files")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            opacity: 0.7
                        }

                        Repeater {
                            model: modData ? modData.files.filter(function(f) { return !f.has_mod_file }) : []

                            Rectangle {
                                width: parent.width
                                height: 72
                                color: fileRowMouse2.containsMouse ? Theme.cardHover : Theme.card
                                radius: Theme.radiusMedium
                                Behavior on color { ColorAnimation { duration: 100 } }

                                property bool isActiveRow: modDialog.activeDownloadUrl === modelData.download_url
                                property bool rowDownloading: isActiveRow && modDialog.isDownloading
                                property bool rowInstalling: isActiveRow && modDialog.isInstalling
                                property bool isInstalled: {
                                    modDialog.installedVersion
                                    return modDialog.installedDownloadUrls.indexOf(modelData.download_url) !== -1
                                }

                                MouseArea {
                                    id: fileRowMouse2
                                    anchors.fill: parent
                                    hoverEnabled: true
                                }

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 12
                                    anchors.topMargin: 10
                                    anchors.bottomMargin: 10
                                    spacing: 14

                                    Column {
                                        Layout.fillWidth: true
                                        Layout.alignment: Qt.AlignVCenter
                                        spacing: 3

                                        Text {
                                            width: parent.width
                                            text: modelData.name
                                            color: Theme.textOnAccent
                                            font.family: Theme.fontFamily
                                            font.pixelSize: 15
                                            elide: Text.ElideRight
                                        }

                                        Row {
                                            spacing: 8
                                            Text {
                                                text: (modelData.size / 1024 / 1024).toFixed(2) + " MB"
                                                color: Theme.textOnCardMuted
                                                font.family: Theme.fontFamily
                                                font.pixelSize: 12
                                            }
                                            Text {
                                                text: "\u2022"
                                                color: Theme.textOnCardMuted
                                                font.pixelSize: 12
                                            }
                                            Text {
                                                text: (modelData.downloads !== 1 ? qsTranslate("Application", "%1 downloads") : qsTranslate("Application", "%1 download")).arg(modelData.downloads)
                                                color: Theme.textOnCardMuted
                                                font.family: Theme.fontFamily
                                                font.pixelSize: 12
                                            }
                                        }
                                    }

                                    UiButton {
                                        id: downloadButton
                                        property bool busy: parent.parent.rowDownloading || parent.parent.rowInstalling
                                        property bool installed: parent.parent.isInstalled
                                        // The pill fades to 70% while a download runs and to half once installed, the text never does.
                                        property real fillOpacity: installed ? 0.5 : busy ? 0.7 : 1.0

                                        implicitHeight: Theme.buttonHeightLarge
                                        implicitWidth: contentItem.implicitWidth + 32
                                        text: parent.parent.rowDownloading ? (downloadProgress + "%")
                                            : qsTranslate("Application", "Download")
                                        leadingIcon: parent.parent.rowDownloading ? "" : "download"
                                        buttonColor: Theme.withAlpha(installed ? Theme.button : Theme.accent, fillOpacity)
                                        hoverColor: installed ? buttonColor : Theme.accentLight
                                        pressedColor: installed ? buttonColor : Theme.accentDark
                                        fontSize: Theme.fontSizeNormal
                                        pressedScale: installed ? 1.0 : 0.95
                                        enabled: !busy
                                        opacity: 1.0
                                        allowDuringWrite: true
                                        onClicked: modDialog.downloadToPathRequested(
                                            modelData.download_url,
                                            modelData.name
                                        )

                                        Rectangle {
                                            visible: downloadButton.parent.parent.rowDownloading
                                            z: -0.5
                                            anchors.left: parent.left
                                            anchors.top: parent.top
                                            anchors.bottom: parent.bottom
                                            width: parent.width * (downloadProgress / 100)
                                            radius: Theme.radiusMedium
                                            color: Theme.withAlpha(Theme.accentDark, downloadButton.fillOpacity)
                                            Behavior on width { NumberAnimation { duration: 100 } }
                                        }
                                    }
                                }
                            }
                        }

                        Rectangle {
                            width: parent.width
                            height: 60
                            color: Theme.frame
                            radius: Theme.radiusMedium
                            visible: modData && (!modData.files || modData.files.length === 0)

                            Text {
                                anchors.centerIn: parent
                                text: qsTranslate("Application", "No downloadable files available")
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fontSizeSmall
                            }
                        }
                    }

                    Item { height: 8 }
                }
            }
        }

    Item {
        id: modChooser
        // The frame would put it in the card: it stays over the whole dialog, as its backdrop must cover the window.
        parent: modDialog
        anchors.fill: parent
        visible: modDialog.pendingModNames.length > 0
        z: 2000

        property var checkedNames: []
        property bool closing: false
        onVisibleChanged: if (visible) { checkedNames = []; closing = false }

        Timer {
            id: chooserHideTimer
            interval: 200
            onTriggered: {
                modDialog.pendingModNames = []
                modDialog.pendingZipPath = ""
                modChooser.closing = false
            }
        }

        Rectangle {
            anchors.fill: parent
            color: Theme.withAlpha(Theme.shadow, 0.5)
            opacity: (!modChooser.closing && modChooser.visible) ? 1.0 : 0.0
            Behavior on opacity { NumberAnimation { duration: 200 } }

            UiBackdropGradient {}

            UiOverlayBackdropMouseArea {
                dialog: chooserCard
                onClickedOutside: {
                    modChooser.closing = true
                    chooserHideTimer.start()
                }
            }
        }

        Rectangle {
            id: chooserCard
            width: Math.min(500, parent.width - 40)
            height: chooserColumn.height + 60
            anchors.centerIn: parent
            color: Theme.page
            radius: 20
            border.color: Theme.border
            border.width: 1
            scale: (!modChooser.closing && modChooser.visible) ? 1.0 : 0.9
            opacity: (!modChooser.closing && modChooser.visible) ? 1.0 : 0.0
            Behavior on scale   { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
            Behavior on opacity { NumberAnimation { duration: 200 } }

            Column {
                id: chooserColumn
                width: parent.width - 60
                anchors.centerIn: parent
                spacing: 16

                Item { height: 10; width: 1 }

                Image {
                    id: chooserSticker
                    source: Theme.asset("mod-chooser.png")
                    width: Math.min(160, Math.round(modDialog.height / 5))
                    height: width
                    fillMode: Image.PreserveAspectFit
                    mipmap: true
                    anchors.horizontalCenter: parent.horizontalCenter
                }

                Text {
                    text: qsTranslate("Application", "Multiple %1 files found").arg(modFileExt)
                    color: Theme.accent
                    font.family: Theme.fontFamily
                    font.pixelSize: 24
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }

                Text {
                    text: qsTranslate("Application", "Select the files you want to install, then press Install.")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 16
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    lineHeight: 1.4
                }

                UiScrollColumn {
                    width: parent.width
                    height: Math.min(contentHeight, modDialog.height - chooserSticker.height - 300)
                    spacing: 6

                    Repeater {
                        model: modDialog.pendingModNames

                        Item {
                            Layout.fillWidth: true
                            implicitHeight: 48

                            readonly property bool checked: modChooser.checkedNames.indexOf(modelData) !== -1

                            Rectangle {
                                anchors.fill: parent
                                color: rowHover.containsMouse ? Theme.chooserRowHover : Theme.chooserRow
                                radius: 10
                                border.color: checked ? Theme.accent : Theme.withAlpha(Theme.accent, 0)
                                border.width: 2
                                Behavior on color        { ColorAnimation { duration: 100 } }
                                Behavior on border.color { ColorAnimation { duration: 100 } }
                            }

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 14
                                anchors.rightMargin: 14
                                spacing: 12

                                Rectangle {
                                    width: 20; height: 20; radius: 10
                                    anchors.verticalCenter: parent.verticalCenter
                                    color: checked ? Theme.accent : Theme.withAlpha(Theme.accent, 0)
                                    border.color: checked ? Theme.accent : Theme.checkboxBorder
                                    border.width: 2
                                    Behavior on color        { ColorAnimation { duration: 100 } }
                                    Behavior on border.color { ColorAnimation { duration: 100 } }
                                }

                                Text {
                                    width: parent.width - 46
                                    text: modelData
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 13
                                    elide: Text.ElideMiddle
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }

                            MouseArea {
                                id: rowHover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    var list = modChooser.checkedNames.slice()
                                    var position = list.indexOf(modelData)
                                    if (position === -1) list.push(modelData)
                                    else list.splice(position, 1)
                                    modChooser.checkedNames = list
                                }
                            }
                        }
                    }
                }

                RowLayout {
                    width: parent.width
                    spacing: 20

                    Item { Layout.fillWidth: true }

                    UiButton {
                        implicitWidth: 120
                        implicitHeight: 45
                        text: qsTranslate("Application", "Cancel")
                        buttonColor: Theme.secondaryButton
                        hoverColor: Theme.secondaryButton
                        pressedColor: Theme.secondaryButton
                        textColor: Theme.text
                        fontSize: 16
                        hoverScale: 1.03
                        allowDuringWrite: true
                        onClicked: {
                            modChooser.closing = true
                            chooserHideTimer.start()
                        }
                    }

                    UiButton {
                        implicitWidth: 120
                        implicitHeight: 45
                        text: modChooser.checkedNames.length > 1
                              ? qsTranslate("Application", "Install (%1)").arg(modChooser.checkedNames.length)
                              : qsTranslate("Application", "Install")
                        hoverColor: Theme.accent
                        pressedColor: Theme.accent
                        fontSize: 16
                        hoverScale: 1.03
                        enabled: modChooser.checkedNames.length > 0
                        opacity: modChooser.checkedNames.length === 0 ? 0.4 : 1.0
                        Behavior on opacity { NumberAnimation { duration: 150 } }
                        allowDuringWrite: true
                        onClicked: {
                            var toInstall = modChooser.checkedNames.slice()
                            var zip = modDialog.pendingZipPath
                            modChooser.closing = true
                            chooserHideTimer.start()
                            modChooser.checkedNames = []
                            for (var i = 0; i < toInstall.length; i++)
                                modDialog.installChosenMod(zip, toInstall[i])
                        }
                    }

                    Item { Layout.fillWidth: true }
                }

                Item { height: 5; width: 1 }
            }
        }
    }

    onVisibleChanged: {
        if (!visible) {
            if (videoLoader.item) videoLoader.item.stopVideo()
            if (audioPreviewPlaying) {
                audioBrowserBackend.stop()
                audioPreviewPlaying = false
            }
            audioPreviewLoading = false
        }
    }

    onPreviewIndexChanged: {
        if (videoLoader.item) videoLoader.item.stopVideo()
    }
}
