import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The head of a track: its name and type, then the lines that fit its height (source, Mute and Solo, volume).
Rectangle {
    id: head

    property var track: ({})
    property int trackCount: 1
    property bool muted: false
    property bool soloed: false
    property string sizeLevel: "full"
    signal muteToggled()
    signal soloToggled()
    signal replaceRequested()
    signal menuRequested(Item anchor)
    signal volumeMoved(real value)
    signal volumeCommitted(real value)

    color: Theme.surfaceDark
    clip: true

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 10
        anchors.rightMargin: 10
        anchors.topMargin: head.sizeLevel === "tiny" ? 1 : 6
        anchors.bottomMargin: head.sizeLevel === "tiny" ? 1 : 6
        spacing: 4

        RowLayout {
            Layout.fillWidth: true
            Layout.alignment: head.sizeLevel === "tiny" ? Qt.AlignVCenter : Qt.AlignTop
            spacing: 6
            Text {
                id: nameText
                Layout.fillWidth: true
                text: qsTranslate("Application", "Track %1").arg(head.track.id) + (head.track.type ? "  <font color='#ffd166' size='1'>" + head.track.type_name + " ×" + head.track.nsub + "</font>" : "")
                textFormat: Text.StyledText
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 13
                elide: Text.ElideRight
            }
            Rectangle {
                id: moreButton
                Layout.preferredWidth: 22
                Layout.preferredHeight: 22
                radius: 8
                color: moreMouse.containsMouse ? Theme.raisedColorLight : "transparent"
                Text {
                    anchors.centerIn: parent
                    text: "⋯"
                    color: moreMouse.containsMouse ? Theme.textPrimary : Theme.textMuted
                    font.family: Theme.fontFamilySymbols
                    font.pixelSize: 15
                }
                UiMouseArea {
                    id: moreMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    dimParentWhileLocked: false
                    cursorShape: Qt.PointingHandCursor
                    onClicked: head.menuRequested(moreButton)
                }
            }
        }

        Text {
            id: sourceText
            visible: head.sizeLevel === "full"
            Layout.fillWidth: true
            text: head.track.src_label || ""
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 11
            elide: Text.ElideRight
            UiTipArea { text: sourceText.truncated ? sourceText.text : "" }
        }

        Row {
            visible: head.sizeLevel !== "tiny"
            spacing: 4
            UiToggleButton {
                text: qsTranslate("Application", "Mute")
                checked: head.muted
                checkedColor: Theme.warningAccent
                checkedTextColor: Theme.textOnAccent
                onClicked: head.muteToggled()
            }
            UiToggleButton {
                visible: head.trackCount > 1
                text: qsTranslate("Application", "Solo")
                checked: head.soloed
                onClicked: head.soloToggled()
            }
            UiToggleButton {
                text: qsTranslate("Application", "Replace…")
                allowDuringWrite: false
                onClicked: head.replaceRequested()
            }
        }

        RowLayout {
            visible: head.sizeLevel === "full" || head.sizeLevel === "medium"
            Layout.fillWidth: true
            spacing: 6
            Text {
                text: qsTranslate("Application", "Vol")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: 11
            }
            Slider {
                id: volume
                Layout.fillWidth: true
                Layout.preferredHeight: 18
                from: -24
                to: 12
                stepSize: 0.5
                value: head.track.vol === null || head.track.vol === undefined ? 0 : head.track.vol
                onMoved: head.volumeMoved(value)
                onPressedChanged: if (!pressed) head.volumeCommitted(value)
                // Like the XXAR inputs, the slider stays still while game files are being written.
                UiWriteLock { active: gameWriteState.busy }
                background: Rectangle {
                    x: volume.leftPadding
                    y: volume.topPadding + volume.availableHeight / 2 - height / 2
                    width: volume.availableWidth
                    height: 4
                    radius: 2
                    color: Theme.lineColorLight
                    Rectangle {
                        width: volume.visualPosition * parent.width
                        height: parent.height
                        radius: 2
                        color: Theme.primaryAccent
                    }
                }
                handle: Rectangle {
                    x: volume.leftPadding + volume.visualPosition * (volume.availableWidth - width)
                    y: volume.topPadding + volume.availableHeight / 2 - height / 2
                    width: 12
                    height: 12
                    radius: 6
                    color: volume.pressed ? Theme.accentLight : Theme.primaryAccent
                }
            }
            Text {
                Layout.preferredWidth: 52
                horizontalAlignment: Text.AlignRight
                text: (volume.value > 0 ? "+" : "") + Number(volume.value).toFixed(1) + " dB"
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 11
            }
        }

        Item { Layout.fillHeight: true }
    }
}
