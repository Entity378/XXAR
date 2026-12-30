import QtQuick 2.15
import "../app"

// A short label in a pill, in the accent when it marks something and grey otherwise.
Rectangle {
    id: pill

    property string text: ""
    property bool accented: false

    height: 28
    radius: height / 2
    color: accented ? Theme.accentWash : Theme.inset

    Text {
        anchors.centerIn: parent
        text: pill.text
        color: pill.accented ? Theme.textAccent : Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 12
    }
}
