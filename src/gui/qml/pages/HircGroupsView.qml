import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The playlist's sequence groups next to its transition rules and timing checks, both at full height.
RowLayout {
    id: view

    property bool narrow: false
    property real viewportWidth: 1440
    property string pane: "trans"
    property var advancedOpen: ({})
    readonly property var playlist: hircEditorBackend.playlist
    readonly property var options: hircEditorBackend.options
    readonly property string playlistId: String(playlist.id)
    property int dragItemId: 0
    property int dropTargetId: 0
    property string dropPosition: ""
    // The first line of a timing check is as tall as its Show button, so the icon, the title and the button share one centre.
    readonly property real checkLineHeight: 26
    // Every row keeps room for the longest "was" note of the tree, so the loop steppers and the menus stay in columns.
    readonly property real wasWidth: (playlist.tree_rows || []).reduce(function(widest, row) { return Math.max(widest, row.was ? Math.ceil(wasMetrics.advanceWidth(row.was)) : 0) }, 0)
    signal showCheck(var segmentId, real ms)
    signal openMenu(Item anchor, var entries, var handler)

    // Another playlist shows its tree and its pane from the top, and the two tabs of the pane do not share a place.
    onPlaylistIdChanged: {
        treeScroll.contentY = 0
        paneScroll.contentY = 0
    }
    onPaneChanged: paneScroll.contentY = 0

    // A wide tree keeps a row of a random group with its "was" note on one line; a narrow one gives its rows two lines.
    function treeWidth() {
        var width = viewportWidth
        return narrow ? Math.max(320, Math.min(380, width * 0.32)) : Math.max(440, Math.min(560, width * 0.35))
    }

    FontMetrics {
        id: wasMetrics
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }

    function setAdvancedOpen(key, open) {
        advancedOpen = Object.assign({}, advancedOpen, { [key]: open })
    }

    function insideDragged(rowIndex) {
        // Rows are in depth-first order, so the dragged item's own subtree is the run of deeper rows right after it.
        var rows = playlist.tree_rows || []
        var start = -1
        for (var i = 0; i < rows.length; i++) {
            if (rows[i].id === dragItemId)
                start = i
        }
        if (start < 0 || rowIndex <= start)
            return false
        for (var j = start + 1; j <= rowIndex; j++) {
            if (rows[j].depth <= rows[start].depth)
                return false
        }
        return true
    }

    function finishDrag() {
        var itemId = dragItemId, targetId = dropTargetId, position = dropPosition
        dragItemId = 0
        dropTargetId = 0
        dropPosition = ""
        // The move rebuilds every row, so it runs once the released row has finished with its own event.
        if (targetId !== 0)
            Qt.callLater(function() { hircEditorBackend.moveItem(itemId, targetId, position) })
    }

    function dragTo(sceneY) {
        dropTargetId = 0
        dropPosition = ""
        for (var i = 0; i < treeRows.count; i++) {
            var row = treeRows.itemAt(i)
            if (!row)
                continue
            var top = row.mapToItem(null, 0, 0).y
            if (sceneY >= top && sceneY < top + row.height) {
                var rowItem = row.item
                if (rowItem.id === dragItemId || insideDragged(i))
                    return
                var fraction = (sceneY - top) / row.height
                // The middle of a group's row drops the item inside the group, and the root group takes it only that way.
                if (rowItem.kind === "g" && (rowItem.is_root || (fraction > 0.25 && fraction < 0.75)))
                    dropPosition = "into"
                else
                    dropPosition = fraction < 0.5 ? "before" : "after"
                dropTargetId = rowItem.id
                return
            }
        }
    }

    spacing: 10

    Rectangle {
        Layout.preferredWidth: view.treeWidth()
        Layout.fillHeight: true
        radius: 20
        color: Theme.surfaceDark

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 10
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            spacing: 6

            // As tall as the tabs of the panel beside it, so the tree and the first card start at the same height.
            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: paneTabs.height
                Text {
                    Layout.fillWidth: true
                    text: qsTranslate("Application", "SEQUENCE GROUPS")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    font.letterSpacing: 1
                }
                UiSmallButton {
                    id: addSegmentButton
                    text: qsTranslate("Application", "+ Segment")
                    onClicked: segmentPicker.openFor(addSegmentButton)
                }
                UiSmallButton {
                    text: qsTranslate("Application", "+ Group")
                    onClicked: hircEditorBackend.addGroupItem()
                }
            }

            Flickable {
                id: treeScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: treeColumn.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                ColumnLayout {
                    id: treeColumn
                    width: treeScroll.width
                    spacing: 3

                    Repeater {
                        id: treeRows
                        model: view.playlist.tree_rows || []

                        HircTreeRow {
                            Layout.fillWidth: true
                            item: modelData
                            wasWidth: view.wasWidth
                            stacked: view.narrow
                            rsOptions: view.options.rs
                            dropSide: view.dropTargetId === modelData.id ? view.dropPosition : ""
                            playing: hircEditorBackend.playing && hircEditorBackend.playItemId === modelData.id
                            onPicked: hircEditorBackend.selectItem(modelData.id)
                            onMenuRequested: function(anchor) {
                                var itemId = modelData.id
                                view.openMenu(anchor, hircEditorBackend.treeMenu(itemId), function(action) { hircEditorBackend.treeAction(itemId, action) })
                            }
                            onGripPressed: function(sceneY) { view.dragItemId = modelData.id; view.dropTargetId = 0 }
                            onGripMoved: function(sceneY) { view.dragTo(sceneY) }
                            onGripReleased: view.finishDrag()
                        }
                    }

                    UiDisclosure {
                        Layout.fillWidth: true
                        Layout.topMargin: 6
                        open: view.advancedOpen["item"] === true
                        note: view.playlist.item ? qsTranslate("Application", "raw fields of %1 %2").arg(view.playlist.item.is_group ? qsTranslate("Application", "group") : qsTranslate("Application", "item")).arg(String(view.playlist.item.id)) : ""
                        onToggled: function(open) { view.setAdvancedOpen("item", open) }

                        UiFieldGrid {
                            Layout.fillWidth: true
                            minCell: 140
                            UiFieldCell {
                                Layout.fillWidth: true; label: qsTranslate("Application", "Loop min")
                                UiTextBox { width: parent.width; numeric: true; value: String(view.playlist.item ? view.playlist.item.loop_min : 0); onCommitted: function(text) { hircEditorBackend.setItemField("loop_min", text) } }
                            }
                            UiFieldCell {
                                Layout.fillWidth: true; label: qsTranslate("Application", "Loop max")
                                UiTextBox { width: parent.width; numeric: true; value: String(view.playlist.item ? view.playlist.item.loop_max : 0); onCommitted: function(text) { hircEditorBackend.setItemField("loop_max", text) } }
                            }
                            UiFieldCell {
                                Layout.fillWidth: true; label: qsTranslate("Application", "Weight")
                                UiTextBox { width: parent.width; numeric: true; value: String(view.playlist.item ? view.playlist.item.weight : 0); onCommitted: function(text) { hircEditorBackend.setItemField("weight", text) } }
                            }
                            UiFieldCell {
                                Layout.fillWidth: true
                                UiCheckLabel { text: qsTranslate("Application", "Use weight"); checked: view.playlist.item ? view.playlist.item.use_weight === true : false; onToggledByUser: function(on) { hircEditorBackend.setItemField("use_weight", on) } }
                            }
                        }
                    }
                }
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        radius: 20
        color: Theme.surfaceDark

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 10
            anchors.leftMargin: 12
            anchors.rightMargin: 12
            spacing: 6

            UiPillTabs {
                id: paneTabs
                current: view.pane
                items: [
                    { key: "trans", text: qsTranslate("Application", "Transitions"), count: (view.playlist.rules || []).length },
                    { key: "checks", text: qsTranslate("Application", "Timing checks"), count: (view.playlist.checks || []).length, warn: view.playlist.checks_warn > 0,
                      tip: qsTranslate("Application", "The checks follow what XXAR does to a segment when you replace its audio, and the transition rules of this playlist on the transitions it can actually make.") }
                ]
                onPicked: function(key) { view.pane = key }
            }

            Flickable {
                id: paneScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: paneColumn.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                ColumnLayout {
                    id: paneColumn
                    width: paneScroll.width
                    spacing: 8

                    Repeater {
                        model: view.pane === "trans" ? (view.playlist.rules || []) : []
                        HircRuleCard {
                            Layout.fillWidth: true
                            rule: modelData
                            playlistView: view.playlist
                            advancedOpen: view.advancedOpen["rule-" + view.playlist.id + "-" + modelData.id] === true
                            onAdvancedToggled: function(open) { view.setAdvancedOpen("rule-" + view.playlist.id + "-" + modelData.id, open) }
                        }
                    }

                    UiSmallButton {
                        visible: view.pane === "trans"
                        text: qsTranslate("Application", "+ Rule from the open segment")
                        onClicked: hircEditorBackend.addRule()
                    }

                    Repeater {
                        model: view.pane === "checks" ? (view.playlist.checks || []) : []

                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: checkRow.implicitHeight + 16
                            radius: 10
                            color: Theme.raisedColor

                            RowLayout {
                                id: checkRow
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 8
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 10

                                Rectangle {
                                    Layout.alignment: Qt.AlignTop
                                    Layout.topMargin: (view.checkLineHeight - 20) / 2
                                    Layout.preferredWidth: 20
                                    Layout.preferredHeight: 20
                                    radius: 6
                                    color: modelData.sev === "warn" ? Qt.rgba(1, 0.82, 0.4, 0.16) : Theme.accentWash
                                    Text {
                                        anchors.centerIn: parent
                                        text: modelData.sev === "warn" ? "!" : "i"
                                        color: modelData.sev === "warn" ? Theme.warningAccent : Theme.primaryAccent
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 11
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 1
                                    Text {
                                        Layout.fillWidth: true
                                        topPadding: (view.checkLineHeight - checkTitleMetrics.height) / 2
                                        text: modelData.title
                                        color: Theme.textPrimary
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 12
                                        wrapMode: Text.WordWrap
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.detail
                                        color: Theme.textMuted
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 12
                                        lineHeight: 1.3
                                        wrapMode: Text.WordWrap
                                    }
                                    Text {
                                        visible: modelData.seg_id !== 0
                                        Layout.topMargin: 2
                                        text: modelData.seg_label
                                        color: Theme.textFaint
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 11
                                    }
                                }
                                UiSmallButton {
                                    visible: modelData.seg_id !== 0
                                    Layout.alignment: Qt.AlignTop
                                    text: qsTranslate("Application", "Show")
                                    allowDuringWrite: true
                                    onClicked: view.showCheck(modelData.seg_id, modelData.at)
                                }
                            }
                        }
                    }

                    FontMetrics {
                        id: checkTitleMetrics
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                    }

                    Text {
                        visible: view.pane === "checks" && (view.playlist.checks || []).length === 0
                        Layout.margins: 10
                        text: qsTranslate("Application", "No timing issues found in this playlist.")
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                    }
                }
            }
        }
    }

    UiSearchPicker {
        id: segmentPicker
        title: qsTranslate("Application", "Add a segment of this bank")
        placeholder: qsTranslate("Application", "Segment id or name")
        // Only this bank's segments can join the playlist, so a typed id that matches none of them is not offered.
        emptyText: qsTranslate("Application", "No segment of this bank matches.")
        rowsFor: function(query) {
            var rows = []
            var segments = view.playlist.all_segments || []
            var needle = query.trim().toLowerCase()
            for (var i = 0; i < segments.length && rows.length < 400; i++) {
                if (!needle || segments[i].label.toLowerCase().indexOf(needle) >= 0)
                    rows.push({ kind: "item", id: segments[i].id, name: segments[i].name, where: "" })
            }
            return rows
        }
        onPicked: function(row) { hircEditorBackend.addSegmentItem(row.id) }
    }
}
