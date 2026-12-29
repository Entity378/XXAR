import QtQuick 2.15
import "../app"

// A check with the large tick: a filled 20 px box, 8 px from the label.
UiCheckLabel {
    fontSize: Theme.fontSizeSmall
    boxHeight: 20
    spacing: 8
    tick.size: 20
    tick.radius: 4
    tick.fill: Theme.card
    tick.borderColor: Theme.textSecondary
    tick.tickSize: 16
    tick.fadeDuration: 100
    tick.checkedBorderWidth: 1
}
