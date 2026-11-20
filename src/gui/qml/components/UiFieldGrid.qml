import QtQuick 2.15
import QtQuick.Layouts 1.15

GridLayout {
    property int minCell: 130
    property int fixedColumns: 0

    columns: fixedColumns > 0 ? fixedColumns : Math.max(1, Math.floor((width + columnSpacing) / (minCell + columnSpacing)))
    columnSpacing: 10
    rowSpacing: 8
}
