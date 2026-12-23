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
        hide()
        cancelled()
    }
    objectName: "modConflictDialog"
    z: 2500

    property var modConflicts: []
    property var rankings: []
    property var locks: []

    signal resolved()
    signal cancelled()

    function moveMod(conflictIndex, from, to) {
        var ranking = rankings[conflictIndex].slice()
        var mod = ranking.splice(from, 1)[0]
        ranking.splice(to, 0, mod)
        var newRankings = rankings.slice()
        newRankings[conflictIndex] = ranking
        rankings = newRankings
    }

    function countsText(counts) {
        var parts = []
        if (counts.file > 0)
            parts.push((counts.file !== 1 ? qsTranslate("Application", "%1 conflicting files") : qsTranslate("Application", "%1 conflicting file")).arg(counts.file))
        if (counts["switch"] > 0)
            parts.push((counts["switch"] !== 1 ? qsTranslate("Application", "%1 music switches") : qsTranslate("Application", "%1 music switch")).arg(counts["switch"]))
        if (counts.playlist > 0)
            parts.push((counts.playlist !== 1 ? qsTranslate("Application", "%1 playlists") : qsTranslate("Application", "%1 playlist")).arg(counts.playlist))
        if (counts.segment > 0)
            parts.push((counts.segment !== 1 ? qsTranslate("Application", "%1 segments") : qsTranslate("Application", "%1 segment")).arg(counts.segment))
        if (counts.track > 0)
            parts.push((counts.track !== 1 ? qsTranslate("Application", "%1 tracks") : qsTranslate("Application", "%1 track")).arg(counts.track))
        if (counts.effect > 0)
            parts.push((counts.effect !== 1 ? qsTranslate("Application", "%1 effects") : qsTranslate("Application", "%1 effect")).arg(counts.effect))
        if (counts.trigger > 0)
            parts.push((counts.trigger !== 1 ? qsTranslate("Application", "%1 triggers") : qsTranslate("Application", "%1 trigger")).arg(counts.trigger))
        return parts.join("  ·  ")
    }

    function hasMusic(counts) {
        for (var kind in counts) {
            if (kind !== "file")
                return true
        }
        return false
    }

    function toggleLock(conflictIndex) {
        var newLocks = locks.slice()
        newLocks[conflictIndex] = !newLocks[conflictIndex]
        locks = newLocks
    }

    function randomizeWinners() {
        for (var i = 0; i < rankings.length; i++) {
            if (locks[i])
                continue
            var from = Math.floor(Math.random() * rankings[i].length)
            moveMod(i, from, 0)
        }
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
                    property var ranking: root.rankings[index] || []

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
                                height: cardHeader.height
                                color: Theme.accent
                                radius: 2
                            }

                            Column {
                                id: cardHeader
                                spacing: 2
                                width: parent.width - 56

                                Text {
                                    text: modelData.mods.join("  vs  ")
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 15
                                    font.bold: true
                                    elide: Text.ElideRight
                                    width: parent.width
                                }

                                Text {
                                    text: root.countsText(modelData.counts)
                                    color: Theme.textSecondary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    width: parent.width
                                    wrapMode: Text.WordWrap
                                }

                                Text {
                                    visible: conflictCard.ranking.length === 2 && root.hasMusic(modelData.counts)
                                    text: qsTranslate("Application", "Where both change the same music, the chosen mod has priority")
                                    color: Theme.textSecondary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    width: parent.width
                                    wrapMode: Text.WordWrap
                                }

                                Text {
                                    visible: conflictCard.ranking.length > 2
                                    text: qsTranslate("Application", "Mods higher in the list have priority")
                                    color: Theme.textSecondary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    width: parent.width
                                    wrapMode: Text.WordWrap
                                }
                            }

                            UiGlyphButton {
                                anchors.verticalCenter: parent.verticalCenter
                                implicitWidth: 26
                                implicitHeight: 26
                                iconName: checked ? "lock" : "unlock"
                                checked: root.locks[conflictCard.conflictIndex] === true
                                allowDuringWrite: true
                                onClicked: root.toggleLock(conflictCard.conflictIndex)
                                UiTipArea { text: qsTranslate("Application", "Keep this choice when you press Randomize"); hoverSource: parent }
                            }
                        }

                        Repeater {
                            model: conflictCard.ranking.length > 2 ? conflictCard.ranking : []

                            UiPriorityRow {
                                width: cardColumn.width
                                place: index
                                count: conflictCard.ranking.length
                                name: modelData
                                onMoved: function(to) { root.moveMod(conflictCard.conflictIndex, index, to) }
                            }
                        }

                        Repeater {
                            model: conflictCard.ranking.length === 2 ? modelData.mods : []

                            Rectangle {
                                width: cardColumn.width
                                height: 40
                                radius: 8

                                property bool isWinner: modelData === conflictCard.ranking[0]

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
                                        root.moveMod(conflictCard.conflictIndex, conflictCard.ranking.indexOf(modelData), 0)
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
                            for (var j = 0; j < modConflict.preference_keys.length; j++)
                                prefs.push({ key: modConflict.preference_keys[j], ranking: root.rankings[i], locked: root.locks[i] })
                        }

                        if (modManager) {
                            modManager.saveConflictPreferences(JSON.stringify(prefs))
                        }

                        root.hide()
                        root.resolved()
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

    function show(modConflictList) {
        rankings = modConflictList.map(function(conflict) { return conflict.ranking })
        locks = modConflictList.map(function(conflict) { return conflict.locked })
        modConflicts = modConflictList
        visible = true
    }
}
