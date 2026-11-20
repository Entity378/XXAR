import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// Add WEM: an audio file, an id of your choice (a free one is proposed) and the music pck it goes into.
UiDialogFrame {
    id: overlay

    property var target: ({})
    property string filePath: ""
    property var idState: ({ block: true, note: "" })

    function openFor(wantedTarget) {
        target = wantedTarget
        filePath = ""
        idField.input.text = hircEditorBackend.proposeWemId()
        checkId()
        pointCheck.checked = true
        var home = hircEditorBackend.homePck(wantedTarget)
        pckSelect.value = home !== "" ? home : (hircEditorBackend.musicPcks.length ? hircEditorBackend.musicPcks[0].name : "")
        open()
    }

    function checkId() {
        idState = hircEditorBackend.wemIdState(idField.input.text)
    }

    title: qsTranslate("Application", "Add WEM")
    cardWidth: 520

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text { text: qsTranslate("Application", "Audio file"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            UiSmallButton {
                text: qsTranslate("Application", "Browse…")
                allowDuringWrite: true
                onClicked: {
                    var path = hircEditorBackend.browseAudioFile()
                    if (path !== "")
                        overlay.filePath = path
                }
            }
            Text {
                Layout.fillWidth: true
                text: overlay.filePath !== "" ? overlay.filePath.split(/[\\/]/).pop() : qsTranslate("Application", "No file chosen · wav, mp3, ogg or wem")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: 12
                elide: Text.ElideMiddle
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text { text: qsTranslate("Application", "WEM id"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
        UiTextBox {
            id: idField
            Layout.fillWidth: true
            boxHeight: 34
            fontSize: 13
            numeric: true
            color: Theme.surfaceDark
            radius: 10
            Connections {
                target: idField.input
                function onTextEdited() { overlay.checkId() }
            }
        }
        Text {
            text: overlay.idState.note
            color: overlay.idState.block ? Theme.warningAccent : Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 11
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text {
            text: qsTranslate("Application", "Music pck")
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
        UiSelectBox {
            id: pckSelect
            Layout.fillWidth: true
            boxHeight: 34
            fontSize: 13
            boxColor: Theme.surfaceDark
            options: hircEditorBackend.musicPcks.map(function(pck) { return { text: pck.name, value: pck.name } })
            onPicked: function(value) { pckSelect.value = value }
        }
    }

    UiCheckLabel {
        id: pointCheck
        fontSize: 12
        text: overlay.target.new_sub
              ? qsTranslate("Application", "Use it for a new subtrack of track %1").arg(overlay.target.tid)
              : qsTranslate("Application", "Point clip %1 of track %2 at it").arg((overlay.target.ci || 0) + 1).arg(overlay.target.tid)
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Item { Layout.fillWidth: true }
        UiButton {
            allowDuringWrite: true
            text: qsTranslate("Application", "Cancel")
            buttonColor: Theme.cardBackground
            textColor: Theme.textPrimary
            onClicked: overlay.close()
        }
        UiButton {
            text: qsTranslate("Application", "Add WEM")
            enabled: !overlay.idState.block && overlay.filePath !== ""
            onClicked: {
                overlay.close()
                hircEditorBackend.addWem(overlay.filePath, idField.input.text, pckSelect.value, pointCheck.checked ? overlay.target : null)
            }
        }
    }
}
