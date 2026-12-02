import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Effects
import "../app"
import "../components"

Item {
    id: modInfoDialog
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

    visible: false
    property bool closing: false

    signal exportRequested(string uuid)

    Timer {
        id: hideTimer
        interval: 200
        onTriggered: {
            visible = false
            closing = false
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.withAlpha(Theme.shadow, 0.5)
        opacity: (!closing && visible) ? 1.0 : 0.0
        Behavior on opacity { NumberAnimation { duration: 200 } }

        UiBackdropGradient {}

        UiOverlayBackdropMouseArea {}
    }

    Rectangle {
        id: dialog
        anchors.centerIn: parent
        width: 600
        height: 550
        color: Theme.page
        radius: 20
        scale: (!closing && visible) ? 1.0 : 0.9
        opacity: (!closing && visible) ? 1.0 : 0.0
        Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
        Behavior on opacity { NumberAnimation { duration: 200 } }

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

                Rectangle {
                    id: thumbnailContainer
                    width: 100
                    height: 100
                    color: Theme.thumbnail
                    radius: 36.44

                    Image {
                        id: thumbnailImage
                        anchors.fill: parent
                        source: {
                            if (!modThumbnailPath) return "";
                            if (modThumbnailPath.startsWith("file:///")) return modThumbnailPath;
                            return "file:///" + modThumbnailPath.replace(/\\/g, "/");
                        }
                        fillMode: Image.PreserveAspectCrop
                        smooth: true
                        mipmap: true
                        visible: false
                        layer.enabled: true
                    }

                    Rectangle {
                        id: thumbnailMask
                        anchors.fill: parent
                        radius: 36.44
                        visible: false
                        layer.enabled: true
                    }

                    MultiEffect {
                        anchors.fill: thumbnailImage
                        source: thumbnailImage
                        maskEnabled: true
                        maskSource: thumbnailMask
                        visible: modThumbnailPath && modThumbnailPath.length > 0
                    }

                    Text {
                        anchors.centerIn: parent
                        text: modName ? modName.charAt(0).toUpperCase() : "M"
                        color: Theme.textDescription
                        font.family: Theme.fontFamily
                        font.pixelSize: 42
                        visible: !modThumbnailPath || modThumbnailPath.length === 0
                    }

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
                        id: descScrollView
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
                            width: descScrollView.availableWidth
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
                                text: qsTranslate("Application", "%1 replacement(s)").replace("%1", modFileCount)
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
                                text: qsTranslate("Application", "%1 PCK file(s)").replace("%1", Object.keys(modReplacements).length)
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
                                color: gbLinkMouse.containsMouse ? Theme.accentLight : Theme.accent
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                font.underline: true
                                Behavior on color { ColorAnimation { duration: 120 } }

                                MouseArea {
                                    id: gbLinkMouse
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

            Rectangle {
                width: 150
                height: 45
                radius: Theme.radiusMedium
                color: Theme.accentDisabled
                scale: exportBtnMouse.pressed ? 0.97 : (exportBtnMouse.containsMouse ? 1.03 : 1.0)
                Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }

                Text {
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "Export to %1").replace("%1", modFileExt)
                    color: Theme.textOnAccent
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeMedium
                }

                UiMouseArea {
                    id: exportBtnMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: exportRequested(modUuid)
                }
            }

            Rectangle {
                width: 120
                height: 45
                radius: Theme.radiusMedium
                color: Theme.accent
                scale: closeBtnMouse.pressed ? 0.97 : (closeBtnMouse.containsMouse ? 1.03 : 1.0)
                Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }

                Text {
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "Close")
                    color: Theme.textOnAccent
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeMedium
                }

                MouseArea {
                    id: closeBtnMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: hide()
                }
            }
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
            source: thumbnailImage.source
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

    function hide() {
        closing = true
        hideTimer.start()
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
