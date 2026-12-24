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

        UiSvgIcon {
            anchors.centerIn: parent
            width: 20
            height: 20
            name: "play"
            color: Theme.textSecondary
        }
    }
}
