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
        if (!view.hasObject || view.properties.copy_count <= 1)
            return ""
        return qsTranslate("Application", "Wwise put this object in %1 banks; an edit goes to all of them.").arg(view.properties.copy_count)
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
            allowDuringWrite: true
            current: view.hasObject ? view.properties.selected : ""
            items: view.hasObject ? view.properties.chips.map(function(chip) { return { key: chip.key, text: chip.label } }) : []
            onPicked: function(key) { hircEditorBackend.setPropertiesTarget(key) }
        }

        Text {
            Layout.fillWidth: true
            visible: view.copiesNote() !== ""
            text: view.copiesNote()
            color: Theme.textMuted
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
