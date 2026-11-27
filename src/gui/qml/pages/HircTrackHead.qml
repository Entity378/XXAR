import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The head of a track: its name and type, then the lines that fit its height (source, buttons, subtrack, volume).
Rectangle {
    id: head

    property var track: ({})
    property int trackCount: 1
    property bool muted: false
    property bool soloed: false
    property int subtrackChoice: 0
    readonly property bool hasSubtracks: (track.nsub || 1) > 1
    // The subtrack picker is a line of its own, so a track with subtracks needs that much more height at every size.
    readonly property real pickerHeight: hasSubtracks ? picker.implicitHeight + 4 : 0
    readonly property string sizeLevel: height >= 102 + pickerHeight ? "full" : height >= 82 + pickerHeight ? "medium" : height >= 60 + pickerHeight ? "compact" : "tiny"
    readonly property bool pickerShown: picker.visible
    // Each subtrack button takes one share of the row and Game two, so up to six subtracks fit.
    readonly property real subtrackUnit: hasSubtracks ? (width - 20 - 4 * track.nsub) / (track.nsub + 2) : 0
    signal subtrackPicked(int choice)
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
        anchors.leftMargin: 12
        anchors.rightMargin: 12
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
                text: qsTranslate("Application", "Track %1").arg(String(head.track.id)) + (head.track.type ? "  <font color='#ffd166' size='1'>" + head.track.type_name + (head.hasSubtracks ? " ×" + head.track.nsub : "") + "</font>" : "")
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

        // As in Audacity's track panel, each row of buttons shares out the whole width of the head.
        RowLayout {
            visible: head.sizeLevel !== "tiny"
            Layout.fillWidth: true
            spacing: 4
            PanelButton {
                text: qsTranslate("Application", "Mute")
                checked: head.muted
                checkedColor: Theme.warningAccent
                checkedTextColor: Theme.textOnAccent
                onClicked: head.muteToggled()
            }
            PanelButton {
                visible: head.trackCount > 1
                text: qsTranslate("Application", "Solo")
                checked: head.soloed
                onClicked: head.soloToggled()
            }
            PanelButton {
                text: qsTranslate("Application", "Replace…")
                allowDuringWrite: false
                onClicked: head.replaceRequested()
            }
        }

        // The subtrack the player plays on every pass, or Game for a pick at every pass as the game makes it.
        RowLayout {
            id: picker
            visible: head.hasSubtracks && head.sizeLevel !== "tiny"
            Layout.fillWidth: true
            spacing: 4
            Repeater {
                model: head.hasSubtracks ? head.track.nsub : 0
                PanelButton {
                    Layout.fillWidth: false
                    Layout.preferredWidth: head.subtrackUnit
                    text: String(index + 1)
                    checked: head.subtrackChoice === index
                    tip: qsTranslate("Application", "Play subtrack %1 on every pass").arg(index + 1)
                    onClicked: head.subtrackPicked(index)
                }
            }
            PanelButton {
                Layout.fillWidth: false
                Layout.preferredWidth: head.subtrackUnit * 2
                text: qsTranslate("Application", "Game")
                checked: head.subtrackChoice === -1
                tip: qsTranslate("Application", "Pick a subtrack at every pass as the game does: Random at random, Sequence in order, Switch the one of the default state")
                onClicked: head.subtrackPicked(-1)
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
                // Like the XXAR inputs, the slider dims and takes neither the mouse nor the keys while game files are being written.
                readonly property bool writeLocked: gameWriteState.busy
                opacity: writeLocked ? 0.55 : 1.0
                Keys.onPressed: (event) => { event.accepted = volume.writeLocked }
                UiWriteLock { active: volume.writeLocked }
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
                // A track the game gives no Volume says so, as its Properties do, until the slider moves.
                text: !volume.pressed && (head.track.vol === null || head.track.vol === undefined) ? qsTranslate("Application", "none")
                      : (volume.value > 0 ? "+" : "") + Number(volume.value).toFixed(1) + " dB"
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 11
            }
        }

        Item { Layout.fillHeight: true }
    }

    component PanelButton: UiToggleButton {
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: 0
        radius: 5
        sidePadding: 4
    }
}
