import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root
    cardWidth: Math.min(550, width - 40)
    cardHeight: Math.min(contentColumn.height + 60, height - 80)
    // Esc and a click outside answer as Later does, except while the update downloads.
    onDismissed: {
        if (!isDownloading) {
            hide()
            updateDismissed()
        }
    }

    property string version: ""
    property string changelog: ""
    property bool isDownloading: false
    property int downloadPercent: 0

    signal updateAccepted()
    signal updateDismissed()

    onVisibleChanged: {
        if (visible) {
            isDownloading = false
            downloadPercent = 0
        }
    }

    Column {
        id: contentColumn
        width: parent.width - 60
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: 30
        spacing: 20

        Image {
            source: Theme.asset("update-available.png")
            width: 120
            height: 120
            fillMode: Image.PreserveAspectFit
            mipmap: true
            anchors.horizontalCenter: parent.horizontalCenter
        }

        Text {
            text: qsTranslate("Application", "Update Available!")
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: 24
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
        }

        Text {
            text: qsTranslate("Application", "Version %1 is ready to download.").arg(root.version)
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 16
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
        }

        Column {
            width: parent.width
            spacing: 8
            visible: root.changelog.length > 0

            Text {
                text: qsTranslate("Application", "What's New")
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: 16
            }

            Rectangle {
                width: parent.width
                height: Math.min(changelogText.contentHeight + 20, 200)
                color: Theme.field
                radius: 10
                border.color: Theme.border
                border.width: 1

                Flickable {
                    id: changelogFlickable
                    anchors.fill: parent
                    anchors.margins: 10
                    contentHeight: changelogText.contentHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    ScrollBar.vertical: ScrollBar {
                        active: true
                        policy: changelogFlickable.contentHeight > changelogFlickable.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff

                        contentItem: Rectangle {
                            implicitWidth: 4
                            radius: 2
                            color: Theme.scrollHandle
                        }
                    }

                    Text {
                        id: changelogText
                        width: changelogFlickable.width - 10
                        text: root.changelog
                        textFormat: Text.MarkdownText
                        color: Theme.textBody
                        font.family: Theme.fontFamily
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                        onLinkActivated: Qt.openUrlExternally(link)
                        lineHeight: 1.4
                    }
                }
            }
        }

        Column {
            width: parent.width
            spacing: 8
            visible: root.isDownloading

            Rectangle {
                width: parent.width
                height: 6
                radius: 3
                color: Theme.field

                Rectangle {
                    width: parent.width * (root.downloadPercent / 100)
                    height: parent.height
                    radius: 3
                    color: Theme.accent
                    Behavior on width { NumberAnimation { duration: 150 } }
                }
            }

            Text {
                text: qsTranslate("Application", "Downloading... %1%").arg(root.downloadPercent)
                color: Theme.textDescription
                font.family: Theme.fontFamily
                font.pixelSize: 13
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }

        RowLayout {
            spacing: 20
            width: parent.width

            Item { Layout.fillWidth: true }

            UiButton {
                visible: !root.isDownloading
                implicitWidth: 120
                implicitHeight: 45
                text: qsTranslate("Application", "Later")
                buttonColor: Theme.accentDisabled
                hoverColor: Theme.accentDisabled
                pressedColor: Theme.accentDisabled
                textColor: Theme.text
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: {
                    root.hide()
                    root.updateDismissed()
                }
            }

            UiButton {
                implicitWidth: 140
                implicitHeight: 45
                text: root.isDownloading ? qsTranslate("Application", "Updating...") : qsTranslate("Application", "Update Now")
                buttonColor: root.isDownloading ? Theme.buttonDisabled : Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                busy: root.isDownloading
                enabled: !root.isDownloading
                opacity: writeLocked ? 0.55 : root.isDownloading ? 0.7 : 1.0
                onClicked: {
                    root.isDownloading = true
                    root.updateAccepted()
                }
            }

            Item { Layout.fillWidth: true }
        }

        Item { height: 5; width: 1 }
    }

    function show(ver, notes) {
        version = ver
        changelog = notes
        visible = true
    }
}
