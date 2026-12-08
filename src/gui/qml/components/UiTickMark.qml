import QtQuick 2.15
import "../app"

// The box of a check drawn as a tick: an outlined square that fills with the accent and shows a tick once checked.
// Its size, fill and tick vary with the place, as each check of the app had its own.
Rectangle {
    id: mark

    property bool checked: false
    property real size: 14
    property color fill: Theme.withAlpha(Theme.accent, 0)
    property color borderColor: Theme.textMuted
    property int tickSize: 11
    property string tickFamily: Qt.application.font.family
    property int fadeDuration: 0
    property int checkedBorderWidth: 1

    width: size
    height: size
    radius: 3
    color: mark.checked ? Theme.accent : mark.fill
    border.color: mark.checked ? Theme.accent : mark.borderColor
    border.width: mark.checked ? mark.checkedBorderWidth : 1
    Behavior on color { ColorAnimation { duration: mark.fadeDuration } }
    Behavior on border.color { ColorAnimation { duration: mark.fadeDuration } }

    Text {
        anchors.centerIn: parent
        text: "✓"
        visible: mark.checked
        color: Theme.textOnAccent
        font.family: mark.tickFamily
        font.pixelSize: mark.tickSize
        font.bold: true
    }
}
