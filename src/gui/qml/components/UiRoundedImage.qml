import QtQuick 2.15
import QtQuick.Effects
import "../app"

// A mod's picture cut to the frame's rounded corners, or the first letter of its name while it has none.
Rectangle {
    id: frame

    property string source: ""
    property string name: ""
    property int initialSize: 36

    color: Theme.thumbnail

    Image {
        id: picture
        anchors.fill: parent
        source: frame.source
        fillMode: Image.PreserveAspectCrop
        smooth: true
        mipmap: true
        visible: false
        layer.enabled: true
    }

    Rectangle {
        id: shape
        anchors.fill: parent
        radius: frame.radius
        visible: false
        layer.enabled: true
    }

    MultiEffect {
        anchors.fill: picture
        source: picture
        maskEnabled: true
        maskSource: shape
        visible: frame.source !== ""
    }

    Text {
        anchors.centerIn: parent
        text: frame.name ? frame.name.charAt(0).toUpperCase() : "M"
        color: Theme.textDescription
        font.family: Theme.fontFamily
        font.pixelSize: frame.initialSize
        visible: frame.source === ""
    }
}
