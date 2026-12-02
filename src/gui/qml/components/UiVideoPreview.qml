import QtQuick 2.15
import "../app"

Item {
    id: root

    property string videoSource: ""
    property bool isVideoMedia: false

    function stopVideo() {}

    Rectangle {
        anchors.fill: parent
        color: Theme.field
        visible: root.isVideoMedia

        Text {
            anchors.centerIn: parent
            text: "\u25B6"
            color: Theme.textSecondary
            font.pixelSize: 20
        }
    }
}
