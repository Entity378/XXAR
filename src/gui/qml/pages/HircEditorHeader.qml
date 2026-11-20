import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The playlist's name, then where it lives in the order of the music list, each step revealing its row there.
Item {
    id: head

    property bool narrow: false
    readonly property var playlist: hircEditorBackend.playlist
    signal reveal(string kind)
    signal siblingsMenu(Item anchor)

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 4
        anchors.rightMargin: 4
        spacing: 12

        Text {
            id: title
            Layout.maximumWidth: implicitWidth
            Layout.fillWidth: true
            Layout.minimumWidth: 60
            text: head.playlist.name || ""
            color: Theme.textPrimary
            font.family: Theme.fontFamilyTitle
            font.pixelSize: 19
            elide: Text.ElideRight
            UiTipArea { text: title.truncated ? title.text : "" }
        }

        Row {
            id: crumbs
            Layout.fillWidth: true
            Layout.preferredWidth: implicitWidth
            Layout.maximumWidth: implicitWidth
            Layout.minimumWidth: 0
            Layout.preferredHeight: 18
            clip: true
            spacing: 0
            layoutDirection: Qt.RightToLeft

            Crumb { text: qsTranslate("Application", "Playlist %1").arg(head.playlist.id); onActivated: head.reveal("pl") }
            Row {
                visible: !!head.playlist.switch
                spacing: 0
                Crumb { text: head.playlist.switch ? qsTranslate("Application", "Switch %1").arg(head.playlist.switch.id) : ""; onActivated: head.reveal("sw") }
                Item { width: 5; height: 18 }
                Rectangle {
                    id: siblingsButton
                    width: siblingsText.implicitWidth + 14
                    height: 18
                    radius: 9
                    color: siblingsMouse.containsMouse ? Theme.cardBackground : Theme.raisedColorLight
                    Text {
                        id: siblingsText
                        anchors.centerIn: parent
                        text: head.playlist.switch ? head.playlist.switch.kids + " ▾" : ""
                        color: siblingsMouse.containsMouse ? Theme.textPrimary : Theme.textMuted
                        font.family: Theme.fontFamilySymbols
                        font.pixelSize: 11
                    }
                    UiMouseArea {
                        id: siblingsMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        allowDuringWrite: true
                        dimParentWhileLocked: false
                        cursorShape: Qt.PointingHandCursor
                        onClicked: head.siblingsMenu(siblingsButton)
                    }
                    UiTipArea { text: qsTranslate("Application", "Other playlists of this switch"); hoverSource: siblingsMouse }
                }
                Separator {}
            }
            Row {
                spacing: 0
                Crumb { text: head.playlist.pck || ""; onActivated: head.reveal("bank") }
                Separator {}
                Crumb { text: qsTranslate("Application", "bnk %1").arg(head.playlist.bnk); onActivated: head.reveal("bank") }
                Separator {}
            }
        }

        Item { Layout.fillWidth: true }

        Rectangle {
            visible: head.playlist.edited === true
            Layout.preferredWidth: editedText.implicitWidth + 18
            Layout.preferredHeight: 19
            radius: 9.5
            color: Theme.primaryAccent
            Text {
                id: editedText
                anchors.centerIn: parent
                text: qsTranslate("Application", "Edited")
                color: Theme.textOnAccent
                font.family: Theme.fontFamily
                font.pixelSize: 11
            }
        }

        UiSmallButton {
            text: head.narrow ? qsTranslate("Application", "Revert") : qsTranslate("Application", "Revert this playlist")
            enabled: head.playlist.edited === true
            onClicked: hircEditorBackend.revertPlaylist()
        }
    }

    component Separator: Text {
        text: "›"
        color: Theme.textFaint
        font.family: Theme.fontFamily
        font.pixelSize: 12
        leftPadding: 6
        rightPadding: 6
        height: 18
        verticalAlignment: Text.AlignVCenter
    }

    component Crumb: Text {
        id: crumb
        signal activated()
        color: crumbMouse.containsMouse ? Theme.textPrimary : Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: 12
        font.underline: crumbMouse.containsMouse
        height: 18
        verticalAlignment: Text.AlignVCenter
        UiMouseArea {
            id: crumbMouse
            anchors.fill: parent
            hoverEnabled: true
            allowDuringWrite: true
            dimParentWhileLocked: false
            cursorShape: Qt.PointingHandCursor
            onClicked: crumb.activated()
        }
    }
}
