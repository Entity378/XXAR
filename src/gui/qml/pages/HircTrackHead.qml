import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Rectangle {
    id: head

    property var track: ({})
    property int trackCount: 1
    property bool muted: false
    property bool soloed: false
    property int subtrackChoice: 0
    readonly property bool hasSubtracks: (track.nsub || 1) > 1
    readonly property real pickerHeight: hasSubtracks ? picker.implicitHeight + 4 : 0
    readonly property string sizeLevel: height >= 102 + pickerHeight ? "full" : height >= 82 + pickerHeight ? "medium" : height >= 60 + pickerHeight ? "compact" : "tiny"
    readonly property bool pickerShown: picker.visible
    readonly property real subtrackUnit: hasSubtracks ? (width - 20 - 4 * track.nsub) / (track.nsub + 2) : 0
    signal subtrackPicked(int choice)
    signal muteToggled()
    signal soloToggled()
    signal replaceRequested()
    signal menuRequested(Item anchor)
    signal volumeMoved(real value)
    signal volumeCommitted(real value)

    color: Theme.window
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
                Layout.fillWidth: true
                text: qsTranslate("Application", "Track %1").arg(String(head.track.id)) + (head.track.type ? "  <font color='" + Theme.warning + "' size='1'>" + head.track.type_name + (head.hasSubtracks ? " ×" + head.track.nsub : "") + "</font>" : "")
                textFormat: Text.StyledText
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 13
                elide: Text.ElideRight
            }
            UiGlyphButton {
                id: moreButton
                Layout.preferredWidth: 22
                Layout.preferredHeight: 22
                iconName: "more"
                buttonRadius: 8
                buttonColor: Theme.withAlpha(Theme.editorButton, 0)
                hoverColor: Theme.editorButton
                textColor: hovered ? Theme.text : Theme.textMuted
                onClicked: head.menuRequested(moreButton)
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

        RowLayout {
            visible: head.sizeLevel !== "tiny"
            Layout.fillWidth: true
            spacing: 4
            PanelButton {
                text: qsTranslate("Application", "Mute")
                checked: head.muted
                checkedColor: Theme.warning
                checkedTextColor: Theme.textOnAccent
                tip: qsTranslate("Application", "Changes only what you hear in XXAR, not the mod")
                onClicked: head.muteToggled()
            }
            PanelButton {
                visible: head.trackCount > 1
                text: qsTranslate("Application", "Solo")
                checked: head.soloed
                tip: qsTranslate("Application", "Changes only what you hear in XXAR, not the mod")
                onClicked: head.soloToggled()
            }
            PanelButton {
                text: qsTranslate("Application", "Replace…")
                allowDuringWrite: false
                enabled: head.track.takes_audio === true
                opacity: enabled ? 1 : 0.5
                onClicked: head.replaceRequested()
            }
        }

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
            UiSlider {
                id: volume
                trackColor: Theme.editorBorder
                handleSize: 12
                handlePressedColor: Theme.accentLight
                Layout.fillWidth: true
                Layout.preferredHeight: 18
                from: Math.min(-24, head.track.vol || 0)
                to: Math.max(12, head.track.vol || 0)
                stepSize: 0.5
                value: head.track.vol === null || head.track.vol === undefined ? 0 : head.track.vol
                onMoved: head.volumeMoved(value)
                onPressedChanged: if (!pressed) head.volumeCommitted(value)
                UiTipArea {
                    text: volume.pressed ? "" : qsTranslate("Application", "The track's volume in the mod, the same as Volume (dB) below")
                    hoverSource: volume
                }
            }
            Text {
                Layout.preferredWidth: 52
                horizontalAlignment: Text.AlignRight
                text: !volume.pressed && (head.track.vol === null || head.track.vol === undefined) ? qsTranslate("Application", "none")
                      : (volume.value > 0 ? "+" : "") + Number(volume.value).toFixed(1) + " dB"
                color: Theme.text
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
        allowDuringWrite: true
    }
}
