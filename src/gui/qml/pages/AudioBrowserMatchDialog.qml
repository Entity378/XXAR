import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root
    cardWidth: Math.min(550, width - 40)
    cardHeight: Math.min(contentColumn.height + 60, height - 80)
    backdropGradient: false
    // Esc and a click outside close as Cancel does, but never stop a match that runs: only Cancel does that.
    onDismissed: if (!isMatching) hide()
    objectName: "audioBrowserMatchDialog"

    property bool isMatching: false
    property int matchProgress: 0
    property int matchCurrent: 0
    property int matchTotal: 0
    property string selectedFilePath: ""
    property string selectedFileName: ""
    property string matchStatus: ""
    property bool languageOnly: false

    signal fileSelectionRequested()
    signal matchStartRequested(string filePath, bool languageOnly)
    signal matchCancelled()

    onVisibleChanged: {
        if (visible) {
            isMatching = false
            matchProgress = 0
            matchCurrent = 0
            matchTotal = 0
            matchStatus = ""
        }
    }

    Column {
        id: contentColumn
        width: parent.width - 60
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: 30
        spacing: 20

        Item { height: 10; width: 1 }

        Image {
            source: Theme.asset("find-matching-sound.png")
            width: 160
            height: 160
            fillMode: Image.PreserveAspectFit
            mipmap: true
            anchors.horizontalCenter: parent.horizontalCenter
        }

        Text {
            text: qsTranslate("Application", "Find Matching Sound")
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: 24
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
        }

        Column {
            width: parent.width
            spacing: 8

            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 6

                UiSvgIcon {
                    anchors.verticalCenter: parent.verticalCenter
                    name: "warning"
                    color: Theme.accent
                }

                Text {
                    text: qsTranslate("Application", "Experimental Beta Feature")
                    color: Theme.accent
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                    font.bold: true
                }
            }

            Text {
                text: qsTranslate("Application", "Audio matching is still being tested. Results may not always be accurate.")
                color: Theme.textBody
                font.family: Theme.fontFamily
                font.pixelSize: 13
                wrapMode: Text.WordWrap
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.4
            }

            Text {
                text: qsTranslate("Application", "Note: First time matching can take up to an hour as audio fingerprints are being cached.")
                color: Theme.textDescription
                font.family: Theme.fontFamily
                font.pixelSize: 12
                font.italic: true
                wrapMode: Text.WordWrap
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.4
            }
        }

        Column {
            width: parent.width
            spacing: 12

            Text {
                text: qsTranslate("Application", "Select Recording")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 14
            }

            Rectangle {
                width: parent.width
                height: 50
                color: Theme.field
                radius: 10
                border.color: Theme.border
                border.width: 1

                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: 15
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.right: browseButton.left
                    anchors.rightMargin: 10
                    text: root.selectedFileName || qsTranslate("Application", "No file selected")
                    color: root.selectedFileName ? Theme.text : Theme.textDescription
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    elide: Text.ElideMiddle
                }

                UiButton {
                    id: browseButton
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    implicitWidth: 90
                    implicitHeight: 34
                    text: qsTranslate("Application", "Browse...")
                    buttonRadius: 8
                    fontSize: 13
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: root.fileSelectionRequested()
                }
            }
        }

        UiCheckLabel {
            visible: !root.isMatching
            text: qsTranslate("Application", "Match only in current language folder")
            fontSize: 13
            boxHeight: 20
            spacing: 10
            tick.size: 20
            tick.radius: 4
            tick.fill: Theme.field
            tick.borderColor: Theme.border
            tick.tickSize: 16
            tick.fadeDuration: 100
            tick.checkedBorderWidth: 1
            checked: root.languageOnly
            allowDuringWrite: true
            onToggledByUser: function(on) { root.languageOnly = on }
        }

        Column {
            width: parent.width
            spacing: 12
            visible: root.isMatching

            Rectangle {
                width: parent.width
                height: 8
                radius: 4
                color: Theme.field

                Rectangle {
                    width: parent.width * (root.matchProgress / 100)
                    height: parent.height
                    radius: 4
                    color: Theme.accent
                    Behavior on width { NumberAnimation { duration: 150 } }
                }
            }

            Text {
                text: root.matchProgress + "%"
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: 16
                anchors.horizontalCenter: parent.horizontalCenter
            }

            Text {
                text: root.matchStatus || (root.matchTotal !== 1 ? qsTranslate("Application", "Matching... %1/%2 sounds") : qsTranslate("Application", "Matching... %1/%2 sound")).arg(root.matchCurrent).arg(root.matchTotal)
                color: Theme.textDescription
                font.family: Theme.fontFamily
                font.pixelSize: 13
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }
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
                    if (root.isMatching) {
                        root.matchCancelled()
                    }
                    root.hide()
                }
            }

            UiButton {
                property bool startable: !!root.selectedFilePath && !root.isMatching

                implicitWidth: 140
                implicitHeight: 45
                text: root.isMatching ? qsTranslate("Application", "Matching...") : qsTranslate("Application", "Start Matching")
                buttonColor: startable ? Theme.accent : Theme.buttonDisabled
                textColor: startable ? Theme.textOnAccent : Theme.textSecondary
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                busy: root.isMatching
                enabled: startable
                opacity: writeLocked ? 0.55 : startable ? 1.0 : 0.5
                onClicked: {
                    root.isMatching = true
                    root.matchStartRequested(root.selectedFilePath, root.languageOnly)
                }
            }

            Item { Layout.fillWidth: true }
        }

        Item { height: 5; width: 1 }
    }

    function show() {
        visible = true
    }

    function setSelectedFile(filePath) {
        selectedFilePath = filePath
        var parts = filePath.split("/")
        selectedFileName = parts[parts.length - 1]
    }

    function setProgress(current, total) {
        matchCurrent = current
        matchTotal = total
        if (total > 0) {
            matchProgress = Math.round(100 * current / total)
        }
    }

    function setStatus(message) {
        matchStatus = message
    }

    function setMatching(matching) {
        isMatching = matching
    }
}
