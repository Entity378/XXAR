import QtQuick 2.15
import QtQuick.Layouts 1.15

// A grid of fields that fits as many columns of at least minCell as its width allows.
GridLayout {
    id: grid

    property int minCell: 130
    property int fixedColumns: 0

    columns: fixedColumns > 0 ? fixedColumns : Math.max(1, Math.floor((width + columnSpacing) / (minCell + columnSpacing)))
    columnSpacing: 10
    rowSpacing: 8
}
