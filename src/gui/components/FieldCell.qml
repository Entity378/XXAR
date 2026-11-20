import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../qml"

// One field of a grid: its label, then the control under it.
ColumnLayout {
    id: cell

    property string label: ""
    property string tip: ""
    property int labelSize: 11
    default property alias content: holder.data

    spacing: 3
    Layout.preferredWidth: 1
    Layout.minimumWidth: 0

    Item {
        Layout.fillWidth: true
        implicitHeight: 16

        Text {
            id: labelText
            width: parent.width
            anchors.verticalCenter: parent.verticalCenter
            text: cell.label
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: cell.labelSize
            elide: Text.ElideRight
        }
        TipArea { text: cell.tip !== "" ? cell.tip : labelText.truncated ? cell.label : "" }
    }

    Item {
        id: holder
        Layout.fillWidth: true
        implicitHeight: childrenRect.height
        Layout.preferredHeight: childrenRect.height
    }
}
