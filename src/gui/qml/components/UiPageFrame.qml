import QtQuick 2.15
import "../app"

// The frame of a page: the frame color 15 px inside the page's area, then the page color 15 px further in.
// What the page holds goes into the inner rectangle.
Rectangle {
    id: frame

    default property alias content: page.data

    anchors.fill: parent
    anchors.margins: 15
    color: Theme.frame
    radius: Theme.radiusLarge

    Rectangle {
        id: page
        anchors.fill: parent
        anchors.margins: 15
        color: Theme.page
        radius: frame.radius
    }
}
