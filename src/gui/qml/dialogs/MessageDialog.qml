import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root

    property string title: qsTranslate("Application", "Title")
    property string message: qsTranslate("Application", "Message")
    property string confirmText: qsTranslate("Application", "OK")
    property string cancelText: qsTranslate("Application", "Cancel")
    property bool isConfirmation: false
    property string actionId: ""
    property string customStickerPath: ""

    // Optional clickable line under the message, so URLs are not buried in wrapped text.
    property string linkUrl: ""
    property string linkText: ""

    property bool showCheckbox: false
    property string checkboxText: ""
    property alias isChecked: dontShowCheck.checked

    signal confirmed(string action)
    signal cancelled()

    property int randomSticker: Math.floor(Math.random() * 3)

    cardHeight: contentColumn.height + 60

    onVisibleChanged: {
        if (visible && customStickerPath === "") {
            randomSticker = Math.floor(Math.random() * 3)
        } else if (!visible) {
            customStickerPath = ""
            linkUrl = ""
            linkText = ""
        }
    }

    onDismissed: {
        hide()
        cancelled()
    }

    Column {
        id: contentColumn
        width: parent.width - 60
        anchors.centerIn: parent
        spacing: 25

        Item { height: 10; width: 1 }

        Image {
            source: root.customStickerPath !== "" ? root.customStickerPath :
                    root.randomSticker === 0 ? Theme.asset("SunnaMad.png") :
                    root.randomSticker === 1 ? Theme.asset("AntonWHAT.png") :
                    Theme.asset("SeedSuprise.png")
            width: 160
            height: 160
            fillMode: Image.PreserveAspectFit
            mipmap: true
            anchors.horizontalCenter: parent.horizontalCenter
        }

        Text {
            text: root.title
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: 24
            font.bold: false
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
        }

        Column {
            width: parent.width
            spacing: 12

            Text {
                text: root.message
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 16
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                lineHeight: 1.4
            }

            Text {
                visible: root.linkUrl !== ""
                text: root.linkText
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: 16
                font.underline: linkMouse.containsMouse
                width: parent.width
                wrapMode: Text.WrapAnywhere
                horizontalAlignment: Text.AlignHCenter

                MouseArea {
                    id: linkMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: Qt.openUrlExternally(root.linkUrl)
                }
            }
        }

        UiCheckLabel {
            id: dontShowCheck
            anchors.horizontalCenter: parent.horizontalCenter
            visible: root.showCheckbox
            text: root.checkboxText
            fontSize: 14
            boxHeight: 20
            spacing: 10
            allowDuringWrite: true
            indicator: UiCheckMark {
                y: (dontShowCheck.height - height) / 2
                checked: dontShowCheck.checked
                checkedBorderColor: Theme.checkboxBorder
            }
        }

        RowLayout {
            spacing: 20
            Layout.alignment: Qt.AlignHCenter
            width: parent.width

            Item { Layout.fillWidth: true }

            UiButton {
                id: cancelButton
                implicitWidth: 120
                implicitHeight: 45
                visible: root.isConfirmation
                text: root.cancelText
                buttonColor: Theme.accentDisabled
                hoverColor: Theme.accentDisabled
                pressedColor: Theme.accentDisabled
                textColor: Theme.text
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: root.dismissed()
            }

            UiButton {
                implicitWidth: 120
                implicitHeight: 45
                text: root.confirmText
                hoverColor: Theme.accent
                pressedColor: Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: !root.isConfirmation
                onClicked: {
                    root.hide()
                    root.confirmed(root.actionId)
                }
            }

            Item { Layout.fillWidth: true }
        }

        Item { height: 5; width: 1 }
    }
}
