import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

// A column of the HIRC editor that scrolls: as wide as its view, with a scroll bar only when the content is taller.
Flickable {
    id: scroll

    property alias spacing: column.spacing
    default property alias content: column.data

    clip: true
    contentWidth: width
    contentHeight: column.implicitHeight
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

    ColumnLayout {
        id: column
        width: scroll.width
        spacing: 10
    }
}
