import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// Current Changes: one row per staged object, like the draft, each with its own Revert.
UiDialogFrame {
    id: overlay

    property var rows: []

    function refresh() {
        rows = hircEditorBackend.changeRows()
    }

    title: qsTranslate("Application", "Current Changes (%1)").arg(rows.length)
    onAboutToShow: refresh()

    Connections {
        target: hircEditorBackend
        function onDraftChanged() { if (overlay.visible) overlay.refresh() }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 30
        radius: 8
        color: Theme.surfaceDark
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            spacing: 10
            Text { Layout.preferredWidth: 84; text: qsTranslate("Application", "Type"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            Text { Layout.preferredWidth: 200; text: qsTranslate("Application", "Target"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            Text { Layout.fillWidth: true; text: qsTranslate("Application", "Change"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            Text { Layout.preferredWidth: 76; text: qsTranslate("Application", "Actions"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
        }
    }

    ListView {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredHeight: Math.min(contentHeight, 420)
        clip: true
        spacing: 6
        model: overlay.rows
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        delegate: Rectangle {
            width: ListView.view.width - 6
            height: changeRow.implicitHeight + 18
            radius: 8
            color: Theme.surfaceDark

            RowLayout {
                id: changeRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                spacing: 10

                Rectangle {
                    Layout.preferredWidth: 84
                    Layout.preferredHeight: 22
                    radius: 4
                    color: modelData.cls === "add" ? Theme.primaryAccent : Theme.cardBackground
                    Text {
                        anchors.centerIn: parent
                        text: modelData.kind
                        color: modelData.cls === "add" ? Theme.textOnAccent : Theme.textPrimary
                        font.family: Theme.fontFamily
                        font.pixelSize: 11
                    }
                }
                Column {
                    Layout.preferredWidth: 200
                    Text { width: parent.width; text: modelData.target; color: Theme.textPrimary; font.family: Theme.fontFamily; font.pixelSize: 12; elide: Text.ElideRight }
                    Text { width: parent.width; text: modelData.sub; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 11; elide: Text.ElideRight }
                }
                Column {
                    Layout.fillWidth: true
                    spacing: 2
                    Repeater {
                        model: modelData.lines
                        Text {
                            width: parent.width
                            text: "• " + modelData
                            color: Theme.textPrimary
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                    }
                }
                UiSmallButton {
                    Layout.preferredWidth: 76
                    text: qsTranslate("Application", "Revert")
                    onClicked: hircEditorBackend.revertChange(modelData.rev)
                }
            }
        }
    }

    Text {
        visible: overlay.rows.length === 0
        Layout.fillWidth: true
        Layout.margins: 18
        horizontalAlignment: Text.AlignHCenter
        text: qsTranslate("Application", "No staged changes yet. Edit a group, a cue or a track and it shows up here.")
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
            text: qsTranslate("Application", "Close")
            buttonColor: Theme.cardBackground
            textColor: Theme.textPrimary
            onClicked: overlay.close()
        }
        UiButton {
            text: qsTranslate("Application", "Remove from Game")
            visible: hircEditorBackend.changesInGame
            buttonColor: Theme.cardBackground
            textColor: Theme.textPrimary
            onClicked: {
                overlay.close()
                hircEditorBackend.removeChangesFromGame()
            }
        }
        UiButton {
            text: qsTranslate("Application", "Apply Changes")
            enabled: overlay.rows.length > 0
            onClicked: {
                overlay.close()
                hircEditorBackend.applyChanges()
            }
        }
    }
}
