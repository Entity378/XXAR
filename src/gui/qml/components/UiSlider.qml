import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

// A slider with a thin track that fills with the accent up to a round handle.
// It locks itself while a game-file write runs, unless allowDuringWrite is set.
Slider {
    id: control

    property bool allowDuringWrite: false
    readonly property bool writeLocked: !allowDuringWrite && gameWriteState.busy
    property color trackColor: Theme.card
    property color fillColor: Theme.accent
    property real fillOpacity: 1.0
    property real handleSize: 14
    property color handlePressedColor: Theme.accentDark
    // How far the handle may ride past each end of the track, as the UI scale's does by half its width.
    property real handleOverhang: 0

    opacity: writeLocked ? 0.55 : 1.0
    Keys.onPressed: (event) => { event.accepted = control.writeLocked }

    background: Rectangle {
        x: control.leftPadding
        y: control.topPadding + control.availableHeight / 2 - height / 2
        width: control.availableWidth
        height: 4
        radius: 2
        color: control.trackColor

        Rectangle {
            width: control.visualPosition * parent.width
            height: parent.height
            radius: 2
            color: control.fillColor
            opacity: control.fillOpacity
        }
    }

    handle: Rectangle {
        x: control.leftPadding + control.visualPosition * (control.availableWidth - width + 2 * control.handleOverhang) - control.handleOverhang
        y: control.topPadding + control.availableHeight / 2 - height / 2
        width: control.handleSize
        height: control.handleSize
        radius: width / 2
        color: control.pressed ? control.handlePressedColor : control.fillColor
        Behavior on color { ColorAnimation { duration: 100 } }
    }

    UiWriteLock { active: control.writeLocked }
}
