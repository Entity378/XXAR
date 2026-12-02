import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Item {
    id: root
    visible: false
    anchors.fill: parent
    z: 2000

    property string title: qsTranslate("Application", "Success")
    property string message: qsTranslate("Application", "Operation completed successfully")
    property string customStickerPath: ""
    property bool closing: false

    property int randomSticker: Math.floor(Math.random() * 3)

    onVisibleChanged: {
        if (visible) {
            randomSticker = Math.floor(Math.random() * 3)
        }
    }

    signal closed()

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
        width: Math.min(500, parent.width - 40)
        height: contentCol.height + 60
        anchors.centerIn: parent
        color: Theme.page
        radius: 20
        border.color: Theme.border
        border.width: 1
        scale: (!closing && visible) ? 1.0 : 0.9
        opacity: (!closing && visible) ? 1.0 : 0.0
        Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
        Behavior on opacity { NumberAnimation { duration: 200 } }

        Column {
            id: contentCol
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

                Rectangle {
                    width: 120
                    height: 45
                    color: Theme.accent
                    radius: Theme.radiusMedium
                    scale: okMouse.pressed ? 0.97 : (okMouse.containsMouse ? 1.03 : 1.0)
                    Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }

                    Text {
                        anchors.centerIn: parent
                        text: qsTranslate("Application", "OK")
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeNormal
                    }

                    MouseArea {
                        id: okMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            root.closing = true
                            hideTimer.start()
                            root.closed()
                        }
                    }
                }

                Item { Layout.fillWidth: true }
            }

            Item { height: 5; width: 1 }
        }
    }
}
