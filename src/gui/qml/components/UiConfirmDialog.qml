import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"

// A question with Cancel and the button that acts: confirmed() fires once the dialog has closed.
UiDialogFrame {
    id: dialog

    property string message: ""
    property string confirmText: ""
    signal confirmed()

    cardWidth: 520

    Text {
        Layout.fillWidth: true
        text: dialog.message
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 13
        wrapMode: Text.WordWrap
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Item { Layout.fillWidth: true }
        UiButton {
            allowDuringWrite: true
            text: qsTranslate("Application", "Cancel")
            buttonColor: Theme.card
            hoverColor: Theme.cardHover
            pressedColor: Theme.cardPressed
            textColor: Theme.text
            onClicked: dialog.close()
        }
        UiButton {
            text: dialog.confirmText
            onClicked: {
                dialog.close()
                dialog.confirmed()
            }
        }
    }
}
