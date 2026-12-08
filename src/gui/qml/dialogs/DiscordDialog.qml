import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root
    cardHeight: contentColumn.height + 60
    onDismissed: hide()

    Column {
        id: contentColumn
        width: parent.width - 60
        anchors.centerIn: parent
        spacing: 25

        Item { height: 10; width: 1 }

        Image {
            source: Theme.asset("Knock-Knock.png")
            width: 160
            height: 160
            fillMode: Image.PreserveAspectFit
            mipmap: true
            anchors.horizontalCenter: parent.horizontalCenter
        }

        Text {
            text: qsTranslate("Application", "Need Help?")
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: 24
            font.bold: false
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
        }

        Text {
            text: qsTranslate("Application", "Join our Discord server for support, mod sharing, and updates!")
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 16
            width: parent.width
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            lineHeight: 1.4
        }

        RowLayout {
            spacing: 20
            Layout.alignment: Qt.AlignHCenter
            width: parent.width

            Item { Layout.fillWidth: true }

            UiButton {
                implicitWidth: 120
                implicitHeight: 45
                text: qsTranslate("Application", "Close")
                buttonColor: Theme.accentDisabled
                hoverColor: Theme.accentDisabled
                pressedColor: Theme.accentDisabled
                textColor: Theme.text
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: {
                    root.hide()
                }
            }

            UiButton {
                implicitWidth: 160
                implicitHeight: 45
                text: qsTranslate("Application", "Join Discord")
                hoverColor: Theme.accent
                pressedColor: Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: Qt.openUrlExternally("https://discord.gg/dFbJy8gaCh")
            }

            Item { Layout.fillWidth: true }
        }

        Item { height: 5; width: 1 }
    }
}
