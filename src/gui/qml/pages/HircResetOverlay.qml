import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiDialogFrame {
    id: overlay

    title: qsTranslate("Application", "Reset all changes?")
    cardWidth: 520

    Text {
        Layout.fillWidth: true
        text: qsTranslate("Application", "Every staged edit in this draft goes back to the game's values. Applied mods are not touched.")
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
            onClicked: overlay.close()
        }
        UiButton {
            text: qsTranslate("Application", "Reset")
            onClicked: {
                overlay.close()
                hircEditorBackend.resetAll()
            }
        }
    }
}
