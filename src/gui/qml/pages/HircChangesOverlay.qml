import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiDialogFrame {
    id: overlay

    cardWidth: 1040

    property var rows: []
    property string searchText: ""
    readonly property int rowPadding: 14
    readonly property int columnGap: 10
    readonly property int typeColumnWidth: {
        var widest = 0
        for (var i = 0; i < rows.length; i++)
            widest = Math.max(widest, kindMetrics.advanceWidth(rows[i].kind))
        return Math.max(96, Math.ceil(widest) + 20)
    }
    readonly property int targetColumnWidth: 220
    readonly property int statusColumnWidth: 92
    readonly property int actionsColumnWidth: 62
    readonly property int changeColumnWidth: availableWidth - rowPadding * 2 - typeColumnWidth - targetColumnWidth - statusColumnWidth - actionsColumnWidth - columnGap * 4
    // The rows that bring an audio play it, and the others keep the button's room, so the changes stay in a column.
    readonly property int playButtonRoom: rows.some(function(row) { return row.wem_path !== "" }) ? 36 : 0
    readonly property var shownRows: rows.filter(matches)
    readonly property int inGameCount: rows.filter(function(row) { return row.in_game }).length
    signal showRequested(string tab)

    function refresh() {
        rows = hircEditorBackend.changeRows()
    }

    function matches(row) {
        var query = searchText.trim().toLowerCase()
        if (query === "")
            return true
        var haystack = (row.kind + " " + row.target + " " + row.sub + " " + row.lines.join(" ")).toLowerCase()
        return haystack.indexOf(query) !== -1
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

    RowLayout {
        Layout.fillWidth: true
        Layout.preferredHeight: 30
        spacing: 8

        Text {
            text: qsTranslate("Application", "Current Changes")
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeNormal
            font.bold: true
        }
        Text {
            text: overlay.rows.length === 1 ? qsTranslate("Application", "1 change") : qsTranslate("Application", "%1 changes").arg(overlay.rows.length)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeNormal
        }
        Item { Layout.fillWidth: true }
        UiTextBox {
            id: changesSearch
            visible: overlay.rows.length > 6 || overlay.searchText !== ""
            Layout.preferredWidth: 280
            boxHeight: 30
            allowDuringWrite: true
            placeholder: qsTranslate("Application", "Search by target, ID or change")
            value: overlay.searchText
            onCommitted: function(text) { overlay.searchText = text }
            Connections {
                target: changesSearch.input
                function onTextEdited() { overlay.searchText = changesSearch.text }
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 32
        color: Theme.window
        radius: 6

        Row {
            x: overlay.rowPadding
            height: parent.height
            spacing: overlay.columnGap

            Repeater {
                model: [
                    { label: qsTranslate("Application", "Type"), columnWidth: overlay.typeColumnWidth, centered: true },
                    { label: qsTranslate("Application", "Target"), columnWidth: overlay.targetColumnWidth, centered: false },
                    { label: qsTranslate("Application", "Change"), columnWidth: overlay.changeColumnWidth, centered: false },
                    { label: qsTranslate("Application", "Status"), columnWidth: overlay.statusColumnWidth, centered: true },
                    { label: qsTranslate("Application", "Actions"), columnWidth: overlay.actionsColumnWidth, centered: true }
                ]
                Text {
                    width: modelData.columnWidth
                    height: parent.height
                    text: modelData.label
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.bold: true
                    verticalAlignment: Text.AlignVCenter
                    horizontalAlignment: modelData.centered ? Text.AlignHCenter : Text.AlignLeft
                    elide: Text.ElideRight
                }
            }
        }
    }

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
                x: overlay.rowPadding
                height: parent.height
                spacing: overlay.columnGap

                Item {
                    width: overlay.typeColumnWidth
                    height: parent.height
                    Rectangle {
                        anchors.centerIn: parent
                        width: overlay.typeColumnWidth
                        height: 28
                        radius: height / 2
                        color: modelData.cls === "add" ? Theme.accentWash : Theme.inset
                        Text {
                            anchors.centerIn: parent
                            text: modelData.kind
                            color: modelData.cls === "add" ? Theme.textAccent : Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
                    }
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
                    UiIconButton {
                        readonly property bool playing: audioBrowserBackend.playingSound === modelData.wem_path
                        visible: modelData.wem_path !== ""
                        compact: true
                        primary: true
                        allowDuringWrite: true
                        icon: playing ? "stop" : "play"
                        tip: playing ? qsTranslate("Application", "Stop") : qsTranslate("Application", "Play the replacement")
                        anchors.verticalCenter: parent.verticalCenter
                        onClicked: {
                            if (playing) {
                                audioBrowserBackend.stop()
                                return
                            }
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
                    Rectangle {
                        anchors.centerIn: parent
                        width: 84
                        height: 28
                        radius: height / 2
                        color: modelData.in_game ? Theme.accentWash : Theme.inset
                        Text {
                            anchors.centerIn: parent
                            text: modelData.in_game ? qsTranslate("Application", "In game") : qsTranslate("Application", "Staged")
                            color: modelData.in_game ? Theme.textAccent : Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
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

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            visible: overlay.rows.length > 0
            text: {
                var staged = overlay.rows.length - overlay.inGameCount
                var inGameText = overlay.inGameCount === 1 ? qsTranslate("Application", "1 in game") : qsTranslate("Application", "%1 in game").arg(overlay.inGameCount)
                var stagedText = staged === 1 ? qsTranslate("Application", "1 staged") : qsTranslate("Application", "%1 staged").arg(staged)
                return inGameText + " · " + stagedText
            }
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
        }
        Item { Layout.fillWidth: true }
        UiButton {
            text: qsTranslate("Application", "Remove from Game")
            visible: hircEditorBackend.changesInGame
            buttonColor: Theme.accentDisabled
            hoverColor: Theme.accentDisabledHover
            pressedColor: Theme.accentDisabledPressed
            textColor: Theme.text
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
        UiButton {
            allowDuringWrite: true
            text: qsTranslate("Application", "Close")
            onClicked: overlay.close()
        }
    }
}
