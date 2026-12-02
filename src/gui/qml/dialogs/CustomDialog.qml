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

    property string title: qsTranslate("Application", "Title")
    property string message: qsTranslate("Application", "Message")
    property string confirmText: qsTranslate("Application", "OK")
    property string cancelText: qsTranslate("Application", "Cancel")
    property bool isConfirmation: false
    property string actionId: ""
    property bool closing: false
    property string customStickerPath: ""

    // Optional clickable line under the message, so URLs are not buried in wrapped text.
    property string linkUrl: ""
    property string linkText: ""

    property bool showCheckbox: false
    property string checkboxText: ""
    property bool isChecked: false

    signal confirmed(string action)
    signal cancelled()

    property int randomSticker: Math.floor(Math.random() * 3)

    onVisibleChanged: {
        if (visible && customStickerPath === "") {
            randomSticker = Math.floor(Math.random() * 3)
        } else if (!visible) {
            customStickerPath = ""
            linkUrl = ""
            linkText = ""
        }
    }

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

            RowLayout {
                spacing: 10
                anchors.horizontalCenter: parent.horizontalCenter
                visible: root.showCheckbox

                Item {
                    width: 20
                    height: 20

                    Rectangle {
                        anchors.fill: parent
                        radius: 4
                        color: "transparent"
                        border.color: Theme.checkboxBorder
                        border.width: 2

                        Rectangle {
                            anchors.centerIn: parent
                            width: 12
                            height: 12
                            radius: 2
                            color: Theme.accent
                            visible: root.isChecked
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.isChecked = !root.isChecked
                    }
                }

                Text {
                    text: root.checkboxText
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 14

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.isChecked = !root.isChecked
                    }
                }
            }

            RowLayout {
                spacing: 20
                Layout.alignment: Qt.AlignHCenter
                width: parent.width

                Item { Layout.fillWidth: true }

                Rectangle {
                    id: cancelBtn
                    width: 120
                    height: 45
                    color: Theme.accentDisabled
                    radius: Theme.radiusMedium
                    visible: root.isConfirmation
                    scale: cancelMouse.pressed ? 0.97 : (cancelMouse.containsMouse ? 1.03 : 1.0)
                    Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }

                    Text {
                        anchors.centerIn: parent
                        text: root.cancelText
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeNormal
                    }

                    MouseArea {
                        id: cancelMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            root.closing = true
                            hideTimer.start()
                            root.cancelled()
                        }
                    }
                }

                Rectangle {
                    width: 120
                    height: 45
                    color: Theme.accent
                    radius: Theme.radiusMedium
                    scale: confirmMouse.pressed ? 0.97 : (confirmMouse.containsMouse ? 1.03 : 1.0)
                    Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }

                    Text {
                        anchors.centerIn: parent
                        text: root.confirmText
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeNormal
                    }

                    MouseArea {
                        id: confirmMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            root.closing = true
                            hideTimer.start()
                            root.confirmed(root.actionId)
                        }
                    }
                }

                Item { Layout.fillWidth: true }
            }

            Item { height: 5; width: 1 }
        }
    }
}
