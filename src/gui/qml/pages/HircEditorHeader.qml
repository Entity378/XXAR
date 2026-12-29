import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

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
            color: Theme.text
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
            Layout.fillWidth: true
            Layout.preferredWidth: implicitWidth
            Layout.maximumWidth: implicitWidth
            Layout.minimumWidth: Math.min(implicitWidth, head.width - 400)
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
                    width: siblingsRow.implicitWidth + 10
                    height: 18
                    radius: 9
                    color: siblingsMouse.containsMouse ? Theme.card : Theme.editorButton
                    Row {
                        id: siblingsRow
                        anchors.centerIn: parent
                        Text {
                            id: siblingsText
                            anchors.verticalCenter: parent.verticalCenter
                            text: head.playlist.switch ? head.playlist.switch.kids : ""
                            color: siblingsMouse.containsMouse ? Theme.text : Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                        }
                        UiSvgIcon {
                            anchors.verticalCenter: parent.verticalCenter
                            name: "drop-down"
                            color: siblingsText.color
                        }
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
                Crumb { text: head.openPage.pck || ""; onActivated: head.reveal("bnk") }
                Separator {}
                Crumb { text: qsTranslate("Application", "bnk %1").arg(String(head.openPage.bnk)); onActivated: head.reveal("bnk") }
                Text {
                    visible: (head.openPage.bnk_copies || []).length > 0
                    text: " +" + (head.openPage.bnk_copies || []).length
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    height: 18
                    verticalAlignment: Text.AlignVCenter
                    UiTipArea { text: qsTranslate("Application", "The same music is also in %1; every edit goes there too.").arg((head.openPage.bnk_copies || []).join(", ")) }
                }
            }
        }

        Item { Layout.fillWidth: true }

        Rectangle {
            visible: head.openPage.edited === true
            Layout.preferredWidth: editedText.implicitWidth + 24
            Layout.preferredHeight: revertButton.implicitHeight
            radius: height / 2
            color: Theme.accent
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
            text: {
                if (head.narrow)
                    return qsTranslate("Application", "Revert")
                if (head.kind === "switch")
                    return qsTranslate("Application", "Revert this switch")
                if (head.kind === "segment")
                    return qsTranslate("Application", "Revert this segment")
                return qsTranslate("Application", "Revert this playlist")
            }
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
        color: crumbMouse.containsMouse ? Theme.text : Theme.textMuted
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
