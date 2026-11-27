import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Window 2.15
import "../app"
import "../components"

// The HIRC Editor: the music list beside the open playlist, switch or segment, with the Browser-style bottom row.
// The page reads and edits everything through hircEditorBackend, and the toasts and menus live here.
Item {
    id: page
    objectName: "hircEditorPage"
    clip: true

    property string view: "groups"
    property real viewportWidth: Window.window ? Window.window.width : width
    readonly property bool narrow: viewportWidth <= 1240
    readonly property var playlist: hircEditorBackend.playlist
    readonly property var segment: hircEditorBackend.segment
    readonly property var openPage: hircEditorBackend.page
    readonly property string pageKind: openPage && openPage.kind ? openPage.kind : ""
    readonly property var tabsByKind: ({ "playlist": ["groups", "timeline", "properties"], "switch": ["paths", "trans", "states", "properties"],
                                         "segment": ["timeline", "properties"] })

    // A page of another kind opens on its first tab, unless the tab shown is one it has too.
    onPageKindChanged: {
        var tabs = tabsByKind[pageKind] || []
        if (tabs.indexOf(view) < 0 && tabs.length > 0)
            view = tabs[0]
    }

    function tabText(key) {
        if (key === "groups")
            return qsTranslate("Application", "Sequence groups")
        // A playlist can hold several segments, so its tab names the open one, by its id when it has no audio to be named after.
        // A segment's own page already names it in its title.
        if (key === "timeline") {
            if (page.pageKind !== "playlist" || !page.segment || !page.segment.label)
                return qsTranslate("Application", "Segment timeline")
            return qsTranslate("Application", "Segment timeline") + " · " + (page.segment.label_is_id ? String(page.segment.id) : page.segment.label)
        }
        if (key === "paths")
            return qsTranslate("Application", "Paths")
        if (key === "trans")
            return qsTranslate("Application", "Transitions")
        if (key === "states")
            return qsTranslate("Application", "States & triggers")
        return qsTranslate("Application", "Properties")
    }

    function showTimelineAt(segmentId, ms) {
        hircEditorBackend.openSegment(segmentId)
        view = "timeline"
        timelineView.showAt(ms)
    }

    function toast(text) {
        toastText.text = text
        toastBox.visible = true
        toastTimer.restart()
    }

    function openMenu(anchor, entries, handler) {
        popupMenu.handler = handler
        popupMenu.entries = entries
        popupMenu.openUnder(anchor)
    }

    Connections {
        target: hircEditorBackend
        function onToastRequested(text) { page.toast(text) }
    }

    Rectangle {
        id: outerFrame
        anchors.fill: parent
        anchors.margins: 15
        radius: 36
        color: Theme.backgroundColor

        Rectangle {
            id: innerFrame
            anchors.fill: parent
            anchors.margins: 15
            radius: 36
            color: Theme.surfaceColor

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 31
                    radius: height / 2
                    color: Theme.cardBackground

                    Row {
                        anchors.fill: parent
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        spacing: 8

                        UiSvgIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 14
                            height: 14
                            name: "search"
                            color: Theme.textPrimary
                        }
                        UiTextInput {
                            id: searchInput
                            objectName: "musicSearch"
                            width: parent.width - 22
                            height: parent.height
                            verticalAlignment: TextInput.AlignVCenter
                            color: Theme.textPrimary
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                            selectByMouse: true
                            allowDuringWrite: true
                            clip: true
                            onTextEdited: searchDelay.restart()

                            // The list rebuilds once typing pauses, not at every key.
                            Timer {
                                id: searchDelay
                                interval: 150
                                onTriggered: hircEditorBackend.setQuery(searchInput.text)
                            }

                            Text {
                                anchors.fill: parent
                                verticalAlignment: Text.AlignVCenter
                                text: qsTranslate("Application", "Search music by name, switch, playlist, segment or WEM id")
                                visible: searchInput.text === ""
                                color: "#d9d9d9"
                                font.family: Theme.fontFamily
                                font.pixelSize: 14
                                elide: Text.ElideRight
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 12

                    HircMusicList {
                        id: musicList
                        Layout.preferredWidth: Math.max(210, Math.min(300, page.viewportWidth * 0.18))
                        Layout.fillHeight: true
                        onRequestSearchReset: searchInput.text = ""
                    }

                    ColumnLayout {
                        id: editor
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 8
                        visible: page.pageKind !== ""

                        HircEditorHeader {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 26
                            narrow: page.narrow
                            onReveal: function(kind) { hircEditorBackend.reveal(kind) }
                            onSiblingsMenu: function(anchor) {
                                // The menu opens beside the switch's step and its count, so it needs no head of its own.
                                var entries = []
                                for (var i = 0; i < page.playlist.siblings.length; i++) {
                                    var sibling = page.playlist.siblings[i]
                                    entries.push({ label: sibling.label + (sibling.open ? qsTranslate("Application", " (open)") : ""), action: String(sibling.id), disabled: sibling.open })
                                }
                                page.openMenu(anchor, entries, function(action) { hircEditorBackend.selectPlaylist(page.playlist.key, Number(action)) })
                            }
                        }

                        UiPillTabs {
                            id: pageTabs
                            Layout.alignment: Qt.AlignLeft
                            fontSize: 13
                            tabPadding: 16
                            tabHeight: 26
                            current: page.view
                            items: (page.tabsByKind[page.pageKind] || []).map(function(key) { return { key: key, text: page.tabText(key) } })
                            onPicked: function(key) { page.view = key }
                        }

                        StackLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            currentIndex: page.view === "groups" ? 0 : page.view === "timeline" ? 1 : page.view === "properties" ? 3 : 2

                            HircGroupsView {
                                id: groupsView
                                narrow: page.narrow
                                viewportWidth: page.viewportWidth
                                onShowCheck: function(segmentId, ms) { page.showTimelineAt(segmentId, ms) }
                                onOpenMenu: function(anchor, entries, handler) { page.openMenu(anchor, entries, handler) }
                            }
                            HircTimelineView {
                                id: timelineView
                                narrow: page.narrow
                                active: page.view === "timeline"
                            }
                            HircSwitchView {
                                pane: page.view === "trans" || page.view === "states" ? page.view : "paths"
                            }
                            HircPropertiesView {}
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        visible: !editor.visible
                        Text {
                            anchors.centerIn: parent
                            // While the scan runs the music list tells how far it got, so the middle stays quiet.
                            text: hircEditorBackend.scanning ? "" : qsTranslate("Application", "Pick a switch, a playlist or a segment in the music list.")
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 14
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 31
                    spacing: 8

                    UiButton {
                        text: qsTranslate("Application", "Import %1 for Editing").replace("%1", modFileExt)
                        onClicked: hircEditorBackend.changesCount > 0 ? importOverlay.open() : hircEditorBackend.importModForEditing()
                    }
                    UiButton {
                        allowDuringWrite: true
                        text: hircEditorBackend.changesCount > 0 ? qsTranslate("Application", "Show Changes (%1)").arg(hircEditorBackend.changesCount) : qsTranslate("Application", "Show Changes")
                        onClicked: changesOverlay.open()
                    }
                    UiButton {
                        text: qsTranslate("Application", "Export as Mod Package")
                        onClicked: {
                            if (hircEditorBackend.changesCount === 0) {
                                page.toast(qsTranslate("Application", "Nothing staged to export."))
                                return
                            }
                            exportOverlay.open()
                        }
                    }
                    UiButton {
                        text: qsTranslate("Application", "Reset All Changes")
                        buttonColor: Theme.disabledAccent
                        textColor: Theme.textPrimary
                        onClicked: {
                            if (hircEditorBackend.changesCount === 0) {
                                page.toast(qsTranslate("Application", "Nothing to reset."))
                                return
                            }
                            resetOverlay.open()
                        }
                    }
                    Text {
                        id: statusLine
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        horizontalAlignment: Text.AlignRight
                        text: hircEditorBackend.statusText
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                        elide: Text.ElideRight
                        // A narrow window cuts the status short; the whole of it shows on hover.
                        UiTipArea { text: statusLine.truncated ? statusLine.text : "" }
                    }
                }
            }
        }
    }

    UiPopupMenu {
        id: popupMenu
        property var handler: null
        onChosen: function(action) { if (handler) handler(action) }
    }

    HircChangesOverlay {
        id: changesOverlay
        onShowRequested: function(tab) { page.view = tab }
    }
    HircExportOverlay { id: exportOverlay }
    HircResetOverlay { id: resetOverlay }
    HircImportOverlay { id: importOverlay }
    HircAddWemOverlay { id: addWemOverlay }
    HircSourcePicker {
        id: sourcePicker
        onAddWemRequested: function(target) { addWemOverlay.openFor(target) }
    }

    Rectangle {
        id: toastBox
        visible: false
        z: 60
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 18
        width: Math.min(toastText.implicitWidth + 32, parent.width - 32)
        height: 36
        radius: 18
        color: Theme.raisedColorLight
        border.color: Theme.lineColorLight
        border.width: 1
        Text {
            id: toastText
            anchors.centerIn: parent
            width: parent.width - 32
            horizontalAlignment: Text.AlignHCenter
            color: Theme.textPrimary
            font.family: Theme.fontFamily
            font.pixelSize: 13
            elide: Text.ElideRight
        }
        Timer {
            id: toastTimer
            interval: 2600
            onTriggered: toastBox.visible = false
        }
    }
}
