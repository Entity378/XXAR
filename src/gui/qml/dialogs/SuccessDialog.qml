import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root

    property string title: qsTranslate("Application", "Success")
    property string message: qsTranslate("Application", "Operation completed successfully")
    property string customStickerPath: ""

    property int randomSticker: Math.floor(Math.random() * 3)

    cardHeight: contentColumn.height + 60

    onVisibleChanged: {
        if (visible) {
            randomSticker = Math.floor(Math.random() * 3)
        }
    }

    onDismissed: {
        hide()
        closed()
    }

    signal closed()

    Column {
        id: contentColumn
        width: parent.width - 60
        anchors.centerIn: parent
        spacing: 25

        Item { height: 10; width: 1 }

        Image {
            source: root.customStickerPath !== "" ? root.customStickerPath :
                    (root.randomSticker === 0 ? Theme.asset("AliceMoney.png") :
                     root.randomSticker === 1 ? Theme.asset("AriaHappy.png") :
                     Theme.asset("HarumasaHehe.png"))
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

        RowLayout {
            spacing: 20
            Layout.alignment: Qt.AlignHCenter
            width: parent.width

            Item { Layout.fillWidth: true }

            UiButton {
                implicitWidth: 120
                implicitHeight: 45
                text: qsTranslate("Application", "OK")
                hoverColor: Theme.accent
                pressedColor: Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: root.dismissed()
            }

            Item { Layout.fillWidth: true }
        }

        Item { height: 5; width: 1 }
    }
}
