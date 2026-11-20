import QtQuick 2.15
import QtQuick.Controls 2.15
import "../qml"

// Hover help: a short popup on the item it fills, shown after the pointer rests on it.
// Over a MouseArea or a control it follows their hover, because a hover handler of its own would take the hover away from them.
Item {
    id: area

    property string text: ""
    // Each shortcut is a list of keys pressed together, drawn as key caps under the text.
    property var shortcuts: []
    property var hoverSource: null
    readonly property bool pointerInside: hoverSource === null ? hover.hovered
                                         : hoverSource.containsMouse !== undefined ? hoverSource.containsMouse : hoverSource.hovered === true

    anchors.fill: parent

    HoverHandler {
        id: hover
        enabled: area.hoverSource === null
    }

    ToolTip {
        id: tip
        visible: area.pointerInside && area.text !== ""
        delay: 450
        timeout: 20000
        padding: 0
        y: area.height + 8
        x: 0
        background: Rectangle {
            color: "#2a2c31"
            border.color: Theme.lineColorLight
            border.width: 1
            radius: 10
        }
        contentItem: Column {
            leftPadding: 10
            rightPadding: 10
            topPadding: 7
            bottomPadding: 7
            spacing: 6

            Text {
                text: area.text
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 12
                lineHeight: 1.2
                wrapMode: Text.WordWrap
                width: Math.min(300, implicitWidth)
            }

            Row {
                visible: area.shortcuts.length > 0
                spacing: 8

                Repeater {
                    model: area.shortcuts

                    Row {
                        spacing: 8
                        Text {
                            visible: index > 0
                            text: qsTranslate("Application", "or")
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Row {
                            spacing: 4
                            anchors.verticalCenter: parent.verticalCenter
                            Repeater {
                                model: modelData
                                Row {
                                    spacing: 4
                                    Text {
                                        visible: index > 0
                                        text: "+"
                                        color: Theme.textMuted
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 11
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                    Rectangle {
                                        width: keyText.implicitWidth + 12
                                        height: 19
                                        radius: 5
                                        color: Theme.raisedColor
                                        border.color: Theme.lineColorLight
                                        border.width: 1
                                        anchors.verticalCenter: parent.verticalCenter
                                        Text {
                                            id: keyText
                                            anchors.centerIn: parent
                                            text: modelData
                                            color: Theme.textPrimary
                                            font.family: Theme.fontFamilySymbols
                                            font.pixelSize: 11
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        implicitWidth: Math.min(340, contentItem.implicitWidth)
    }
}
