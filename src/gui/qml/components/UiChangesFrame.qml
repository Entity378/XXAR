import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"

// What the two Show Changes windows have around their list: the title with the search, the column titles, the counts and the buttons.
ColumnLayout {
    id: frame

    property string countText: ""
    property string searchText: ""
    property string searchPlaceholder: ""
    // Each column has a label and a columnWidth, and is either centered or starts after its leftPadding.
    property var columns: []
    property int rowPadding: 14
    property int columnGap: 10
    property int changesCount: 0
    property int inGameCount: 0
    property bool changesInGame: false
    property alias applyButton: applyButtonItem
    default property alias list: listArea.data
    signal closeRequested()
    signal applyRequested()
    signal removeRequested()

    spacing: 12

    function matches(text) {
        var query = searchText.trim().toLowerCase()
        return text.toLowerCase().includes(query)
    }

    RowLayout {
        Layout.fillWidth: true
        Layout.preferredHeight: 30
        spacing: 8

        Text {
            text: qsTranslate("Application", "Current Changes")
            color: Theme.accent
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeNormal
            font.bold: true
        }
        Text {
            text: frame.countText
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeNormal
        }
        Item { Layout.fillWidth: true }
        UiTextBox {
            id: searchBox
            visible: frame.changesCount > 6 || frame.searchText !== ""
            Layout.preferredWidth: 280
            boxHeight: 30
            allowDuringWrite: true
            placeholder: frame.searchPlaceholder
            value: frame.searchText
            Connections {
                target: searchBox.input
                function onTextEdited() { frame.searchText = searchBox.text }
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 32
        color: Theme.window
        radius: 6

        Row {
            x: frame.rowPadding
            height: parent.height
            spacing: frame.columnGap

            Repeater {
                model: frame.columns
                Text {
                    width: modelData.columnWidth
                    height: parent.height
                    leftPadding: modelData.leftPadding || 0
                    text: modelData.label
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    font.bold: true
                    verticalAlignment: Text.AlignVCenter
                    horizontalAlignment: modelData.centered ? Text.AlignHCenter : Text.AlignLeft
                    elide: Text.ElideRight
                }
            }
        }
    }

    ColumnLayout {
        id: listArea
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: frame.spacing
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8

        Text {
            visible: frame.changesCount > 0
            text: {
                var staged = frame.changesCount - frame.inGameCount
                var inGameText = frame.inGameCount === 1 ? qsTranslate("Application", "1 in game") : qsTranslate("Application", "%1 in game").arg(frame.inGameCount)
                var stagedText = staged === 1 ? qsTranslate("Application", "1 staged") : qsTranslate("Application", "%1 staged").arg(staged)
                return inGameText + " · " + stagedText
            }
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fontSizeSmall
        }
        Item { Layout.fillWidth: true }
        UiButton {
            text: qsTranslate("Application", "Remove from Game")
            visible: frame.changesInGame
            buttonColor: Theme.accentDisabled
            hoverColor: Theme.accentDisabledHover
            pressedColor: Theme.accentDisabledPressed
            textColor: Theme.text
            onClicked: {
                frame.closeRequested()
                frame.removeRequested()
            }
        }
        UiButton {
            id: applyButtonItem
            text: qsTranslate("Application", "Apply Changes")
            onClicked: {
                frame.closeRequested()
                frame.applyRequested()
            }
        }
        UiButton {
            allowDuringWrite: true
            text: qsTranslate("Application", "Close")
            onClicked: frame.closeRequested()
        }
    }
}
