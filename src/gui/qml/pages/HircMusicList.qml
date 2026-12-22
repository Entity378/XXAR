import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Rectangle {
    id: panel

    property string filter: "all"
    signal requestSearchReset()

    implicitWidth: filterRow.implicitWidth + 24
    radius: 20
    color: Theme.window

    Connections {
        target: hircEditorBackend
        function onRevealRequested(kind, target, key, cleared) {
            if (cleared) {
                panel.filter = "all"
                panel.requestSearchReset()
            }
            var index = hircEditorBackend.musicRows.indexOf(kind, target, key)
            if (index < 0)
                return
            list.positionViewAtIndex(index, ListView.Contain)
            list.flashIndex = index
            flashTimer.restart()
        }
    }

    Timer {
        id: flashTimer
        interval: 1200
        onTriggered: list.flashIndex = -1
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 10

        RowLayout {
            id: filterRow
            Layout.fillWidth: true
            spacing: 6

            Repeater {
                model: [
                    { key: "all", text: qsTranslate("Application", "All") },
                    { key: "edited", text: qsTranslate("Application", "Edited") }
                ]

                UiToggleButton {
                    text: modelData.text
                    fontSize: 12
                    boxHeight: refreshButton.implicitHeight
                    allowDuringWrite: true
                    checked: panel.filter === modelData.key
                    onClicked: {
                        panel.filter = modelData.key
                        hircEditorBackend.setFilter(modelData.key)
                    }
                }
            }
            Item { Layout.fillWidth: true }
            UiSmallButton {
                id: refreshButton
                text: qsTranslate("Application", "Refresh")
                enabled: !hircEditorBackend.scanning
                onClicked: hircEditorBackend.refresh()
            }
        }

        Text {
            Layout.fillWidth: true
            visible: hircEditorBackend.scanning
            text: hircEditorBackend.scanStatus
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        ListView {
            id: list
            objectName: "musicListView"
            property int flashIndex: -1

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 3
            model: hircEditorBackend.musicRows
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                id: row
                width: ListView.view.width
                height: model.kind === "empty" ? Math.max(30, emptyText.implicitHeight + 14) : 46
                radius: 10
                readonly property bool isBnk: model.kind === "bnk"
                readonly property bool selectable: model.kind === "playlist" || model.kind === "switch" || model.kind === "segment"
                readonly property int indent: Math.min(model.depth || 0, 10) * 12
                color: model.on ? Theme.editorButton
                     : row.isBnk ? (rowMouse.containsMouse ? Theme.fieldHover : Theme.page)
                     : rowMouse.containsMouse && model.kind !== "empty" ? Theme.editorRowHover : "transparent"
                border.width: list.flashIndex === index ? 2 : 0
                border.color: Theme.accent

                function toggle() {
                    if (model.kind === "bnk")
                        hircEditorBackend.toggleBnk(model.key)
                    else if (model.kind === "switch")
                        hircEditorBackend.toggleSwitch(model.key, model.rowId)
                }

                Rectangle {
                    visible: model.on
                    width: 3
                    height: parent.height
                    radius: 1.5
                    color: Theme.accent
                }

                Text {
                    id: emptyText
                    visible: model.kind === "empty"
                    anchors.verticalCenter: parent.verticalCenter
                    x: 34 + row.indent
                    width: parent.width - x - 8
                    text: model.label
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    visible: model.kind !== "empty"
                    anchors.fill: parent
                    anchors.leftMargin: 8 + row.indent
                    anchors.rightMargin: 8
                    spacing: 6

                    Item {
                        Layout.preferredWidth: 12
                        Layout.preferredHeight: 16
                        Text {
                            anchors.centerIn: parent
                            visible: model.expandable === true
                            text: model.open ? "▼" : "▶"
                            color: Theme.accent
                            font.family: Theme.fontFamilySymbols
                            font.pixelSize: 9
                        }
                    }

                    UiSvgIcon {
                        visible: !row.isBnk
                        Layout.preferredWidth: 13
                        Layout.preferredHeight: 13
                        name: model.icon ? model.icon : model.kind === "switch" ? "switch" : "note"
                        color: model.on ? Theme.accent : Theme.textMuted
                    }

                    Column {
                        Layout.fillWidth: true
                        spacing: 0
                        Row {
                            width: parent.width
                            spacing: 4
                            Text {
                                id: nameText
                                width: Math.min(implicitWidth, parent.width - (editDot.visible ? 11 : 0))
                                text: model.label
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                id: editDot
                                visible: model.edited && !row.isBnk
                                width: 7
                                height: 7
                                radius: 3.5
                                color: Theme.accent
                                anchors.verticalCenter: nameText.verticalCenter
                            }
                        }
                        Text {
                            width: parent.width
                            visible: (model.sub || "") !== ""
                            text: model.sub
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }

                    UiSvgIcon {
                        visible: row.isBnk
                        Layout.preferredWidth: 13
                        Layout.preferredHeight: 13
                        name: "bnk"
                        color: Theme.textMuted
                    }
                }

                UiMouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    dimParentWhileLocked: false
                    enabled: model.expandable === true || row.selectable
                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    // The arrow opens a node; the rest of a row that can be picked picks it.
                    onClicked: function(mouse) {
                        var onArrow = mouse.x < 8 + row.indent + 18
                        if (row.selectable && !(onArrow && model.expandable)) {
                            if (model.kind === "playlist")
                                hircEditorBackend.selectPlaylist(model.key, model.rowId)
                            else if (model.kind === "switch")
                                hircEditorBackend.selectSwitch(model.key, model.rowId)
                            else if (model.kind === "segment")
                                hircEditorBackend.selectSegment(model.key, model.rowId)
                        } else if (model.expandable) {
                            row.toggle()
                        }
                    }
                    onDoubleClicked: {
                        if (row.selectable && model.expandable)
                            row.toggle()
                    }
                }
            }
        }
    }
}
