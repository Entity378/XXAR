import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

// A column that scrolls: as wide as its view, with a scroll bar only when the content is taller.
Flickable {
    id: scroll

    property alias spacing: column.spacing
    property real minimumColumnHeight: 0
    default property alias content: column.data

    clip: true
    contentWidth: width
    contentHeight: column.height
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

    ColumnLayout {
        id: column
        width: scroll.width
        height: Math.max(implicitHeight, scroll.minimumColumnHeight)
        spacing: 10
    }
}
