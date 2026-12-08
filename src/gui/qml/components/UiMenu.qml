import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Effects
import "../app"

Menu {
    id: control

    // Without this the first and last rows bleed into the panel's rounded corners.
    topPadding: Theme.spacingSmall
    bottomPadding: Theme.spacingSmall
    leftPadding: 6
    rightPadding: 6

    background: Rectangle {
        implicitWidth: 200
        color: Theme.page
        border.color: Theme.card
        border.width: 1
        radius: Theme.radiusSmall

        layer.enabled: true
        layer.effect: MultiEffect {
            shadowEnabled: true
            shadowHorizontalOffset: 0
            shadowVerticalOffset: 4
            shadowBlur: 0.75
            shadowColor: Theme.withAlpha(Theme.shadow, 0.5)
        }
    }

    Component.onCompleted: {
        for (var i = 0; i < count; i++) {
            var item = itemAt(i)
            if (item && item.toString().indexOf("MenuSeparator") >= 0) {
                item.topPadding = Theme.spacingSmall
                item.bottomPadding = Theme.spacingSmall
                item.contentItem.implicitHeight = 1
                item.contentItem.implicitWidth = 200
                item.contentItem.color = Theme.card
            }
        }
    }
}
