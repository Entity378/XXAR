import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// The open playlist's, switch's or segment's name, then where it lives in the order of the music list, each step revealing its row there.
// The name reveals its own row too, and the last step shows only when the name isn't that same id.
Item {
    id: head

    property bool narrow: false
    readonly property var playlist: hircEditorBackend.playlist
    readonly property var openPage: hircEditorBackend.page
    readonly property string kind: openPage && openPage.kind ? openPage.kind : ""

    function selfText() {
        var id = String(head.openPage.id)
        if (head.kind === "switch")
            return qsTranslate("Application", "Switch %1").arg(id)
        if (head.kind === "segment")
            return qsTranslate("Application", "Segment %1").arg(id)
        return qsTranslate("Application", "Playlist %1").arg(id)
    }

    function revertText() {
        if (head.narrow)
            return qsTranslate("Application", "Revert")
        if (head.kind === "switch")
            return qsTranslate("Application", "Revert this switch")
        if (head.kind === "segment")
            return qsTranslate("Application", "Revert this segment")
        return qsTranslate("Application", "Revert this playlist")
    }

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
            text: head.openPage.name || ""
            color: Theme.textPrimary
            font.family: Theme.fontFamilyTitle
            font.pixelSize: 19
            font.underline: titleMouse.containsMouse
            elide: Text.ElideRight
            UiMouseArea {
                id: titleMouse
                anchors.fill: parent
                hoverEnabled: true
                allowDuringWrite: true
                dimParentWhileLocked: false
                cursorShape: Qt.PointingHandCursor
                onClicked: head.reveal("self")
            }
            UiTipArea { text: title.truncated ? title.text : ""; hoverSource: titleMouse }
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

            // Each step brings the separator in front of it, so a step left out leaves none hanging.
            Row {
                visible: head.kind !== "" && head.selfText() !== title.text
                spacing: 0
                Separator {}
                Crumb { text: head.kind !== "" ? head.selfText() : ""; onActivated: head.reveal("self") }
            }
            Row {
                visible: !!head.openPage.switch_id
                spacing: 0
                Separator {}
                Crumb { text: head.openPage.switch_id ? qsTranslate("Application", "Switch %1").arg(String(head.openPage.switch_id)) : ""; onActivated: head.reveal("sw") }
                Item { width: 5; height: 18; visible: siblingsButton.visible }
                Rectangle {
                    id: siblingsButton
                    visible: head.kind === "playlist" && !!head.playlist.switch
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
            }
            Row {
                spacing: 0
                Crumb { text: head.openPage.pck || ""; onActivated: head.reveal("bank") }
                Separator {}
                Crumb { text: qsTranslate("Application", "bnk %1").arg(String(head.openPage.bnk)); onActivated: head.reveal("bank") }
                Text {
                    id: copiesText
                    visible: (head.openPage.bank_copies || []).length > 0
                    text: " +" + (head.openPage.bank_copies || []).length
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    height: 18
                    verticalAlignment: Text.AlignVCenter
                    UiTipArea { text: qsTranslate("Application", "The same music is also in %1; every edit goes there too.").arg((head.openPage.bank_copies || []).join(", ")) }
                }
            }
        }

        Item { Layout.fillWidth: true }

        // The badge takes the Revert button's height and text size, so the two read as a pair.
        Rectangle {
            visible: head.openPage.edited === true
            Layout.preferredWidth: editedText.implicitWidth + 24
            Layout.preferredHeight: revertButton.implicitHeight
            radius: height / 2
            color: Theme.primaryAccent
            Text {
                id: editedText
                anchors.centerIn: parent
                text: qsTranslate("Application", "Edited")
                color: Theme.textOnAccent
                font.family: Theme.fontFamily
                font.pixelSize: revertButton.fontSize
            }
        }

        UiSmallButton {
            id: revertButton
            text: head.revertText()
            enabled: head.openPage.edited === true
            onClicked: hircEditorBackend.revertPage()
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
