import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"

Popup {
    id: dialog

    property string title: ""
    property int cardWidth: 940
    default property alias content: body.data

    parent: Overlay.overlay
    modal: true
    focus: true
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.round((parent.height - height) / 2) : 0
    width: Math.min(cardWidth, (parent ? parent.width : cardWidth) - 32)
    height: Math.min(640, implicitHeight, (parent ? parent.height : 640) * 0.92)
    padding: 20
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    Overlay.modal: Rectangle {
        color: Theme.withAlpha(Theme.shadow, 0.62)
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Vertical
                GradientStop { position: 0.0; color: Theme.accentWash }
                GradientStop { position: 0.55; color: "transparent" }
            }
        }
    }

    enter: Transition {
        NumberAnimation { property: "scale"; from: 0.9; to: 1; duration: 200; easing.type: Easing.OutBack }
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 150 }
    }

    background: Rectangle {
        color: Theme.page
        border.color: Theme.card
        border.width: 1
        radius: 36
    }

    contentItem: ColumnLayout {
        spacing: 12
        Text {
            Layout.fillWidth: true
            visible: dialog.title !== ""
            text: dialog.title
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: 16
        }
        ColumnLayout {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10
        }
    }
}
