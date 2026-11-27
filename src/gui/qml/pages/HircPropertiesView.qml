import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The Properties tab of the open page: the objects it can show as chips, then the picked one's cards.
Item {
    id: view

    readonly property var props: hircEditorBackend.propertiesView
    readonly property bool hasObject: props && props.id !== undefined
    // Another object, or another chip of the same page, shows its cards from the top.
    readonly property string shownObject: hasObject ? props.selected + ":" + props.id : ""
    onShownObjectChanged: cardsScroll.contentY = 0

    function copiesNote() {
        if (!view.hasObject)
            return ""
        var parts = []
        if (view.props.copy_count > 1)
            parts.push(qsTranslate("Application", "Wwise put this object in %1 banks; an edit goes to all of them.").arg(view.props.copy_count))
        if (view.props.override_pck !== "")
            parts.push(qsTranslate("Application", "The game loads this bank from %1 instead, so an edit here is not heard.").arg(view.props.override_pck))
        else if (view.props.overridden_count === 1)
            parts.push(qsTranslate("Application", "1 of those banks is loaded from Patch.pck instead: that copy keeps the game's values."))
        else if (view.props.overridden_count > 1)
            parts.push(qsTranslate("Application", "%1 of those banks are loaded from Patch.pck instead: those copies keep the game's values.").arg(view.props.overridden_count))
        return parts.join(" ")
    }

    Text {
        anchors.centerIn: parent
        visible: !view.hasObject
        text: qsTranslate("Application", "Nothing to show here.")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 14
    }

    ColumnLayout {
        anchors.fill: parent
        visible: view.hasObject
        spacing: 8

        // A page that stands for one object only, like a switch, has nothing to pick, and its title already names it.
        // The objects to pick look like the tabs of a playlist's pane, a second level under the page's tabs.
        UiPillTabs {
            Layout.alignment: Qt.AlignLeft
            visible: view.hasObject && view.props.chips.length > 1
            current: view.hasObject ? view.props.selected : ""
            items: view.hasObject ? view.props.chips.map(function(chip) { return { key: chip.key, text: chip.label } }) : []
            onPicked: function(key) { hircEditorBackend.setPropsTarget(key) }
        }

        Text {
            Layout.fillWidth: true
            visible: view.copiesNote() !== ""
            text: view.copiesNote()
            color: view.hasObject && (view.props.override_pck !== "" || view.props.overridden_count > 0) ? Theme.warningAccent : Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        Flickable {
            id: cardsScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: cardsColumn.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            ColumnLayout {
                id: cardsColumn
                width: cardsScroll.width
                spacing: 10

                Repeater {
                    model: view.hasObject ? view.props.cards : []
                    HircFieldCard {
                        Layout.fillWidth: true
                        card: modelData
                    }
                }
            }
        }
    }
}
