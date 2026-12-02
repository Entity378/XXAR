import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiDialogFrame {
    id: overlay

    title: qsTranslate("Application", "Replace the draft?")
    cardWidth: 520

    Text {
        Layout.fillWidth: true
        text: hircEditorBackend.changesCount === 1
              ? qsTranslate("Application", "The imported mod takes the place of this draft, and its 1 change can't come back with Undo.")
              : qsTranslate("Application", "The imported mod takes the place of this draft, and its %1 changes can't come back with Undo.").arg(hircEditorBackend.changesCount)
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
            text: qsTranslate("Application", "Choose the mod…")
            onClicked: {
                overlay.close()
                hircEditorBackend.importModForEditing()
            }
        }
    }
}
