import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// Current Changes: one row per staged object, like the draft, each with an arrow to where it is made and its own Revert.
UiDialogFrame {
    id: overlay

    property var rows: []
    signal showRequested(string tab)

    function refresh() {
        rows = hircEditorBackend.changeRows()
    }

    function showChange(rev) {
        var tab = hircEditorBackend.showChange(rev)
        if (tab === "")
            return
        close()
        showRequested(tab)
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
        // As in the Browser, the rows are as wide as the header, and Actions is centred over the arrows and the Revert buttons.
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            spacing: 10
            Text { Layout.preferredWidth: 84; text: qsTranslate("Application", "Type"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            Text { Layout.preferredWidth: 200; text: qsTranslate("Application", "Target"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            Text { Layout.fillWidth: true; text: qsTranslate("Application", "Change"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            Text { Layout.preferredWidth: 112; horizontalAlignment: Text.AlignHCenter; text: qsTranslate("Application", "Actions"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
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
            width: ListView.view.width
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
                        // A line that wraps goes on under its text, not under its bullet.
                        Row {
                            width: parent.width
                            Text { id: lineBullet; text: "• "; color: Theme.textPrimary; font.family: Theme.fontFamily; font.pixelSize: 12 }
                            Text {
                                width: parent.width - lineBullet.width
                                text: modelData
                                color: Theme.textPrimary
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
                // A change with no page of its own keeps the arrow's room, so the Revert buttons stay in a column.
                Rectangle {
                    Layout.preferredWidth: 26
                    Layout.preferredHeight: 26
                    radius: 13
                    opacity: modelData.can_show === true ? 1 : 0
                    color: showMouse.containsMouse ? Qt.lighter(Theme.cardBackground, 1.1) : Theme.cardBackground
                    Text {
                        anchors.centerIn: parent
                        text: "↗"
                        color: Theme.textPrimary
                        font.family: Theme.fontFamilySymbols
                        font.pixelSize: 13
                    }
                    UiMouseArea {
                        id: showMouse
                        anchors.fill: parent
                        enabled: modelData.can_show === true
                        hoverEnabled: true
                        allowDuringWrite: true
                        dimParentWhileLocked: false
                        cursorShape: Qt.PointingHandCursor
                        onClicked: overlay.showChange(modelData.rev)
                    }
                    UiTipArea { text: qsTranslate("Application", "Show it in the editor"); hoverSource: showMouse }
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
