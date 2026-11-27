import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"

// A popup list with a search field: rows are { kind: "head", label } or { kind: "item", id, name, where, current }.
Popup {
    id: picker

    property string title: ""
    property string placeholder: ""
    property string footerText: ""
    property string emptyText: qsTranslate("Application", "Nothing matches. Type a whole id to use it anyway.")
    property var rowsFor: function(query) { return [] }
    property var rows: []
    signal picked(var row)
    signal footerClicked()

    function openFor(anchor) {
        var window = anchor.Window.window
        parent = window.contentItem
        var point = anchor.mapToItem(null, 0, anchor.height + 4)
        x = Math.max(8, Math.min(point.x, window.width - width - 8))
        var below = point.y
        y = below + 320 > window.height ? Math.max(8, point.y - anchor.height - 8 - implicitHeight) : below
        query.value = ""
        query.input.text = ""
        refresh()
        open()
        query.input.forceActiveFocus()
    }

    function refresh() {
        rows = rowsFor(query.input.text)
    }

    function firstItem() {
        for (var i = 0; i < rows.length; i++) {
            if (rows[i].kind !== "head")
                return rows[i]
        }
        return null
    }

    width: 400
    padding: 6
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    background: Rectangle {
        color: Theme.surfaceDark
        border.color: Theme.lineColorLight
        border.width: 1
        radius: 12
    }

    contentItem: ColumnLayout {
        spacing: 4

        Text {
            Layout.fillWidth: true
            Layout.leftMargin: 10
            Layout.topMargin: 4
            text: picker.title.toUpperCase()
            color: Theme.textFaint
            font.family: Theme.fontFamily
            font.pixelSize: 10
            font.letterSpacing: 0.8
            elide: Text.ElideRight
        }

        UiTextBox {
            id: query
            Layout.fillWidth: true
            boxHeight: 28
            allowDuringWrite: true
            placeholder: picker.placeholder
            // The search field takes Esc before the popup does, so the picker closes on the field's Esc rather than on a second one.
            onEscaped: picker.close()
            Connections {
                target: query.input
                function onTextEdited() { picker.refresh() }
                function onAccepted() {
                    var first = picker.firstItem()
                    if (first) {
                        picker.close()
                        picker.picked(first)
                    }
                }
            }
        }

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(260, Math.max(contentHeight, 40))
            clip: true
            model: picker.rows
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                width: ListView.view.width
                height: modelData.kind === "head" ? 24 : 30
                radius: 8
                color: modelData.kind === "head" ? "transparent"
                     : rowMouse.containsMouse ? Theme.primaryAccent
                     : modelData.current ? Theme.raisedColor : "transparent"

                Rectangle {
                    visible: modelData.current === true
                    width: 3
                    height: parent.height
                    color: Theme.primaryAccent
                }
                Text {
                    visible: modelData.kind === "head"
                    anchors.verticalCenter: parent.verticalCenter
                    x: 10
                    text: (modelData.label || "").toUpperCase()
                    color: Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                    font.letterSpacing: 0.8
                }
                RowLayout {
                    visible: modelData.kind !== "head"
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    spacing: 8
                    Text {
                        Layout.preferredWidth: 84
                        text: String(modelData.id)
                        color: rowMouse.containsMouse ? Theme.textOnAccent : Theme.textPrimary
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        text: modelData.name || ""
                        color: rowMouse.containsMouse ? Theme.textOnAccent : Theme.textPrimary
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    Text {
                        text: modelData.where || ""
                        color: rowMouse.containsMouse ? Theme.textOnAccent : Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                    }
                }
                UiMouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    enabled: modelData.kind !== "head"
                    hoverEnabled: true
                    dimParentWhileLocked: false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        picker.close()
                        picker.picked(modelData)
                    }
                }
            }
        }

        Text {
            visible: picker.rows.length === 0
            Layout.fillWidth: true
            Layout.margins: 10
            text: picker.emptyText
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        Rectangle {
            visible: picker.footerText !== ""
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Theme.lineColor
        }

        Rectangle {
            visible: picker.footerText !== ""
            Layout.fillWidth: true
            Layout.preferredHeight: 30
            radius: 8
            color: footerMouse.containsMouse ? Theme.primaryAccent : "transparent"
            Text {
                anchors.verticalCenter: parent.verticalCenter
                x: 10
                text: picker.footerText
                color: footerMouse.containsMouse ? Theme.textOnAccent : Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 12
            }
            UiMouseArea {
                id: footerMouse
                anchors.fill: parent
                hoverEnabled: true
                dimParentWhileLocked: false
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    picker.close()
                    picker.footerClicked()
                }
            }
        }
    }
}
