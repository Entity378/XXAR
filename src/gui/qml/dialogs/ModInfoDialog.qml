import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"
import "../components"

UiOverlayDialog {
    id: modInfoDialog
    cardWidth: 600
    cardHeight: 550
    cardBorderWidth: 0
    onDismissed: hide()
    objectName: "modInfoDialog"

    property string modUuid: ""
    property string modName: ""
    property string modAuthor: ""
    property string modVersion: ""
    property string modDescription: ""
    property string modThumbnailPath: ""
    property string modCreatedDate: ""
    property int modFileCount: 0
    property var modReplacements: ({})
    property string modGameBananaUrl: ""

    signal exportRequested(string uuid)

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
        anchors.bottomMargin: 95
        spacing: 15

        Row {
            width: parent.width
            height: 100
            spacing: 20

            UiRoundedImage {
                id: thumbnailContainer
                width: 100
                height: 100
                radius: 36.44
                source: {
                    if (!modThumbnailPath) return ""
                    if (modThumbnailPath.startsWith("file:///")) return modThumbnailPath
                    return "file:///" + modThumbnailPath.replace(/\\/g, "/")
                }
                name: modName
                initialSize: 42

                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: modThumbnailPath && modThumbnailPath.length > 0
                    cursorShape: (modThumbnailPath && modThumbnailPath.length > 0) ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: {
                        if (modThumbnailPath && modThumbnailPath.length > 0) {
                            fullImagePopup.open()
                        }
                    }

                    Rectangle {
                        anchors.fill: parent
                        radius: 36.44
                        color: Theme.text
                        opacity: parent.containsMouse && modThumbnailPath && modThumbnailPath.length > 0 ? 0.1 : 0.0
                        Behavior on opacity { NumberAnimation { duration: 150 } }
                    }
                }
            }

            Column {
                width: parent.width - 120
                anchors.verticalCenter: parent.verticalCenter
                spacing: 5

                Text {
                    text: modName
                    color: Theme.accent
                    font.family: Theme.fontFamilyTitle
                    font.pixelSize: 24
                    font.letterSpacing: 1
                    elide: Text.ElideRight
                    width: parent.width
                }

                Text {
                    text: qsTranslate("Application", "By %1").arg(modAuthor)
                    color: Theme.textLabel
                    font.family: Theme.fontFamily
                    font.pixelSize: 16
                }

                Text {
                    text: qsTranslate("Application", "Version %1").arg(modVersion)
                    color: Theme.textDescription
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                }
            }
        }

        Rectangle {
            width: parent.width
            height: 1
            color: Theme.border
        }

        Column {
            width: parent.width
            spacing: 8

            Text {
                text: qsTranslate("Application", "Description")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 16
                font.bold: false
            }

            Rectangle {
                width: parent.width
                height: 80
                radius: 10
                color: Theme.field

                ScrollView {
                    id: descriptionScrollView
                    anchors.fill: parent
                    anchors.margins: 10
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    TextEdit {
                        text: modDescription || qsTranslate("Application", "No description provided.")
                        color: modDescription ? Theme.textBody : Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                        wrapMode: TextEdit.WordWrap
                        textFormat: TextEdit.AutoText
                        readOnly: true
                        selectByMouse: true
                        width: descriptionScrollView.availableWidth
                    }
                }
            }
        }

        Column {
            width: parent.width
            spacing: 8

            Text {
                text: qsTranslate("Application", "Details")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 16
                font.bold: false
            }

            Rectangle {
                width: parent.width
                height: modGameBananaUrl ? 152 : 120
                radius: 10
                color: Theme.field

                Column {
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 8

                    Row {
                        spacing: 10
                        Text {
                            text: qsTranslate("Application", "UUID:")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            width: 100
                        }
                        Text {
                            text: modUuid
                            color: Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            elide: Text.ElideMiddle
                            width: 350
                        }
                    }

                    Row {
                        spacing: 10
                        Text {
                            text: qsTranslate("Application", "Created:")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            width: 100
                        }
                        Text {
                            text: modCreatedDate || qsTranslate("Application", "Unknown")
                            color: Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                        }
                    }

                    Row {
                        spacing: 10
                        Text {
                            text: qsTranslate("Application", "Audio Files:")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            width: 100
                        }
                        Text {
                            text: (modFileCount !== 1 ? qsTranslate("Application", "%1 replacements") : qsTranslate("Application", "%1 replacement")).arg(modFileCount)
                            color: Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                        }
                    }

                    Row {
                        spacing: 10
                        Text {
                            text: qsTranslate("Application", "Target PCKs:")
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            width: 100
                        }
                        Text {
                            text: {
                                var pckCount = Object.keys(modReplacements).length
                                return (pckCount !== 1 ? qsTranslate("Application", "%1 PCK files") : qsTranslate("Application", "%1 PCK file")).arg(pckCount)
                            }
                            color: Theme.textBody
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                        }
                    }

                    Row {
                        visible: modGameBananaUrl !== ""
                        spacing: 10
                        Text {
                            text: "GameBanana:"
                            color: Theme.textDescription
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            width: 100
                        }
                        Text {
                            text: qsTranslate("Application", "Open mod page")
                            color: gameBananaLinkMouse.containsMouse ? Theme.accentLight : Theme.accent
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            font.underline: true
                            Behavior on color { ColorAnimation { duration: 120 } }

                            MouseArea {
                                id: gameBananaLinkMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Qt.openUrlExternally(modGameBananaUrl)
                            }
                        }
                    }
                }
            }
        }
    }

    Row {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 25
        anchors.bottomMargin: 25
        spacing: 10

        UiButton {
            implicitWidth: 150
            implicitHeight: 45
            text: qsTranslate("Application", "Export to %1").arg(modFileExt)
            buttonColor: Theme.accentDisabled
            hoverColor: Theme.accentDisabled
            pressedColor: Theme.accentDisabled
            hoverScale: 1.03
            onClicked: exportRequested(modUuid)
        }

        UiButton {
            implicitWidth: 120
            implicitHeight: 45
            text: qsTranslate("Application", "Close")
            hoverColor: Theme.accent
            pressedColor: Theme.accent
            hoverScale: 1.03
            allowDuringWrite: true
            onClicked: hide()
        }
    }

    Popup {
        id: fullImagePopup
        width: 512
        height: 512
        anchors.centerIn: parent
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 200 }
                NumberAnimation { property: "scale"; from: 0.9; to: 1.0; duration: 200; easing.type: Easing.OutBack }
            }
        }

        exit: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 1.0; to: 0.0; duration: 200 }
                NumberAnimation { property: "scale"; from: 1.0; to: 0.9; duration: 200 }
            }
        }

        background: Rectangle {
            color: Theme.field
            radius: Theme.radiusLarge || 15
            border.color: Theme.border
            border.width: 1
        }

        Image {
            anchors.fill: parent
            anchors.margins: 10
            source: thumbnailContainer.source
            fillMode: Image.PreserveAspectFit
            mipmap: true

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: fullImagePopup.close()
            }
        }
    }

    function show() {
        visible = true
    }

    function setModInfo(info) {
        modUuid = info.uuid || ""
        modName = info.name || qsTranslate("Application", "Unknown")
        modAuthor = info.author || qsTranslate("Application", "Unknown")
        modVersion = info.version || "1.0.0"
        modDescription = info.description || ""
        modThumbnailPath = info.thumbnailPath || ""
        modCreatedDate = info.createdDate || ""
        modFileCount = info.fileCount || 0
        modReplacements = info.replacements || {}
        modGameBananaUrl = info.gamebananaUrl || ""
    }
}
