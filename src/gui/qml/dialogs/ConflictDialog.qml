import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiOverlayDialog {
    id: root
    cardWidth: Math.min(700, width - 80)
    cardHeight: Math.min(650, height - 80)
    cardRadius: Theme.radiusMedium
    cardBorderColor: Theme.frame
    onDismissed: {
        hide()
        cancelled()
    }
    objectName: "conflictDialog"
    z: 2500

    property var conflicts: []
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

    function reasonText(conflict, reason) {
        var modCount = conflict.ranking.length
        if (reason === "paths")
            return (conflict.path_count !== 1 ? qsTranslate("Application", "%1 paths play different music in each mod") : qsTranslate("Application", "%1 path plays different music in each mod")).arg(conflict.path_count)
        if (reason === "same_place")
            return modCount !== 2 ? qsTranslate("Application", "They add groups at the same place: when two or more of those groups are on together, only one mod's music plays")
                                  : qsTranslate("Application", "Both add groups at the same place: when their groups are on together, only one mod's music plays")
        if (reason === "group_order")
            return qsTranslate("Application", "They disagree on the order of the game's groups")
        if (reason === "removed_group")
            return modCount !== 2 ? qsTranslate("Application", "One takes out a group another uses")
                                  : qsTranslate("Application", "One takes out a group the other uses")
        if (reason === "transitions")
            return (conflict.rule_count !== 1 ? qsTranslate("Application", "%1 transition rules differ in each mod") : qsTranslate("Application", "%1 transition rule differs in each mod")).arg(conflict.rule_count)
        if (reason === "rule_order")
            return qsTranslate("Application", "They disagree on the order of the game's transition rules")
        if (reason === "same_change")
            return modCount !== 2 ? qsTranslate("Application", "They add transition rules for the same change: there only one mod's rule plays")
                                  : qsTranslate("Application", "Both add transition rules for the same change: there only one mod's rule plays")
        // The rest is named like the card's kind: what the mods change as a whole.
        if (reason === "switch" || reason === "effect")
            return modCount !== 2 ? qsTranslate("Application", "They change its Properties: one mod's are used")
                                  : qsTranslate("Application", "Both change its Properties: the chosen mod's are used")
        if (reason === "trigger")
            return modCount !== 2 ? qsTranslate("Application", "They set the group to other states: only one mod's state is set")
                                  : qsTranslate("Application", "Both set the group to other states: only the chosen mod's state is set")
        return modCount !== 2 ? qsTranslate("Application", "They all change it: one mod takes it whole, with everything under it")
                              : qsTranslate("Application", "Both change it: the chosen mod takes it whole, with everything under it")
    }

    function titleText(conflict) {
        // An id above 2^31 reaches QML as a double, which arg() would write in scientific notation.
        if (conflict.kind === "switch")
            return qsTranslate("Application", "Music switch %1").arg(String(conflict.object_id))
        if (conflict.kind === "playlist")
            return qsTranslate("Application", "Playlist %1").arg(String(conflict.object_id))
        if (conflict.kind === "segment")
            return qsTranslate("Application", "Segment %1").arg(String(conflict.object_id))
        if (conflict.kind === "track")
            return qsTranslate("Application", "Track %1").arg(String(conflict.object_id))
        if (conflict.kind === "effect")
            return qsTranslate("Application", "Effect %1").arg(String(conflict.object_id))
        if (conflict.kind === "trigger")
            return qsTranslate("Application", "Event %1").arg(String(conflict.event_id))
        return conflict.sound_name || qsTranslate("Application", "File ID: %1").arg(conflict.file_id)
    }

    function pckText(pcks) {
        // The same music can be in the banks of more than one pck, and the choice goes to all of them.
        return pcks.length > 1 ? pcks[0] + " +" + (pcks.length - 1) : pcks[0]
    }

    function subtitleText(conflict) {
        var parts = []
        if (conflict.kind === "trigger")
            parts.push(qsTranslate("Application", "State group %1").arg(String(conflict.group_id)))
        else
            parts.push(pckText(conflict.pcks))
        for (var i = 0; i < conflict.reasons.length; i++)
            parts.push(reasonText(conflict, conflict.reasons[i]))
        return parts.join("  ·  ")
    }

    Column {
        id: mainColumn
        anchors.fill: parent
        anchors.margins: 30
        spacing: 20

        Row {
            width: parent.width
            spacing: 15

            Column {
                width: parent.width - 100
                spacing: 4
                anchors.verticalCenter: parent.verticalCenter

                Text {
                    text: qsTranslate("Application", "Mod Conflicts Detected")
                    color: Theme.accent
                    font.family: Theme.fontFamilyTitle
                    font.pixelSize: 22
                }

                Text {
                    text: (root.conflicts.length !== 1 ? qsTranslate("Application", "%1 conflicts found") : qsTranslate("Application", "%1 conflict found")).arg(root.conflicts.length)
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 15
                }

                Text {
                    text: qsTranslate("Application", "Select which mod should be used for each sound and each piece of music")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    width: parent.width
                    wrapMode: Text.WordWrap
                }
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
                model: root.conflicts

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
                                    text: root.titleText(modelData)
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 15
                                    font.bold: true
                                    elide: Text.ElideRight
                                    width: parent.width
                                }

                                Text {
                                    text: root.subtitleText(modelData)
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
                                height: index === 0 ? 40 : 38
                                place: index
                                count: conflictCard.ranking.length
                                name: modelData
                                onMoved: function(to) { root.moveMod(conflictCard.conflictIndex, index, to) }
                            }
                        }

                        Rectangle {
                            visible: conflictCard.ranking.length === 2
                            width: parent.width
                            height: 40
                            color: Theme.withAlpha(Theme.accentDark, 0.1)
                            radius: 8
                            border.color: Theme.accentDark
                            border.width: 1

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                spacing: 8

                                Text {
                                    text: "●"
                                    color: Theme.accentDark
                                    font.pixelSize: 14
                                    anchors.verticalCenter: parent.verticalCenter
                                }

                                Text {
                                    text: conflictCard.ranking[0]
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    font.bold: true
                                    anchors.verticalCenter: parent.verticalCenter
                                }

                                Item { width: 1; height: 1; Layout.fillWidth: true }
                            }
                        }

                        Rectangle {
                            visible: conflictCard.ranking.length === 2
                            width: parent.width
                            height: 38
                            color: altMouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.08) : Theme.withAlpha(Theme.accent, 0)
                            radius: 8
                            border.color: altMouse.containsMouse ? Theme.accent : Theme.textSecondary
                            border.width: 1

                            Behavior on color { ColorAnimation { duration: 150 } }
                            Behavior on border.color { ColorAnimation { duration: 150 } }

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                spacing: 8

                                Text {
                                    text: "○"
                                    color: altMouse.containsMouse ? Theme.accent : Theme.textSecondary
                                    font.pixelSize: 14
                                    anchors.verticalCenter: parent.verticalCenter
                                    Behavior on color { ColorAnimation { duration: 150 } }
                                }

                                Text {
                                    text: conflictCard.ranking[1]
                                    color: altMouse.containsMouse ? Theme.text : Theme.textSecondary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    anchors.verticalCenter: parent.verticalCenter
                                    Behavior on color { ColorAnimation { duration: 150 } }
                                }
                            }

                            MouseArea {
                                id: altMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.moveMod(conflictCard.conflictIndex, 1, 0)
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
                        for (var i = 0; i < root.conflicts.length; i++)
                            prefs.push({ key: root.conflicts[i].preference_key, ranking: root.rankings[i], locked: root.locks[i] })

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

    function show(conflictList) {
        rankings = conflictList.map(function(conflict) { return conflict.ranking })
        locks = conflictList.map(function(conflict) { return conflict.locked })
        conflicts = conflictList
        visible = true
    }
}
