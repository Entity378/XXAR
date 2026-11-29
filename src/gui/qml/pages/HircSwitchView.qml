import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The open switch: the paths from the values of its groups to what it plays, its transition rules, or the draft's states and triggers.
// Each pane fills the page; the states pane edits groups and triggers that belong to the whole draft, so every switch shows the same ones.
Item {
    id: view

    property string pane: "paths"
    property var advancedOpen: ({})
    readonly property var switchView: hircEditorBackend.switchView
    readonly property var statesView: hircEditorBackend.statesView
    readonly property string switchId: String(switchView.id)
    // The ends a rule can name, made once per publish for every rule card instead of once per card.
    readonly property var ruleEndChoices: [{ text: switchView.any_label || qsTranslate("Application", "Any segment"), value: "any" }]
        .concat((switchView.segments || []).map(function(segment) { return { text: segment.label, value: String(segment.id) } }))
    // How tall a folded rule card is, for the places of the cards never made yet; each folded card made sets it.
    property real ruleHeightGuess: 150

    // Another switch shows every pane from the top.
    onSwitchIdChanged: {
        pathsPane.contentY = 0
        rulesPane.contentY = 0
        statesPane.contentY = 0
    }

    // Each pane scrolls on its own, so scrolling one tab does not move the others.
    // No margins, like the Properties tab: the cards are as wide as the tabs' area, and the thin scroll bar shows over their right edge.
    component PaneScroll: Flickable {
        id: paneScroll
        default property alias content: paneColumn.data
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: paneColumn.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        ColumnLayout {
            id: paneColumn
            width: paneScroll.width
            spacing: 10
        }
    }

    PaneScroll {
        id: pathsPane
        visible: view.pane === "paths"

        Text {
            Layout.fillWidth: true
            visible: view.switchView.regular === false
            text: qsTranslate("Application", "This switch's decision tree has an unusual shape, so its paths stay as the game has them.")
            color: Theme.warningAccent
            font.family: Theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
        HircFieldCard {
            Layout.fillWidth: true
            card: ({ title: qsTranslate("Application", "How it picks"), note: qsTranslate("Application", "The game sets the value of each group; the switch plays what the path of those values leads to, and the best match when no path has them all. With best match the group higher in the list decides first."),
                     fields: view.switchView.settings || [], tables: view.switchView.arguments ? [view.switchView.arguments] : [], charts: [] })
        }
        HircFieldCard {
            Layout.fillWidth: true
            card: ({ title: qsTranslate("Application", "Paths"),
                     note: qsTranslate("Application", "A value is a name, which becomes its id, or the id itself; %1 stands for any value of its group.").arg(qsTranslate("Application", "Anything")),
                     fields: [], tables: view.switchView.paths ? [view.switchView.paths] : [], charts: [] })
        }
        HircFieldCard {
            Layout.fillWidth: true
            card: ({ title: qsTranslate("Application", "Children"), note: qsTranslate("Application", "What the switch can play; open one to edit it."),
                     fields: [], tables: view.switchView.children_table ? [view.switchView.children_table] : [], charts: [] })
        }
        UiSmallButton {
            visible: view.switchView.can_add_music === true
            text: qsTranslate("Application", "+ New music…")
            onClicked: addWemOverlay.openForMusic(view.switchId)
        }
    }

    PaneScroll {
        id: rulesPane
        visible: view.pane === "trans"

        // The rules sit on a dark card like the other tabs' cards, as they sit on the dark panel of a playlist.
        UiCard {
            Layout.fillWidth: true
            title: qsTranslate("Application", "Transition rules")
            note: qsTranslate("Application", "When the values of the groups lead the switch to another child, a rule sets how the playing one leaves and how the next one enters.")

            // A rule has its place from the start, and its card is made only while the place is near the view.
            // A switch of many rules then opens with its first cards, and a publish refreshes only the cards made.
            Repeater {
                model: view.pane === "trans" ? (view.switchView.rules || []).length : 0

                Item {
                    id: ruleSlot
                    readonly property var rule: (view.switchView.rules || [])[index] || ({})
                    readonly property var ruleId: rule.id
                    property bool made: false
                    // The place keeps the height of its card once the card goes, so nothing under it moves.
                    property real madeHeight: view.ruleHeightGuess
                    Layout.fillWidth: true
                    Layout.preferredHeight: ruleLoader.item ? ruleLoader.item.implicitHeight : madeHeight

                    // A card is made within half a view of the view and goes past two views, so scrolling back and forth does not remake it.
                    // A place still at 0 has not been laid out under the card's title yet, so it is measured once it moves.
                    function placeCard() {
                        if (!rulesPane.visible || y <= 0)
                            return
                        var top = mapToItem(rulesPane.contentItem, 0, 0).y
                        var viewTop = rulesPane.contentY, viewBottom = rulesPane.contentY + rulesPane.height
                        if (!made)
                            made = top + height > viewTop - rulesPane.height / 2 && top < viewBottom + rulesPane.height / 2
                        else if ((top + height < viewTop - 2 * rulesPane.height || top > viewBottom + 2 * rulesPane.height) && !holdsFocus())
                            made = false
                    }

                    // The card being typed in stays, so what is typed is never dropped by a scroll.
                    function holdsFocus() {
                        for (var item = Window.activeFocusItem; item; item = item.parent) {
                            if (item === ruleSlot)
                                return true
                        }
                        return false
                    }

                    // Another rule in this place, as after a move, gets a card of its own, so what was typed in the old card goes with it.
                    onRuleIdChanged: {
                        if (ruleLoader.item !== null) {
                            ruleLoader.active = false
                            ruleLoader.active = Qt.binding(function() { return ruleSlot.made })
                        }
                    }
                    onYChanged: placeCard()

                    Connections {
                        target: rulesPane
                        function onContentYChanged() { ruleSlot.placeCard() }
                        function onHeightChanged() { ruleSlot.placeCard() }
                        function onVisibleChanged() { ruleSlot.placeCard() }
                    }

                    Loader {
                        id: ruleLoader
                        anchors.left: parent.left
                        anchors.right: parent.right
                        active: ruleSlot.made
                        sourceComponent: HircRuleCard {
                            rule: ruleSlot.rule
                            playlistView: view.switchView
                            endChoices: view.ruleEndChoices
                            advancedOpen: view.advancedOpen["rule-" + view.switchView.id + "-" + ruleSlot.ruleId] === true
                            onAdvancedToggled: function(open) { view.advancedOpen = Object.assign({}, view.advancedOpen, { ["rule-" + view.switchView.id + "-" + ruleSlot.ruleId]: open }) }
                            // A folded card also tells the places of the cards never made how tall they will be.
                            onImplicitHeightChanged: {
                                ruleSlot.madeHeight = implicitHeight
                                if (!advancedOpen)
                                    view.ruleHeightGuess = implicitHeight
                            }
                        }
                    }
                }
            }

            UiSmallButton {
                text: qsTranslate("Application", "+ Add a rule")
                onClicked: hircEditorBackend.addRule()
            }
        }
    }

    PaneScroll {
        id: statesPane
        visible: view.pane === "states"

        HircFieldCard {
            Layout.fillWidth: true
            card: ({ title: qsTranslate("Application", "State groups of your own"),
                     note: qsTranslate("Application", "Groups the game doesn't have. Add one to the switch's groups in Paths, set it with a trigger, and Apply adds it to every Init bank. A renamed group keeps its id, and a renamed state takes the one of its new name, with the paths and triggers that use it."),
                     fields: [], tables: view.statesView.groups ? [view.statesView.groups] : [], charts: [] })
        }
        HircFieldCard {
            Layout.fillWidth: true
            card: ({ title: qsTranslate("Application", "Triggers"),
                     note: qsTranslate("Application", "When the game posts the event, the state changes too. Write the event as the game names it; one that no bank has is made next to an event that is there. A trigger adds its Set State after what the event already does, in every bank that has the event."),
                     fields: [], tables: view.statesView.triggers ? [view.statesView.triggers] : [], charts: [] })
        }
    }
}
