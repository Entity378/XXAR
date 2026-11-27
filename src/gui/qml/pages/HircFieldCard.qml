import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

UiCard {
    id: fieldCard

    property var card: ({})

    title: card.title || ""
    note: card.note || ""

    UiFieldGrid {
        id: fieldGrid
        Layout.fillWidth: true
        visible: (fieldCard.card.fields || []).length > 0
        minCell: 210
        columnSpacing: 16
        rowSpacing: 10
        Repeater {
            model: fieldCard.card.fields || []
            HircFieldCell {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                entry: modelData
            }
        }
        // A card with fewer fields than columns fills the rest of its row with empty cells, so its fields stay one column wide like the other cards'.
        Repeater {
            model: Math.max(0, fieldGrid.columns - (fieldCard.card.fields || []).length)
            Item {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
            }
        }
    }

    // A table stays while the card keeps as many of them, so a new publish only gives it its new rows.
    Repeater {
        model: (fieldCard.card.tables || []).length
        HircFieldTable {
            Layout.fillWidth: true
            Layout.topMargin: 4
            entry: fieldCard.card.tables[index] || ({})
        }
    }

    GridLayout {
        Layout.fillWidth: true
        Layout.topMargin: 4
        visible: (fieldCard.card.charts || []).length > 0
        columns: Math.max(1, Math.floor((width + 16) / (300 + 16)))
        columnSpacing: 16
        rowSpacing: 10
        Repeater {
            model: fieldCard.card.charts || []
            UiCurveChart {
                Layout.fillWidth: true
                Layout.preferredHeight: 150
                name: (fieldCard.card.charts || []).length > 1 ? modelData.name : ""
                unit: modelData.unit
                points: modelData.points
                xLabel: modelData.x_label || ""
            }
        }
    }
}
