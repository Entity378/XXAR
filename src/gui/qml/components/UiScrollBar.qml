import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

// The pages' scroll bar: an 8 px handle that lights up under the mouse and fades to half while the view rests, over a faint track.
ScrollBar {
    id: bar

    policy: ScrollBar.AsNeeded
    minimumSize: 0.1

    contentItem: Rectangle {
        implicitWidth: 8
        radius: 4
        HoverHandler { id: handleHover }
        color: bar.pressed ? Theme.accent : (handleHover.hovered ? Theme.accentLight : Theme.scrollHandle)
        opacity: bar.active ? 1.0 : 0.5
        Behavior on color { ColorAnimation { duration: 150 } }
        Behavior on opacity { NumberAnimation { duration: 150 } }
    }

    background: Rectangle {
        implicitWidth: 8
        radius: 4
        color: Theme.track
        opacity: 0.3
    }
}
