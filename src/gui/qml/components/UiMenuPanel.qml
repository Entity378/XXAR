import QtQuick 2.15
import QtQuick.Effects
import "../app"

// The panel behind the pages' menus and drop-down lists, in the window color with a faint border and a shadow below it.
Rectangle {
    color: Theme.window
    radius: Theme.radiusMedium
    border.color: Theme.withAlpha(Theme.text, 0.1)
    border.width: 1

    layer.enabled: true
    layer.effect: MultiEffect {
        shadowEnabled: true
        shadowHorizontalOffset: 0
        shadowVerticalOffset: 4
        shadowBlur: 0.50
        shadowColor: Theme.withAlpha(Theme.shadow, 0.5)
    }
}
