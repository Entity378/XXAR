import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

ColumnLayout {
    id: fieldTable

    property var entry: ({})
    readonly property var columns: entry.columns || []
    readonly property var rows: entry.rows || []
    readonly property int rowHeight: 30
    readonly property int rowStep: rowHeight + spacing
    readonly property Item scroller: {
        for (var item = fieldTable.parent; item; item = item.parent) {
            if (item.flickableDirection !== undefined)
                return item
        }
        return null
    }
    property int windowFirst: 0
    property int windowEnd: 0
    // Counts the publishes of the table, so a box can tell whether the table changed while it was being typed in.
    // An entry read twice can be two objects, since it comes from Python as a map, so the count stands in for comparing them.
    property int entryVersion: 0
    readonly property int flexibleMinimum: 150
    readonly property real fixedTotal: columns.reduce(function(total, column) { return total + (column.width > 0 ? column.width : 0) }, 0)
    readonly property int flexibleCount: columns.filter(function(column) { return !(column.width > 0) }).length
    readonly property bool anyLink: rows.some(function(row) { return !!row.link })
    readonly property real actionsWidth: (anyLink ? 24 : 0) + (anyLink && entry.remove === true ? 4 : 0) + (entry.remove === true ? 24 : 0)
    readonly property real gripWidth: entry.move === true ? 14 : 0
    readonly property real fixedScale: {
        var items = columns.length + (gripWidth > 0 ? 1 : 0) + (actionsWidth > 0 ? 1 : 0)
        var room = width - 8 - gripWidth - actionsWidth - 8 * (items - 1) - flexibleCount * flexibleMinimum
        return fixedTotal > 0 ? Math.max(0.4, Math.min(1, room / fixedTotal)) : 1
    }
    property int dragRow: -1
    property int dropRow: -1
    property string dropSide: ""

    function cellWidth(column) {
        return column.width > 0 ? Math.floor(column.width * fixedScale) : 0
    }

    function landing(row, side) {
        var place = side === "before" ? row : row + 1
        return place > dragRow ? place - 1 : place
    }

    // The row under the pointer comes from its height, since a row out of the window has no item to ask.
    function dragTo(sceneY) {
        dropRow = -1
        dropSide = ""
        var y = rowsArea.mapFromItem(null, 0, sceneY).y
        var row = Math.floor(y / rowStep)
        if (row < 0 || row >= rows.length || y - row * rowStep >= rowHeight)
            return
        var side = (y - row * rowStep) / rowHeight < 0.5 ? "before" : "after"
        if (landing(row, side) !== dragRow) {
            dropRow = row
            dropSide = side
        }
    }

    function finishDrag() {
        var target = entry.target, row = dragRow, delta = dropRow >= 0 ? landing(dropRow, dropSide) - dragRow : 0
        dragRow = -1
        dropRow = -1
        dropSide = ""
        // The move publishes the rows again, so it runs once the released row has finished with its own event.
        if (delta !== 0)
            Qt.callLater(function() { hircEditorBackend.moveRow(target, row, delta) })
    }

    function updateWindow() {
        if (scroller === null) {
            windowFirst = 0
            windowEnd = rows.length
        } else {
            var margin = scroller.height / 2
            var viewTop = rowsArea.mapFromItem(scroller.contentItem, 0, scroller.contentY).y
            windowFirst = Math.max(0, Math.floor((viewTop - margin) / rowStep))
            windowEnd = Math.min(rows.length, Math.ceil((viewTop + scroller.height + margin) / rowStep))
        }
        // A row that left the window goes and one that came into it is made; the others stay, and a new publish only gives them new values.
        while (madeRows.count > 0 && madeRows.get(0).row < windowFirst)
            madeRows.remove(0)
        while (madeRows.count > 0 && madeRows.get(madeRows.count - 1).row >= windowEnd)
            madeRows.remove(madeRows.count - 1)
        if (madeRows.count === 0) {
            for (var row = windowFirst; row < windowEnd; row++)
                madeRows.append({ row: row })
            return
        }
        for (var above = madeRows.get(0).row - 1; above >= windowFirst; above--)
            madeRows.insert(0, { row: above })
        for (var below = madeRows.get(madeRows.count - 1).row + 1; below < windowEnd; below++)
            madeRows.append({ row: below })
    }

    onEntryChanged: entryVersion++
    onRowsChanged: updateWindow()
    onScrollerChanged: updateWindow()
    onYChanged: updateWindow()
    Component.onCompleted: updateWindow()

    Connections {
        target: fieldTable.scroller
        function onContentYChanged() { fieldTable.updateWindow() }
        function onHeightChanged() { fieldTable.updateWindow() }
        function onContentHeightChanged() { fieldTable.updateWindow() }
    }

    ListModel { id: madeRows }

    spacing: 4

    Text {
        Layout.fillWidth: true
        visible: (fieldTable.entry.title || "") !== ""
        text: fieldTable.entry.title || ""
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: 13
        elide: Text.ElideRight
    }
    RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: 8
        visible: fieldTable.rows.length > 0
        spacing: 8
        Item { visible: fieldTable.gripWidth > 0; Layout.preferredWidth: fieldTable.gripWidth }
        Repeater {
            model: fieldTable.columns.length
            Text {
                readonly property var column: fieldTable.columns[index] || ({})
                Layout.fillWidth: fieldTable.cellWidth(column) === 0
                Layout.preferredWidth: fieldTable.cellWidth(column) || 80
                text: column.label || ""
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: 11
                elide: Text.ElideRight
            }
        }
        Item { visible: fieldTable.actionsWidth > 0; Layout.preferredWidth: fieldTable.actionsWidth }
    }

    Item {
        id: rowsArea
        Layout.fillWidth: true
        Layout.preferredHeight: fieldTable.rows.length * fieldTable.rowStep - fieldTable.spacing
        visible: fieldTable.rows.length > 0
        onYChanged: fieldTable.updateWindow()

        Repeater {
            model: madeRows

            Rectangle {
                id: tableRow
                readonly property int rowIndex: model.row
                readonly property var rowData: fieldTable.rows[rowIndex] || ({ cells: {} })
                y: rowIndex * fieldTable.rowStep
                width: rowsArea.width
                height: fieldTable.rowHeight
                radius: 6
                color: rowMouse.containsMouse ? Theme.editorRowHover : "transparent"

                Rectangle {
                    visible: tableRow.rowData.edited === true
                    width: 3
                    height: parent.height - 6
                    anchors.verticalCenter: parent.verticalCenter
                    radius: 1.5
                    color: Theme.accent
                }
                Rectangle {
                    visible: fieldTable.dropRow === tableRow.rowIndex
                    anchors.left: parent.left
                    anchors.right: parent.right
                    y: fieldTable.dropSide === "before" ? 0 : parent.height - 2
                    height: 2
                    color: Theme.accent
                }
                UiMouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    allowDuringWrite: true
                    dimParentWhileLocked: false
                    acceptedButtons: Qt.NoButton
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    spacing: 8

                    Item {
                        visible: fieldTable.gripWidth > 0
                        Layout.preferredWidth: fieldTable.gripWidth
                        Layout.preferredHeight: 20
                        Text {
                            anchors.centerIn: parent
                            text: "⠿"
                            color: gripMouse.containsMouse || gripMouse.pressed ? Theme.text : Theme.textFaint
                            font.family: Theme.fontFamilySymbols
                            font.pixelSize: 12
                        }
                        UiMouseArea {
                            id: gripMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            dimParentWhileLocked: false
                            preventStealing: true
                            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                            onPressed: fieldTable.dragRow = tableRow.rowIndex
                            onPositionChanged: function(mouse) { if (pressed) fieldTable.dragTo(mapToItem(null, mouse.x, mouse.y).y) }
                            onReleased: fieldTable.finishDrag()
                        }
                    }

                    Repeater {
                        // The cells stay while the table keeps as many columns, so a new publish only gives them new values.
                        model: fieldTable.columns.length

                        Item {
                            id: cellHolder
                            readonly property var column: fieldTable.columns[index] || ({})
                            readonly property var value: tableRow.rowData.cells[column.key]
                            readonly property string kind: (tableRow.rowData.kinds && tableRow.rowData.kinds[column.key]) || column.kind || ""
                            readonly property var options: (tableRow.rowData.options && tableRow.rowData.options[column.key]) || column.options
                            readonly property string valueText: value !== undefined && value !== null ? String(value) : ""
                            Layout.fillWidth: fieldTable.cellWidth(column) === 0
                            Layout.preferredWidth: fieldTable.cellWidth(column) || 80
                            Layout.preferredHeight: 26

                            Loader {
                                anchors.fill: parent
                                sourceComponent: cellHolder.kind === "select" ? selectCell : cellHolder.kind === "value" ? valueCell
                                                 : cellHolder.kind === "number" || cellHolder.kind === "text" ? textCell : null
                            }
                            Component {
                                id: textCell
                                UiTextBox {
                                    id: textBox
                                    property int typingVersion: -1
                                    property var typingCell: null
                                    numeric: cellHolder.kind === "number"
                                    value: cellHolder.valueText
                                    onEditingChanged: {
                                        if (editing) {
                                            typingVersion = fieldTable.entryVersion
                                            typingCell = { target: fieldTable.entry.target, row: tableRow.rowIndex, key: cellHolder.column.key }
                                        }
                                    }
                                    onCommitted: function(text) { hircEditorBackend.setCell(fieldTable.entry.target, tableRow.rowIndex, cellHolder.column.key, text) }
                                    // A publish can move the rows and the columns under the box, so the typing is dropped, as when every box was made again.
                                    Connections {
                                        target: fieldTable
                                        function onEntryVersionChanged() {
                                            if (textBox.editing) {
                                                textBox.editing = false
                                                textBox.showValue()
                                            }
                                        }
                                    }
                                    // A row scrolled far out of view goes, so its typing is committed where it began, as when a box loses focus.
                                    // It is committed only if the table has not been published since, which would have dropped it.
                                    Component.onDestruction: {
                                        if (editing && text !== value && typingVersion === fieldTable.entryVersion) {
                                            // The later call runs once this box's context is gone, so it keeps the backend itself.
                                            var backend = hircEditorBackend, cell = typingCell, typed = text
                                            Qt.callLater(function() { backend.setCell(cell.target, cell.row, cell.key, typed) })
                                        }
                                    }
                                }
                            }
                            Component {
                                id: selectCell
                                UiSelectBox {
                                    options: cellHolder.options
                                    value: cellHolder.value
                                    onPicked: function(value) { hircEditorBackend.setCell(fieldTable.entry.target, tableRow.rowIndex, cellHolder.column.key, value) }
                                }
                            }
                            Component {
                                id: valueCell
                                Item {
                                    Text {
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: parent.width
                                        text: cellHolder.valueText
                                        color: Theme.text
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 12
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                        }
                    }

                    Row {
                        visible: fieldTable.actionsWidth > 0
                        Layout.preferredWidth: fieldTable.actionsWidth
                        spacing: 4
                        // A row with nothing to open keeps the arrow's place, so the remove button stays in one column.
                        Text {
                            visible: fieldTable.anyLink
                            opacity: tableRow.rowData.link ? 1 : 0
                            enabled: !!tableRow.rowData.link
                            text: "↗"
                            width: 24
                            horizontalAlignment: Text.AlignHCenter
                            color: openMouse.containsMouse ? Theme.accent : Theme.textMuted
                            font.family: Theme.fontFamilySymbols
                            font.pixelSize: 13
                            UiMouseArea {
                                id: openMouse
                                anchors.fill: parent
                                anchors.margins: -3
                                hoverEnabled: true
                                allowDuringWrite: true
                                dimParentWhileLocked: false
                                cursorShape: Qt.PointingHandCursor
                                onClicked: hircEditorBackend.openChild(tableRow.rowData.link)
                            }
                            UiTipArea { text: qsTranslate("Application", "Open it"); hoverSource: openMouse }
                        }
                        Text {
                            visible: fieldTable.entry.remove === true
                            text: "✕"
                            width: 24
                            horizontalAlignment: Text.AlignHCenter
                            color: removeMouse.containsMouse ? Theme.accent : Theme.textMuted
                            font.family: Theme.fontFamilySymbols
                            font.pixelSize: 12
                            UiMouseArea {
                                id: removeMouse
                                anchors.fill: parent
                                anchors.margins: -3
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                // The remove can take this row's item away, so it runs once this row has finished with its click.
                                onClicked: {
                                    var target = fieldTable.entry.target, row = tableRow.rowIndex
                                    Qt.callLater(function() { hircEditorBackend.removeRow(target, row) })
                                }
                            }
                            UiTipArea { text: qsTranslate("Application", "Remove this row"); hoverSource: removeMouse }
                        }
                    }
                }
            }
        }
    }

    Text {
        visible: fieldTable.rows.length === 0
        text: qsTranslate("Application", "None.")
        color: Theme.textFaint
        font.family: Theme.fontFamily
        font.pixelSize: 12
    }

    UiSmallButton {
        visible: (fieldTable.entry.add || "") !== ""
        text: "+ " + (fieldTable.entry.add || "")
        onClicked: hircEditorBackend.addRow(fieldTable.entry.target)
    }
}
