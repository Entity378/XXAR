import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../components"
import "."

DialogFrame {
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
        XXARButton {
            allowDuringWrite: true
            text: qsTranslate("Application", "Cancel")
            buttonColor: Theme.cardBackground
            textColor: Theme.textPrimary
            onClicked: overlay.close()
        }
        XXARButton {
            text: qsTranslate("Application", "Reset")
            onClicked: {
                overlay.close()
                hircEditorBackend.resetAll()
            }
        }
    }
}
