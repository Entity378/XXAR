import QtQuick 2.15
import QtQuick.Effects
import "../app"

// The frame an overlay dialog shares: a fading backdrop and a card that grows in when visible turns true, and fades out on hide().
// Esc and a click outside the card call dismissed(), which a dialog answers as its own cancel.
Item {
    id: overlay

    property bool closing: false
    property real cardWidth: Math.min(500, width - 40)
    property real cardHeight: 0
    property int cardRadius: 20
    property color cardBorderColor: Theme.border
    property int cardBorderWidth: 1
    property bool backdropGradient: true
    // A drop shadow under the card, which only the GameBanana mod dialog has.
    property bool cardShadow: false
    default property alias cardContent: card.data
    signal dismissed()

    visible: false
    anchors.fill: parent
    z: 2000

    function hide() {
        closing = true
        hideTimer.start()
    }

    // A Connections, so a dialog with its own onVisibleChanged still takes the focus that brings it Esc.
    Connections {
        target: overlay
        function onVisibleChanged() {
            if (overlay.visible)
                overlay.forceActiveFocus()
        }
    }
    Keys.onEscapePressed: overlay.dismissed()

    Timer {
        id: hideTimer
        interval: 200
        onTriggered: {
            overlay.visible = false
            overlay.closing = false
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.withAlpha(Theme.shadow, 0.5)
        opacity: !overlay.closing && overlay.visible ? 1.0 : 0.0
        Behavior on opacity { NumberAnimation { duration: 200 } }

        UiBackdropGradient { visible: overlay.backdropGradient }

        UiOverlayBackdropMouseArea {
            dialog: card
            onClickedOutside: overlay.dismissed()
        }
    }

    Rectangle {
        id: card
        width: overlay.cardWidth
        height: overlay.cardHeight
        anchors.centerIn: parent
        color: Theme.page
        radius: overlay.cardRadius
        border.color: overlay.cardBorderColor
        border.width: overlay.cardBorderWidth
        scale: !overlay.closing && overlay.visible ? 1.0 : 0.9
        opacity: !overlay.closing && overlay.visible ? 1.0 : 0.0
        Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
        Behavior on opacity { NumberAnimation { duration: 200 } }

        layer.enabled: overlay.cardShadow
        layer.effect: MultiEffect {
            shadowEnabled: true
            shadowHorizontalOffset: 0
            shadowVerticalOffset: 8
            shadowBlur: 1.00
            shadowColor: Theme.withAlpha(Theme.shadow, 0.63)
        }
    }
}
