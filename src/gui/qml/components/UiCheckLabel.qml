import QtQuick 2.15
import QtQuick.Controls 2.15
import "../app"

UiCheckBox {
    id: check

    property int fontSize: 12
    property int boxHeight: 26
    // The tick box drawn by default, to size or color it where a check had its own look.
    property alias tick: tickItem
    signal toggledByUser(bool on)

    implicitHeight: boxHeight
    spacing: 6
    padding: 0
    onClicked: toggledByUser(checked)

    indicator: UiTickMark {
        id: tickItem
        x: 0
        y: (check.height - height) / 2
        checked: check.checked
        tickFamily: Theme.fontFamilySymbols
        checkedBorderWidth: 0
    }
    contentItem: Text {
        text: check.text
        leftPadding: check.indicator.width + check.spacing
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: check.fontSize
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
