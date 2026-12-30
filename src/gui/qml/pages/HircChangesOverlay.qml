import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiDialogFrame {
    id: overlay

    cardWidth: 1040

    property var rows: []
    property alias searchText: changesFrame.searchText
    readonly property int typeColumnWidth: {
        var widest = 0
        for (var i = 0; i < rows.length; i++)
            widest = Math.max(widest, kindMetrics.advanceWidth(rows[i].kind))
        return Math.max(96, Math.ceil(widest) + 20)
    }
    readonly property int targetColumnWidth: 220
    readonly property int statusColumnWidth: 92
    readonly property int actionsColumnWidth: 62
    readonly property int changeColumnWidth: availableWidth - changesFrame.rowPadding * 2 - typeColumnWidth - targetColumnWidth - statusColumnWidth - actionsColumnWidth - changesFrame.columnGap * 4
    // The rows that bring an audio play it, and the others keep the button's room, so the changes stay in a column.
    readonly property int playButtonRoom: rows.some(function(row) { return row.wem_path !== "" }) ? 36 : 0
    readonly property var shownRows: rows.filter(matches)
    signal showRequested(string tab)

    function refresh() {
        rows = hircEditorBackend.changeRows()
    }

    function matches(row) {
        return changesFrame.matches(row.kind + " " + row.target + " " + row.sub + " " + row.lines.join(" "))
    }

    function showChange(rev) {
        var tab = hircEditorBackend.showChange(rev)
        if (tab === "")
            return
        close()
        showRequested(tab)
    }

    onAboutToShow: {
        searchText = ""
        refresh()
    }
    onClosed: if (audioBrowserBackend.playingSound !== "") audioBrowserBackend.stop()

    Connections {
        target: hircEditorBackend
        function onDraftChanged() { if (overlay.visible) overlay.refresh() }
    }

    FontMetrics {
        id: kindMetrics
        font.family: Theme.fontFamily
        font.pixelSize: 12
    }

    UiChangesFrame {
        id: changesFrame
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: 10
        countText: overlay.rows.length === 1 ? qsTranslate("Application", "1 change") : qsTranslate("Application", "%1 changes").arg(overlay.rows.length)
        searchPlaceholder: qsTranslate("Application", "Search by target, ID or change")
        columns: [
            { label: qsTranslate("Application", "Type"), columnWidth: overlay.typeColumnWidth, centered: true },
            { label: qsTranslate("Application", "Target"), columnWidth: overlay.targetColumnWidth },
            { label: qsTranslate("Application", "Change"), columnWidth: overlay.changeColumnWidth, leftPadding: overlay.playButtonRoom },
            { label: qsTranslate("Application", "Status"), columnWidth: overlay.statusColumnWidth, centered: true },
            { label: qsTranslate("Application", "Actions"), columnWidth: overlay.actionsColumnWidth, centered: true }
        ]
        changesCount: overlay.rows.length
        inGameCount: overlay.rows.filter(function(row) { return row.in_game }).length
        changesInGame: hircEditorBackend.changesInGame
        applyButton.enabled: overlay.rows.length > 0
        onCloseRequested: overlay.close()
        onApplyRequested: hircEditorBackend.applyChanges()
        onRemoveRequested: hircEditorBackend.removeChangesFromGame()

        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: Math.min(contentHeight, 420)
            clip: true
            spacing: 2
            model: overlay.shownRows
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                width: ListView.view.width
                height: Math.max(46, changeLines.implicitHeight + 14)
                radius: 6
                color: rowHover.hovered ? Theme.windowHover : Theme.window
                HoverHandler { id: rowHover }
                Behavior on color { ColorAnimation { duration: 80 } }

                Row {
                    x: changesFrame.rowPadding
                    height: parent.height
                    spacing: changesFrame.columnGap

                    UiPill {
                        width: overlay.typeColumnWidth
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.kind
                        accented: modelData.cls === "add"
                    }

                    Column {
                        width: overlay.targetColumnWidth
                        anchors.verticalCenter: parent.verticalCenter
                        Text {
                            width: parent.width
                            text: modelData.target
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            elide: Text.ElideRight
                        }
                        Text {
                            width: parent.width
                            text: modelData.sub
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                    }

                    Item {
                        width: overlay.changeColumnWidth
                        height: parent.height
                        UiPlayButton {
                            sound: modelData.wem_path
                            playTip: qsTranslate("Application", "Play the replacement")
                            primary: true
                            visible: modelData.wem_path !== ""
                            anchors.verticalCenter: parent.verticalCenter
                            onPlayRequested: {
                                hircEditorBackend.stopPlayback()
                                audioBrowserBackend.playReplacementAudio(modelData.wem_path)
                            }
                        }
                        Column {
                            id: changeLines
                            x: overlay.playButtonRoom
                            width: parent.width - x
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Repeater {
                                model: modelData.lines
                                Text {
                                    width: parent.width
                                    text: modelData
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: Theme.fontSizeSmall
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }
                    }

                    Item {
                        width: overlay.statusColumnWidth
                        height: parent.height
                        UiPill {
                            anchors.centerIn: parent
                            width: 84
                            text: modelData.in_game ? qsTranslate("Application", "In game") : qsTranslate("Application", "Staged")
                            accented: modelData.in_game
                        }
                    }

                    Item {
                        width: overlay.actionsColumnWidth
                        height: parent.height
                        Row {
                            anchors.centerIn: parent
                            spacing: 6
                            // A change with no page of its own keeps the button's room, so the Revert buttons stay in a column.
                            Item {
                                width: 28
                                height: 28
                                UiIconButton {
                                    visible: modelData.can_show === true
                                    compact: true
                                    allowDuringWrite: true
                                    icon: "reveal"
                                    tip: qsTranslate("Application", "Show it in the editor")
                                    onClicked: overlay.showChange(modelData.rev)
                                }
                            }
                            UiIconButton {
                                compact: true
                                icon: "remove"
                                tip: qsTranslate("Application", "Revert")
                                onClicked: hircEditorBackend.revertChange(modelData.rev)
                            }
                        }
                    }
                }
            }
        }

        Text {
            visible: overlay.shownRows.length === 0
            Layout.fillWidth: true
            Layout.margins: 18
            horizontalAlignment: Text.AlignHCenter
            text: {
                if (overlay.rows.length > 0)
                    return qsTranslate("Application", "No change matches.")
                if (hircEditorBackend.changesInGame)
                    return qsTranslate("Application", "The changes you applied are still in the game.")
                return qsTranslate("Application", "No staged changes yet. Edit a group, a cue or a track and it shows up here.")
            }
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeNormal
            wrapMode: Text.WordWrap
        }
    }
}
