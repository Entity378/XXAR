import QtQuick 2.15

// Plays a sound of the app's player, and stops it while it plays.
// Its sound is the name audioBrowserBackend.playingSound gives it.
UiIconButton {
    property string sound: ""
    property string playTip: ""
    readonly property bool playing: sound !== "" && audioBrowserBackend.playingSound === sound
    signal playRequested()

    compact: true
    allowDuringWrite: true
    icon: playing ? "stop" : "play"
    tip: playing ? qsTranslate("Application", "Stop") : playTip
    onClicked: playing ? audioBrowserBackend.stop() : playRequested()
}
