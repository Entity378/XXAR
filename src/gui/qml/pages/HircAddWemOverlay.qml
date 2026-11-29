import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// Add WEM: an audio file, an id of your choice (a free one is proposed) and the music pck it goes into.
// New music takes the same three for a new piece that a switch plays, with no clip to point at it.
UiDialogFrame {
    id: overlay

    property var target: ({})
    property string musicSwitch: ""
    property string filePath: ""
    property var idState: ({ block: true, note: "" })

    function openFor(wantedTarget) {
        musicSwitch = ""
        openWith(wantedTarget)
    }

    function openForMusic(switchIdText) {
        musicSwitch = switchIdText
        openWith({})
    }

    function openWith(wantedTarget) {
        target = wantedTarget
        filePath = ""
        var proposed = hircEditorBackend.proposeWemId()
        idField.value = proposed
        idField.input.text = proposed
        checkId()
        pointCheck.checked = true
        var home = hircEditorBackend.homePck(wantedTarget)
        pckSelect.value = home !== "" ? home : (hircEditorBackend.musicPcks.length ? hircEditorBackend.musicPcks[0].name : "")
        open()
    }

    function checkId() {
        idState = hircEditorBackend.wemIdState(idField.input.text)
    }

    title: musicSwitch !== "" ? qsTranslate("Application", "New music") : qsTranslate("Application", "Add WEM")
    cardWidth: 520

    Text {
        Layout.fillWidth: true
        visible: overlay.musicSwitch !== ""
        text: qsTranslate("Application", "The audio loops in a new playlist under switch %1 and plays through the switch's bus, effects and states. Then add a path that plays it.").arg(overlay.musicSwitch)
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 12
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text { text: qsTranslate("Application", "Audio file"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
        // The file box and its Browse are built as the Export dialog's, Browse as tall as the box.
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Rectangle {
                id: fileBox
                Layout.fillWidth: true
                Layout.preferredHeight: 34
                radius: 10
                color: Theme.surfaceDark
                border.width: 1
                border.color: Theme.lineColorLight
                Text {
                    anchors.fill: parent
                    anchors.leftMargin: 9
                    anchors.rightMargin: 9
                    verticalAlignment: Text.AlignVCenter
                    text: overlay.filePath !== "" ? overlay.filePath.split(/[\\/]/).pop() : qsTranslate("Application", "No file chosen · wav, mp3, ogg or wem")
                    color: overlay.filePath !== "" ? Theme.textPrimary : Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    elide: Text.ElideMiddle
                }
            }
            UiButton {
                Layout.preferredHeight: fileBox.height
                allowDuringWrite: true
                text: qsTranslate("Application", "Browse…")
                buttonColor: Theme.cardBackground
                textColor: Theme.textPrimary
                onClicked: {
                    var path = hircEditorBackend.browseAudioFile()
                    if (path !== "")
                        overlay.filePath = path
                }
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
            // The field keeps the id once it is committed, since the box shows its value again after every edit.
            onCommitted: function(typed) {
                idField.value = typed
                overlay.checkId()
            }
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
        visible: overlay.musicSwitch === ""
        fontSize: 12
        text: overlay.target.new_sub
              ? qsTranslate("Application", "Use it for a new subtrack of track %1").arg(String(overlay.target.tid))
              : qsTranslate("Application", "Point clip %1 of track %2 at it").arg((overlay.target.ci || 0) + 1).arg(String(overlay.target.tid))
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
            text: overlay.musicSwitch !== "" ? qsTranslate("Application", "Add music") : qsTranslate("Application", "Add WEM")
            enabled: !overlay.idState.block && overlay.filePath !== ""
            onClicked: {
                overlay.close()
                if (overlay.musicSwitch !== "")
                    hircEditorBackend.addMusicPiece(overlay.filePath, idField.input.text, pckSelect.value, overlay.musicSwitch)
                else
                    hircEditorBackend.addWem(overlay.filePath, idField.input.text, pckSelect.value, pointCheck.checked ? overlay.target : null)
            }
        }
    }
}
