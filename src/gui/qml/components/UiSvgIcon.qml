import QtQuick 2.15
import QtQuick.Controls.impl
import "../app"

Item {
    id: icon

    property string name: ""
    property color color: Theme.text

    implicitWidth: 16
    implicitHeight: 16

    IconImage {
        anchors.centerIn: parent
        width: Math.min(icon.width, icon.height)
        height: width
        visible: icon.name !== ""
        sourceSize: Qt.size(width, height)
        source: icon.name !== "" ? Theme.asset(icon.name + ".svg") : ""
        color: icon.color
    }
}
