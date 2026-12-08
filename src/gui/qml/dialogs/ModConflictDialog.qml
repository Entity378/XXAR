import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root
    cardWidth: Math.min(600, width - 80)
    cardHeight: Math.min(550, height - 80)
    cardRadius: Theme.radiusMedium
    cardBorderColor: Theme.frame
    onDismissed: {
        closing = true
        cancelled()
        Qt.callLater(function() {
            visible = false
            closing = false
        })
    }
    objectName: "modConflictDialog"
    z: 2500

    property var modConflicts: []
    property var fileConflicts: []

    signal resolved()
    signal cancelled()

    function updateModWinner(conflictIndex, newWinner) {
        var conflict = modConflicts[conflictIndex]
        conflict.winner_mod = newWinner

        var temp = modConflicts
        modConflicts = []
        modConflicts = temp
    }

    function randomizeWinners() {
        for (var i = 0; i < modConflicts.length; i++) {
            var conflict = modConflicts[i]
            var mods = conflict.mods
            if (mods && mods.length > 0) {
                conflict.winner_mod = mods[Math.floor(Math.random() * mods.length)]
            }
        }
        var temp = modConflicts
        modConflicts = []
        modConflicts = temp
    }


    Column {
        id: mainColumn
        anchors.fill: parent
        anchors.margins: 30
        spacing: 20

        Column {
            width: parent.width
            spacing: 4

            Text {
                text: qsTranslate("Application", "Mod Conflicts Detected")
                color: Theme.accent
                font.family: Theme.fontFamilyTitle
                font.pixelSize: 22
            }

            Text {
                text: (root.modConflicts.length !== 1 ? qsTranslate("Application", "%1 conflicts between mods") : qsTranslate("Application", "%1 conflict between mods")).arg(root.modConflicts.length)
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 15
            }

            Text {
                text: qsTranslate("Application", "Select which mod should take priority for each conflict")
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: 13
                width: parent.width
                wrapMode: Text.WordWrap
            }
        }

        Rectangle {
            width: parent.width
            height: mainColumn.height - 170
            color: Theme.window
            radius: 12
            border.color: Theme.frame
            border.width: 1

            ListView {
                id: conflictsList
                anchors.fill: parent
                anchors.margins: 10
                clip: true
                spacing: 10
                model: root.modConflicts

                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                    contentItem: Rectangle {
                        implicitWidth: 6
                        radius: 3
                        color: parent.pressed ? Theme.accent : (parent.hovered ? Theme.accentDark : Theme.textSecondary)
                    }
                }

                delegate: Rectangle {
                    id: conflictCard
                    width: conflictsList.width - 16
                    height: cardColumn.implicitHeight + 24
                    color: Theme.page
                    radius: 12
                    border.color: Theme.frame
                    border.width: 1

                    property int conflictIndex: index

                    Column {
                        id: cardColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 10

                        Row {
                            width: parent.width
                            spacing: 10

                            Rectangle {
                                width: 3
                                height: 32
                                color: Theme.accent
                                radius: 2
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            Column {
                                spacing: 2
                                width: parent.width - 20

                                Text {
                                    text: modelData.mods[0] + "  vs  " + modelData.mods[1]
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 15
                                    font.bold: true
                                    elide: Text.ElideRight
                                    width: parent.width
                                }

                                Text {
                                    text: modelData.conflict_count + " " + (modelData.conflict_count !== 1 ? qsTranslate("Application", "conflicting files") : qsTranslate("Application", "conflicting file"))
                                    color: Theme.textSecondary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                }
                            }
                        }

                        Repeater {
                            model: modelData.mods

                            Rectangle {
                                width: cardColumn.width
                                height: 40
                                radius: 8

                                property bool isWinner: modelData === root.modConflicts[conflictCard.conflictIndex].winner_mod

                                color: isWinner
                                    ? Theme.withAlpha(Theme.accentDark, 0.1)
                                    : (modMouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.08) : Theme.withAlpha(Theme.accent, 0))
                                border.color: isWinner
                                    ? Theme.accentDark
                                    : (modMouse.containsMouse ? Theme.accent : Theme.textSecondary)
                                border.width: 1

                                Behavior on color { ColorAnimation { duration: 150 } }
                                Behavior on border.color { ColorAnimation { duration: 150 } }

                                Row {
                                    anchors.fill: parent
                                    anchors.leftMargin: 12
                                    anchors.rightMargin: 12
                                    spacing: 8

                                    Text {
                                        text: isWinner ? "●" : "○"
                                        color: isWinner ? Theme.accentDark : (modMouse.containsMouse ? Theme.accent : Theme.textSecondary)
                                        font.pixelSize: 14
                                        anchors.verticalCenter: parent.verticalCenter
                                        Behavior on color { ColorAnimation { duration: 150 } }
                                    }

                                    Text {
                                        text: modelData
                                        color: isWinner ? Theme.text : (modMouse.containsMouse ? Theme.text : Theme.textSecondary)
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 14
                                        font.bold: isWinner
                                        anchors.verticalCenter: parent.verticalCenter
                                        Behavior on color { ColorAnimation { duration: 150 } }
                                    }
                                }

                                MouseArea {
                                    id: modMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        root.updateModWinner(conflictCard.conflictIndex, modelData)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Item {
            width: parent.width
            height: Theme.buttonHeightLarge

            UiButton {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                implicitWidth: 140
                implicitHeight: Theme.buttonHeightLarge
                text: qsTranslate("Application", "Randomize")
                borderColor: Theme.accent
                borderWidth: 1
                fontBold: true
                buttonColor: "transparent"
                hoverColor: "transparent"
                pressedColor: "transparent"
                textColor: Theme.accent
                fontSize: Theme.fontSizeNormal
                hoverScale: 1.03
                allowDuringWrite: true
                onClicked: {
                    root.randomizeWinners()
                }
            }

            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 15
                layoutDirection: Qt.RightToLeft

                UiButton {
                    implicitWidth: 160
                    implicitHeight: Theme.buttonHeightLarge
                    text: qsTranslate("Application", "Apply & Save")
                    fontBold: true
                    hoverColor: Theme.accent
                    pressedColor: Theme.accent
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    onClicked: {
                        var prefs = []
                        for (var i = 0; i < root.modConflicts.length; i++) {
                            var modConflict = root.modConflicts[i]
                            for (var j = 0; j < modConflict.files.length; j++) {
                                var file = modConflict.files[j]
                                prefs.push({
                                    pck: file.pck,
                                    file_id: String(file.file_id),
                                    winner_mod: modConflict.winner_mod
                                })
                            }
                        }

                        if (modManager) {
                            modManager.saveConflictPreferences(JSON.stringify(prefs))
                        }

                        root.closing = true
                        root.resolved()
                        Qt.callLater(function() {
                            root.visible = false
                            root.closing = false
                        })
                    }
                }

                UiButton {
                    implicitWidth: 120
                    implicitHeight: Theme.buttonHeightLarge
                    text: qsTranslate("Application", "Cancel")
                    buttonColor: Theme.accentDisabled
                    hoverColor: Theme.accentDisabled
                    pressedColor: Theme.accentDisabled
                    textColor: Theme.text
                    fontSize: Theme.fontSizeNormal
                    hoverScale: 1.03
                    allowDuringWrite: true
                    onClicked: root.dismissed()
                }
            }
        }
    }

    function show(modConflictList, fileConflictList) {
        modConflicts = modConflictList
        fileConflicts = fileConflictList
        visible = true
    }
}
