import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// One item of the playlist tree: a group with its play type or a segment, its loop count, its chance inside a random group.
Rectangle {
    id: row

    property var item: ({})
    property var rsOptions: []
    property string dropSide: ""
    property bool playing: false
    signal picked()
    signal menuRequested(Item anchor)
    signal gripPressed(real sceneY)
    signal gripMoved(real sceneY)
    signal gripReleased()

    implicitHeight: content.implicitHeight + 10
    radius: 10
    color: dropSide === "into" ? Theme.accentWash : rowHover.hovered ? "#202226" : Theme.raisedColor
    border.width: dropSide === "into" ? 2 : item.selected ? 1 : 0
    border.color: Theme.primaryAccent

    HoverHandler { id: rowHover }

    Rectangle {
        visible: row.dropSide === "before" || row.dropSide === "after"
        anchors.left: parent.left
        anchors.right: parent.right
        y: row.dropSide === "before" ? 0 : parent.height - 2
        height: 2
        color: Theme.primaryAccent
    }

    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 8
        anchors.rightMargin: 8
        spacing: 2

        RowLayout {
            Layout.fillWidth: true
            Layout.minimumHeight: 28
            spacing: 8

            Item {
                Layout.preferredWidth: 14
                Layout.preferredHeight: 20
                Text {
                    anchors.centerIn: parent
                    visible: !row.item.is_root
                    text: "⠿"
                    color: gripMouse.containsMouse || gripMouse.pressed ? Theme.textPrimary : Theme.textFaint
                    font.family: Theme.fontFamilySymbols
                    font.pixelSize: 12
                }
                UiMouseArea {
                    id: gripMouse
                    anchors.fill: parent
                    enabled: !row.item.is_root
                    hoverEnabled: true
                    dimParentWhileLocked: false
                    preventStealing: true
                    cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                    onPressed: function(mouse) { row.gripPressed(mapToItem(null, mouse.x, mouse.y).y) }
                    onPositionChanged: function(mouse) { if (pressed) row.gripMoved(mapToItem(null, mouse.x, mouse.y).y) }
                    onReleased: row.gripReleased()
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.minimumWidth: 104 + row.item.depth * 16
                Layout.preferredHeight: 22
                clip: true

                RowLayout {
                    x: row.item.depth * 16
                    width: parent.width - x
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 7

                    Rectangle {
                        visible: row.item.kind === "g"
                        Layout.preferredWidth: groupText.implicitWidth + 12
                        Layout.preferredHeight: 16
                        radius: 5
                        color: "transparent"
                        border.width: 1
                        border.color: Theme.primaryAccent
                        Text {
                            id: groupText
                            anchors.centerIn: parent
                            text: qsTranslate("Application", "GROUP")
                            color: Theme.primaryAccent
                            font.family: Theme.fontFamily
                            font.pixelSize: 10
                            font.letterSpacing: 0.6
                        }
                    }
                    Rectangle {
                        visible: row.item.kind === "s"
                        Layout.preferredWidth: 9
                        Layout.preferredHeight: 9
                        radius: 3
                        color: row.item.color || Theme.textFaint
                    }
                    Text {
                        id: nameLabel
                        Layout.fillWidth: true
                        Layout.maximumWidth: implicitWidth
                        text: row.item.label || ""
                        color: row.item.missing ? Theme.warningAccent : row.playing ? Theme.accentLight : Theme.textPrimary
                        font.family: Theme.fontFamily
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                    Text {
                        visible: row.item.kind === "s"
                        text: qsTranslate("Application", "seg %1").arg(row.item.seg)
                        color: Theme.textFaint
                        font.family: Theme.fontFamily
                        font.pixelSize: 10
                    }
                    Item { Layout.fillWidth: true }
                }
                UiMouseArea {
                    id: pickMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    allowDuringWrite: true
                    dimParentWhileLocked: false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: row.picked()
                }
                UiTipArea { text: nameLabel.truncated ? nameLabel.text : ""; hoverSource: pickMouse }
            }

            UiSelectBox {
                visible: row.item.kind === "g"
                Layout.fillWidth: true
                Layout.minimumWidth: 72
                Layout.maximumWidth: 146
                Layout.preferredWidth: 146
                boxHeight: 26
                boxColor: Theme.cardBackground
                options: row.rsOptions
                value: row.item.rs
                onPicked: function(value) { hircEditorBackend.setPlayType(row.item.id, Number(value)) }
            }

            Row {
                id: chanceRow
                visible: row.item.in_random === true
                spacing: 3
                UiTextBox {
                    width: 46
                    boxHeight: 26
                    centered: true
                    numeric: true
                    value: String(row.item.chance)
                    enabled: row.item.chance_enabled === true
                    opacity: enabled ? 1 : 0.5
                    color: Theme.cardBackground
                    onCommitted: function(text) { hircEditorBackend.setChance(row.item.id, Number(text)) }
                }
                Text {
                    text: "%"
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            UiLoopStepper {
                loop: row.item.loop
                onStepped: function(delta) { hircEditorBackend.stepLoop(row.item.id, delta) }
                onInfiniteToggled: hircEditorBackend.toggleInfinite(row.item.id)
            }

            Text {
                visible: row.item.was !== ""
                text: row.item.was || ""
                color: Theme.primaryAccent
                font.family: Theme.fontFamily
                font.pixelSize: 10
            }

            Rectangle {
                id: moreButton
                Layout.preferredWidth: 26
                Layout.preferredHeight: 26
                radius: 8
                color: moreMouse.containsMouse ? Theme.raisedColorLight : "transparent"
                Text {
                    anchors.centerIn: parent
                    text: "⋯"
                    color: moreMouse.containsMouse ? Theme.textPrimary : Theme.textMuted
                    font.family: Theme.fontFamilySymbols
                    font.pixelSize: 15
                }
                UiMouseArea {
                    id: moreMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    dimParentWhileLocked: false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: row.menuRequested(moreButton)
                }
            }
        }

        Row {
            visible: row.item.show_subopts === true
            Layout.leftMargin: 22 + row.item.depth * 16 + 2
            Layout.bottomMargin: 2
            spacing: 10

            Row {
                spacing: 5
                Text {
                    text: qsTranslate("Application", "Avoid repeating the last")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    anchors.verticalCenter: parent.verticalCenter
                }
                UiTextBox {
                    width: 46
                    boxHeight: 24
                    centered: true
                    numeric: true
                    color: Theme.cardBackground
                    value: String(row.item.avoid)
                    onCommitted: function(text) { hircEditorBackend.setAvoid(row.item.id, Number(text)) }
                }
            }
            UiCheckLabel {
                text: qsTranslate("Application", "Shuffle")
                fontSize: 11
                boxHeight: 24
                checked: row.item.shuffle === true
                onToggledByUser: function(on) { hircEditorBackend.setShuffle(row.item.id, on) }
            }
        }
    }
}
