import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Item {
    id: view

    readonly property var properties: hircEditorBackend.propertiesView
    readonly property bool hasObject: properties && properties.id !== undefined
    readonly property string shownObject: hasObject ? properties.selected + ":" + properties.id : ""
    onShownObjectChanged: cardsScroll.contentY = 0

    function copiesNote() {
        if (!view.hasObject)
            return ""
        var parts = []
        if (view.properties.copy_count > 1)
            parts.push(qsTranslate("Application", "Wwise put this object in %1 banks; an edit goes to all of them.").arg(view.properties.copy_count))
        if (view.properties.override_pck !== "")
            parts.push(qsTranslate("Application", "The game loads this bank from %1 instead, so an edit here is not heard.").arg(view.properties.override_pck))
        else if (view.properties.overridden_count === 1)
            parts.push(qsTranslate("Application", "1 of those banks is loaded from Patch.pck instead: that copy keeps the game's values."))
        else if (view.properties.overridden_count > 1)
            parts.push(qsTranslate("Application", "%1 of those banks are loaded from Patch.pck instead: those copies keep the game's values.").arg(view.properties.overridden_count))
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

        UiPillTabs {
            Layout.alignment: Qt.AlignLeft
            visible: view.hasObject && view.properties.chips.length > 1
            current: view.hasObject ? view.properties.selected : ""
            items: view.hasObject ? view.properties.chips.map(function(chip) { return { key: chip.key, text: chip.label } }) : []
            onPicked: function(key) { hircEditorBackend.setPropertiesTarget(key) }
        }

        Text {
            Layout.fillWidth: true
            visible: view.copiesNote() !== ""
            text: view.copiesNote()
            color: view.hasObject && (view.properties.override_pck !== "" || view.properties.overridden_count > 0) ? Theme.warning : Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        UiScrollColumn {
            id: cardsScroll
            Layout.fillWidth: true
            Layout.fillHeight: true

            Repeater {
                model: view.hasObject ? view.properties.cards : []
                HircFieldCard {
                    Layout.fillWidth: true
                    card: modelData
                }
            }
        }
    }
}
