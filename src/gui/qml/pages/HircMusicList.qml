import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The music of the game: each bank, its switches and their playlists, with the search and the filter chips.
Rectangle {
    id: panel

    property string filter: "all"
    signal requestSearchReset()

    radius: 20
    color: Theme.surfaceDark

    Connections {
        target: hircEditorBackend
        function onRevealRequested(kind, target, cleared) {
            if (cleared) {
                panel.filter = "all"
                panel.requestSearchReset()
            }
            var index = hircEditorBackend.musicRows.indexOf(kind, target)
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
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: qsTranslate("Application", "Music")
                color: Theme.textPrimary
                font.family: Theme.fontFamilyTitle
                font.pixelSize: 16
            }
            UiSmallButton {
                text: qsTranslate("Application", "Refresh")
                enabled: !hircEditorBackend.scanning
                onClicked: hircEditorBackend.refresh()
            }
        }

        Flow {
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
                    boxHeight: 23
                    checked: panel.filter === modelData.key
                    onClicked: {
                        panel.filter = modelData.key
                        hircEditorBackend.setFilter(modelData.key)
                    }
                }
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
                width: ListView.view.width - 6
                height: model.kind === "empty" ? 30 : 46
                radius: 10
                readonly property bool isPlaylist: model.kind === "playlist"
                color: model.on ? Theme.raisedColorLight
                     : model.kind === "bank" ? (rowMouse.containsMouse ? "#2a2a2a" : Theme.surfaceColor)
                     : rowMouse.containsMouse && model.kind !== "empty" ? "#1f2124" : "transparent"
                border.width: list.flashIndex === index ? 2 : 0
                border.color: Theme.primaryAccent

                Rectangle {
                    visible: model.on
                    width: 3
                    height: parent.height
                    radius: 1.5
                    color: Theme.primaryAccent
                }

                Text {
                    visible: model.kind === "empty"
                    anchors.verticalCenter: parent.verticalCenter
                    x: 34
                    text: model.label
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                }

                RowLayout {
                    visible: model.kind !== "empty"
                    anchors.fill: parent
                    anchors.leftMargin: 8 + (model.kind === "switch" ? 10 : row.isPlaylist ? (model.top ? 10 : 22) : 0)
                    anchors.rightMargin: 8
                    spacing: 8

                    Item {
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                        Text {
                            anchors.centerIn: parent
                            visible: model.kind === "bank"
                            text: model.open ? "▼" : "▶"
                            color: Theme.primaryAccent
                            font.family: Theme.fontFamilySymbols
                            font.pixelSize: 9
                        }
                        UiSvgIcon {
                            anchors.centerIn: parent
                            visible: model.kind !== "bank"
                            width: 13
                            height: 13
                            name: model.kind === "switch" ? "switch" : "note"
                            color: model.on ? Theme.primaryAccent : Theme.textMuted
                        }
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
                                color: Theme.textPrimary
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                id: editDot
                                visible: model.edited && model.kind !== "bank"
                                width: 7
                                height: 7
                                radius: 3.5
                                color: Theme.primaryAccent
                                anchors.verticalCenter: nameText.verticalCenter
                            }
                        }
                        Text {
                            width: parent.width
                            text: model.sub
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }

                    UiSvgIcon {
                        visible: model.kind === "bank"
                        Layout.preferredWidth: 13
                        Layout.preferredHeight: 13
                        name: "bank"
                        color: Theme.textMuted
                    }
                }

                UiMouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    dimParentWhileLocked: false
                    enabled: model.kind === "bank" || row.isPlaylist
                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: {
                        if (model.kind === "bank")
                            hircEditorBackend.toggleBank(model.key)
                        else if (row.isPlaylist)
                            hircEditorBackend.selectPlaylist(model.key, model.rowId)
                    }
                }
            }
        }
    }
}
