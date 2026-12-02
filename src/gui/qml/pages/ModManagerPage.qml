import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Shapes 1.15
import QtQuick.Effects
import "../app"
import "../components"

Item {
    id: mod_Manager
    objectName: "modManagerPage"

    clip: true
    signal installModClicked()
    signal importModClicked()
    signal removeModsClicked(var modUuids)
    signal refreshClicked()
    signal openFolderClicked()
    signal applyModsClicked()
    signal enableAllClicked()
    signal disableAllClicked()
    signal clearModsClicked()
    signal modToggled(string modUuid, bool enabled)
    signal modSelected(string modUuid)
    signal moreInfoClicked(string modUuid)

    property var modManager: null
    property var selectedModUuids: []
    property int currentSortMode: 0
    property bool gridViewMode: false
    property bool devMode: false

    signal testErrorClicked(string kind)
    property var sortOptions: [qsTranslate("Application", "Default"), qsTranslate("Application", "Name (A-Z)"), qsTranslate("Application", "Name (Z-A)"), qsTranslate("Application", "Author (A-Z)"), qsTranslate("Application", "Author (Z-A)"), qsTranslate("Application", "Newest First"), qsTranslate("Application", "Oldest First"), qsTranslate("Application", "Enabled First")]

    ListModel {
        id: modsModel
    }

    Rectangle {
        id: outerFrame
        anchors.fill: parent
        anchors.margins: 15
        color: Theme.frame
        radius: 36.44

        Rectangle {
            id: top_section
            anchors.fill: parent
            anchors.margins: 15
            color: Theme.page
            radius: 36.44

            Row {
                id: viewToggleRow
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.rightMargin: 16
                anchors.topMargin: 16
                spacing: 4
                height: 31

                Item {
                    width: 31
                    height: 31

                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radiusMedium
                        color: !gridViewMode ? Theme.accent
                             : listToggleMouse.containsMouse ? Theme.cardHover
                             : Theme.card
                        Behavior on color { ColorAnimation { duration: 150 } }
                    }
                    Text {
                        anchors.centerIn: parent
                        text: "\u2630"
                        color: !gridViewMode ? Theme.textOnAccent : Theme.text
                        font.pixelSize: 16
                    }
                    MouseArea {
                        id: listToggleMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: gridViewMode = false
                    }
                }

                Item {
                    width: 31
                    height: 31

                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radiusMedium
                        color: gridViewMode ? Theme.accent
                             : gridToggleMouse.containsMouse ? Theme.cardHover
                             : Theme.card
                        Behavior on color { ColorAnimation { duration: 150 } }
                    }
                    Text {
                        anchors.centerIn: parent
                        text: "\u229E"
                        color: gridViewMode ? Theme.textOnAccent : Theme.text
                        font.pixelSize: 16
                    }
                    MouseArea {
                        id: gridToggleMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: gridViewMode = true
                    }
                }
            }

            Flow {
                id: buttons
                objectName: "tutorialButtonRow"
                anchors.left: parent.left
                anchors.right: viewToggleRow.left
                anchors.top: parent.top
                anchors.margins: 16
                anchors.rightMargin: 8
                spacing: 10

                Item {
                    id: btn_install
                    objectName: "tutorialInstallBtn"
                    height: 31
                    width: install.implicitWidth + 32

                    Rectangle {
                        id: rectangle_37
                        anchors.fill: parent
                        color: btn_install_mouse.pressed ? Theme.accentDark : btn_install_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 36.44
                        scale: btn_install_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: install
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTranslate("Application", "Install %1 Mod").replace("%1", modFileExt)
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_install_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: installModClicked()
                    }
                }
                Item {
                    id: btn_import
                    objectName: "tutorialImportBtn"
                    height: 31
                    width: _import.implicitWidth + 32

                    Rectangle {
                        id: rectangle_38
                        anchors.fill: parent
                        color: btn_import_mouse.pressed ? Theme.accentDark : btn_import_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_import_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: _import
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTranslate("Application", "Import Non-%1 Mod").replace("%1", appName)
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_import_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: importModClicked()
                    }
                }
                Item {
                    id: btn_remove
                    objectName: "tutorialRemoveBtn"
                    height: 31
                    width: remove.implicitWidth + 32

                    Rectangle {
                        id: rectangle_39
                        anchors.fill: parent
                        color: btn_remove_mouse.pressed ? Theme.accentDark : btn_remove_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_remove_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: remove
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: selectedModUuids.length > 1 ? qsTranslate("Application", "Remove Mods (%1)").replace("%1", selectedModUuids.length) : qsTranslate("Application", "Remove Mod")
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_remove_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: removeModsClicked(selectedModUuids)
                    }
                }
                Item {
                    id: btn_openfolder
                    height: 31
                    width: refresh_1.implicitWidth + 32

                    Rectangle {
                        id: rectangle_41
                        anchors.fill: parent
                        color: btn_openfolder_mouse.pressed ? Theme.accentDark : btn_openfolder_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_openfolder_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: refresh_1
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTranslate("Application", "Open Mod Folder")
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    MouseArea {
                        id: btn_openfolder_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: openFolderClicked()
                    }
                }
                Item {
                    id: btn_enableall
                    height: 31
                    width: enableall.implicitWidth + 32

                    Rectangle {
                        anchors.fill: parent
                        color: btn_enableall_mouse.pressed ? Theme.accentDark : btn_enableall_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_enableall_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: enableall
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTranslate("Application", "Enable All Mods")
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_enableall_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: enableAllClicked()
                    }
                }
                Item {
                    id: btn_disableall
                    height: 31
                    width: disableall.implicitWidth + 32

                    Rectangle {
                        anchors.fill: parent
                        color: btn_disableall_mouse.pressed ? Theme.accentDark : btn_disableall_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_disableall_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: disableall
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTranslate("Application", "Disable All Mods")
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_disableall_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: disableAllClicked()
                    }
                }
                Item {
                    id: btn_clearmods
                    height: 31
                    width: clearmods.implicitWidth + 32

                    Rectangle {
                        anchors.fill: parent
                        color: btn_clearmods_mouse.pressed ? Theme.accentDark : btn_clearmods_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_clearmods_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        id: clearmods
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 20
                        font.weight: Font.Normal
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTranslate("Application", "Clear Mods")
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_clearmods_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: clearModsClicked()
                    }
                }
                Item {
                    id: btn_refresh
                    height: 31
                    width: 40

                    Rectangle {
                        anchors.fill: parent
                        color: btn_refresh_mouse.pressed ? Theme.accentDark : btn_refresh_mouse.containsMouse ? Theme.accentLight : Theme.accent
                        radius: 20
                        scale: btn_refresh_mouse.pressed ? 0.95 : 1.0
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on scale { NumberAnimation { duration: 100 } }
                    }
                    Text {
                        anchors.centerIn: parent
                        color: Theme.textOnAccent
                        font.pixelSize: 18
                        horizontalAlignment: Text.AlignHCenter
                        text: "↻"
                        textFormat: Text.PlainText
                        verticalAlignment: Text.AlignVCenter
                    }
                    UiMouseArea {
                        id: btn_refresh_mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: refreshClicked()
                    }
                }
            }

            Item {
                id: sortRow
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: buttons.bottom
                anchors.margins: 16
                anchors.topMargin: 10
                height: Theme.buttonHeight

                ComboBox {
                    id: sortCombo
                    anchors.left: parent.left
                    width: Math.max(btn_install.width, implicitWidth)
                    height: Theme.buttonHeight
                    model: sortOptions
                    currentIndex: currentSortMode

                    onCurrentIndexChanged: {
                        if (currentSortMode !== currentIndex) {
                            currentSortMode = currentIndex
                            applySorting()
                        }
                    }

                    background: Rectangle {
                        HoverHandler { id: mmSortBgHover }
                        color: sortCombo.pressed ? Theme.cardPressed
                             : mmSortBgHover.hovered ? Theme.cardHover
                             : Theme.card
                        radius: Theme.radiusMedium
                        border.color: "transparent"
                        border.width: 0
                        Behavior on color { ColorAnimation { duration: 150 } }
                        Behavior on border.color { ColorAnimation { duration: 150 } }
                    }

                    contentItem: Text {
                        text: qsTranslate("Application", "Sort: ") + sortCombo.displayText
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        verticalAlignment: Text.AlignVCenter
                        leftPadding: 14
                        rightPadding: 40
                    }

                    indicator: Rectangle {
                        x: sortCombo.width - width - 10
                        y: (sortCombo.height - height) / 2
                        width: 20
                        height: 20
                        color: "transparent"

                        Text {
                            anchors.centerIn: parent
                            text: "\u25BC"
                            color: Theme.text
                            font.pixelSize: 10
                        }
                    }

                    delegate: ItemDelegate {
                        id: mmSortDelegate
                        width: sortCombo.width - 8
                        height: Theme.buttonHeight
                        highlighted: sortCombo.highlightedIndex === index

                        HoverHandler { id: mmSortDelegateHover }

                        background: Rectangle {
                            color: {
                                if (mmSortDelegate.highlighted) return Theme.accent
                                if (mmSortDelegateHover.hovered) return Theme.windowHover
                                return Theme.window
                            }
                            radius: Theme.radiusSmall
                            Behavior on color { ColorAnimation { duration: 100 } }
                        }

                        contentItem: Text {
                            text: modelData
                            color: mmSortDelegate.highlighted ? Theme.textOnAccent : Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 14
                        }
                    }

                    popup: Popup {
                        y: sortCombo.height + 4
                        width: sortCombo.width
                        padding: 4

                        background: Rectangle {
                            color: Theme.window
                            radius: Theme.radiusMedium
                            border.color: Theme.withAlpha(Theme.text, 0.1)
                            border.width: 1

                            layer.enabled: true
                            layer.effect: MultiEffect {
                                shadowEnabled: true
                                shadowHorizontalOffset: 0
                                shadowVerticalOffset: 4
                                shadowBlur: 0.50
                                shadowColor: Theme.withAlpha(Theme.shadow, 0.5)
                            }
                        }

                        contentItem: ListView {
                            clip: true
                            implicitHeight: contentHeight
                            model: sortCombo.popup.visible ? sortCombo.delegateModel : null
                            currentIndex: sortCombo.highlightedIndex
                            spacing: 2

                            ScrollIndicator.vertical: ScrollIndicator {
                                active: true
                            }
                        }
                    }
                }

            }

            ListView {
                id: modsList
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: sortRow.bottom
                anchors.bottom: applyModsButton.top
                anchors.margins: 16
                anchors.topMargin: 8
                spacing: 16
                clip: true
                boundsBehavior: Flickable.DragOverBounds
                flickDeceleration: 5000
                maximumFlickVelocity: 2500
                visible: !gridViewMode
                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                    minimumSize: 0.1

                    contentItem: Rectangle {
                        implicitWidth: 8
                        radius: 4
                        HoverHandler { id: modsListScrollHover }
                        color: parent.pressed ? Theme.accent : (modsListScrollHover.hovered ? Theme.accentLight : Theme.scrollHandle)
                        opacity: parent.active ? 1.0 : 0.5
                        Behavior on color { ColorAnimation { duration: 150 } }
                        Behavior on opacity { NumberAnimation { duration: 150 } }
                    }

                    background: Rectangle {
                        implicitWidth: 8
                        radius: 4
                        color: Theme.track
                        opacity: 0.3
                    }
                }

                model: modsModel

                Text {
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "No mods installed.\nClick 'Install %1 Mod' to get started.").replace("%1", modFileExt)
                    color: Theme.textDescription
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    horizontalAlignment: Text.AlignHCenter
                    visible: modsModel.count === 0
                }

                delegate: Rectangle {
                    id: modItem
                    width: modsList.width - 16
                    height: 108
                    color: modMouseArea.containsMouse ? Theme.cardHover : Theme.card
                    radius: 36.44
                    border.color: selectedModUuids.indexOf(model.uuid) !== -1 ? Theme.accent : Theme.withAlpha(Theme.accent, 0)
                    border.width: 2

                    Behavior on color { ColorAnimation { duration: 100 } }
                    Behavior on border.color { ColorAnimation { duration: 100 } }

                    MouseArea {
                        id: modMouseArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var idx = selectedModUuids.indexOf(model.uuid)
                            var newList = selectedModUuids.slice()
                            if (idx !== -1) {
                                newList.splice(idx, 1)
                            } else {
                                newList.push(model.uuid)
                            }
                            selectedModUuids = newList
                            modSelected(model.uuid)
                        }
                    }

                    Row {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 0

                        Rectangle {
                            id: thumbnailContainer
                            width: 92
                            height: 92
                            color: Theme.thumbnail
                            radius: 36.44

                            Image {
                                id: thumbnailImage
                                anchors.fill: parent
                                source: model.thumbnailPath || ""
                                fillMode: Image.PreserveAspectCrop
                                smooth: true
                                mipmap: true
                                visible: false
                                layer.enabled: true
                            }

                            Rectangle {
                                id: thumbnailMask
                                anchors.fill: parent
                                radius: 36.44
                                visible: false
                                layer.enabled: true
                            }

                            MultiEffect {
                                anchors.fill: thumbnailImage
                                source: thumbnailImage
                                maskEnabled: true
                                maskSource: thumbnailMask
                                visible: model.thumbnailPath && model.thumbnailPath.length > 0
                            }

                            Text {
                                anchors.centerIn: parent
                                text: model.name ? model.name.charAt(0).toUpperCase() : "M"
                                color: Theme.textDescription
                                font.family: Theme.fontFamily
                                font.pixelSize: 36
                                visible: !model.thumbnailPath || model.thumbnailPath.length === 0
                            }

                            Rectangle {
                                visible: model.fromGameBanana
                                width: 22; height: 22; radius: 11
                                color: Theme.withAlpha(Theme.inset, 0.85)
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.margins: 3
                                Image {
                                    anchors.centerIn: parent
                                    width: 14; height: 14
                                    source: Theme.asset("Gamebanana.png")
                                    fillMode: Image.PreserveAspectFit
                                    mipmap: true
                                }
                            }
                        }

                        Column {
                            width: parent.width - 92 - modButtonsCol.width - 16
                            height: 92
                            anchors.verticalCenter: parent.verticalCenter
                            leftPadding: 10
                            spacing: 0

                            Text {
                                height: 31
                                width: parent.width - parent.leftPadding
                                color: Theme.textOnCard
                                font.family: Theme.fontFamily
                                font.pixelSize: 20
                                font.weight: Font.Normal
                                horizontalAlignment: Text.AlignLeft
                                text: model.name + " v" + model.version
                                textFormat: Text.PlainText
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                            Text {
                                height: 31
                                width: parent.width - parent.leftPadding
                                color: Theme.textOnCardMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                                font.weight: Font.Normal
                                horizontalAlignment: Text.AlignLeft
                                text: qsTranslate("Application", "By: ") + model.author
                                textFormat: Text.PlainText
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                            Text {
                                height: 31
                                width: parent.width - parent.leftPadding
                                color: Theme.textOnCardMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: 16
                                font.weight: Font.Normal
                                horizontalAlignment: Text.AlignLeft
                                text: model.description
                                textFormat: Text.PlainText
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                        }

                        Column {
                            id: modButtonsCol
                            width: Math.max(enableText.implicitWidth, infoText.implicitWidth) + 32
                            height: parent.height
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.rightMargin: 8
                            spacing: 9

                            Item {
                                height: 47
                                width: parent.width

                                Rectangle {
                                    objectName: "tutorialEnableBtn"
                                    anchors.fill: parent
                                    color: {
                                        if (model.enabled) {
                                            return toggleMouse.pressed ? Theme.modEnabledPressed : toggleMouse.containsMouse ? Theme.accentDark : Theme.modEnabled
                                        } else {
                                            return toggleMouse.pressed ? Theme.modDisabledPressed : toggleMouse.containsMouse ? Theme.modDisabledHover : Theme.accentDisabled
                                        }
                                    }
                                    radius: 20
                                    scale: toggleMouse.pressed ? 0.95 : 1.0
                                    Behavior on color { ColorAnimation { duration: 100 } }
                                    Behavior on scale { NumberAnimation { duration: 100 } }
                                }
                                Text {
                                    id: enableText
                                    anchors.centerIn: parent
                                    color: Theme.textOnAccent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 20
                                    font.weight: Font.Normal
                                    horizontalAlignment: Text.AlignHCenter
                                    text: model.enabled ? qsTranslate("Application", "Enabled") : qsTranslate("Application", "Disabled")
                                    textFormat: Text.PlainText
                                    verticalAlignment: Text.AlignVCenter
                                }
                                UiMouseArea {
                                    id: toggleMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        var newState = !model.enabled
                                        modsModel.setProperty(index, "enabled", newState)
                                        modToggled(model.uuid, newState)
                                    }
                                }
                            }

                            Item {
                                height: 31
                                width: parent.width

                                Rectangle {
                                    anchors.fill: parent
                                    color: infoMouse.pressed ? Theme.accentDark : infoMouse.containsMouse ? Theme.accentLight : Theme.accent
                                    radius: 20
                                    scale: infoMouse.pressed ? 0.95 : 1.0
                                    Behavior on color { ColorAnimation { duration: 100 } }
                                    Behavior on scale { NumberAnimation { duration: 100 } }
                                }
                                Text {
                                    id: infoText
                                    anchors.centerIn: parent
                                    color: Theme.textOnAccent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 20
                                    font.weight: Font.Normal
                                    horizontalAlignment: Text.AlignHCenter
                                    text: qsTranslate("Application", "More info")
                                    textFormat: Text.PlainText
                                    verticalAlignment: Text.AlignVCenter
                                }
                                MouseArea {
                                    id: infoMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        console.log("More info for mod:", model.uuid)
                                        moreInfoClicked(model.uuid)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            GridView {
                id: modsGrid
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: sortRow.bottom
                anchors.bottom: applyModsButton.top
                anchors.margins: 16
                anchors.topMargin: 8
                clip: true
                boundsBehavior: Flickable.DragOverBounds
                flickDeceleration: 5000
                maximumFlickVelocity: 2500
                visible: gridViewMode
                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                    minimumSize: 0.1

                    contentItem: Rectangle {
                        implicitWidth: 8
                        radius: 4
                        HoverHandler { id: modsGridScrollHover }
                        color: parent.pressed ? Theme.accent : (modsGridScrollHover.hovered ? Theme.accentLight : Theme.scrollHandle)
                        opacity: parent.active ? 1.0 : 0.5
                        Behavior on color { ColorAnimation { duration: 150 } }
                        Behavior on opacity { NumberAnimation { duration: 150 } }
                    }

                    background: Rectangle {
                        implicitWidth: 8
                        radius: 4
                        color: Theme.track
                        opacity: 0.3
                    }
                }

                property int gridWidth: width - 16
                property int cols: Math.max(2, Math.floor(gridWidth / 210))
                cellWidth: Math.floor(gridWidth / cols)
                cellHeight: 300

                model: modsModel

                Text {
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "No mods installed.\nClick 'Install %1 Mod' to get started.").replace("%1", modFileExt)
                    color: Theme.textDescription
                    font.family: Theme.fontFamily
                    font.pixelSize: 18
                    horizontalAlignment: Text.AlignHCenter
                    visible: modsModel.count === 0
                }

                delegate: Item {
                    width: modsGrid.cellWidth
                    height: modsGrid.cellHeight

                    Rectangle {
                        id: gridCard
                        anchors.fill: parent
                        anchors.margins: 6
                        color: gridCardMouse.containsMouse ? Theme.cardHover : Theme.card
                        radius: 20
                        border.color: selectedModUuids.indexOf(model.uuid) !== -1 ? Theme.accent : Theme.withAlpha(Theme.accent, 0)
                        border.width: 2
                        Behavior on color { ColorAnimation { duration: 100 } }
                        Behavior on border.color { ColorAnimation { duration: 100 } }

                        MouseArea {
                            id: gridCardMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                var idx = selectedModUuids.indexOf(model.uuid)
                                var newList = selectedModUuids.slice()
                                if (idx !== -1) newList.splice(idx, 1)
                                else newList.push(model.uuid)
                                selectedModUuids = newList
                                modSelected(model.uuid)
                            }
                        }

                        Column {
                            anchors.fill: parent
                            anchors.margins: 6
                            spacing: 6

                            Rectangle {
                                id: gridThumbContainer
                                width: 140
                                height: 140
                                anchors.horizontalCenter: parent.horizontalCenter
                                color: Theme.thumbnail
                                radius: 55

                                Image {
                                    id: gridThumbImg
                                    anchors.fill: parent
                                    source: model.thumbnailPath || ""
                                    fillMode: Image.PreserveAspectCrop
                                    smooth: true
                                    mipmap: true
                                    visible: false
                                    layer.enabled: true
                                }
                                Rectangle {
                                    id: gridThumbMask
                                    anchors.fill: parent
                                    radius: 55
                                    visible: false
                                    layer.enabled: true
                                }
                                MultiEffect {
                                    anchors.fill: gridThumbImg
                                    source: gridThumbImg
                                    maskEnabled: true
                                    maskSource: gridThumbMask
                                    visible: model.thumbnailPath && model.thumbnailPath.length > 0
                                }
                                Text {
                                    anchors.centerIn: parent
                                    text: model.name ? model.name.charAt(0).toUpperCase() : "M"
                                    color: Theme.textDescription
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 40
                                    visible: !model.thumbnailPath || model.thumbnailPath.length === 0
                                }

                                Rectangle {
                                    visible: model.fromGameBanana
                                    width: 26; height: 26; radius: 13
                                    color: Theme.withAlpha(Theme.inset, 0.85)
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.margins: 4
                                    Image {
                                        anchors.centerIn: parent
                                        width: 16; height: 16
                                        source: Theme.asset("Gamebanana.png")
                                        fillMode: Image.PreserveAspectFit
                                        mipmap: true
                                    }
                                }
                            }

                            Text {
                                width: parent.width
                                color: Theme.textOnCard
                                font.family: Theme.fontFamily
                                font.pixelSize: 15
                                font.weight: Font.Normal
                                horizontalAlignment: Text.AlignLeft
                                text: model.name + " v" + model.version
                                elide: Text.ElideRight
                            }

                            Text {
                                width: parent.width
                                color: Theme.textOnCardMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                horizontalAlignment: Text.AlignLeft
                                text: qsTranslate("Application", "By: ") + model.author
                                elide: Text.ElideRight
                            }

                            Item {
                                width: parent.width
                                height: 32

                                Rectangle {
                                    anchors.fill: parent
                                    color: {
                                        if (model.enabled) return gridToggleBtn.pressed ? Theme.modEnabledPressed : gridToggleBtn.containsMouse ? Theme.accentDark : Theme.modEnabled
                                        else return gridToggleBtn.pressed ? Theme.modDisabledPressed : gridToggleBtn.containsMouse ? Theme.modDisabledHover : Theme.accentDisabled
                                    }
                                    radius: 16
                                    scale: gridToggleBtn.pressed ? 0.95 : 1.0
                                    Behavior on color { ColorAnimation { duration: 100 } }
                                    Behavior on scale { NumberAnimation { duration: 100 } }
                                }
                                Text {
                                    anchors.centerIn: parent
                                    color: Theme.textOnAccent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 16
                                    text: model.enabled ? qsTranslate("Application", "Enabled") : qsTranslate("Application", "Disabled")
                                }
                                UiMouseArea {
                                    id: gridToggleBtn
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        var newState = !model.enabled
                                        modsModel.setProperty(index, "enabled", newState)
                                        modToggled(model.uuid, newState)
                                    }
                                }
                            }

                            Item {
                                width: parent.width
                                height: 26

                                Rectangle {
                                    anchors.fill: parent
                                    color: gridInfoBtn.pressed ? Theme.accentDark : gridInfoBtn.containsMouse ? Theme.accentLight : Theme.accent
                                    radius: 13
                                    scale: gridInfoBtn.pressed ? 0.95 : 1.0
                                    Behavior on color { ColorAnimation { duration: 100 } }
                                    Behavior on scale { NumberAnimation { duration: 100 } }
                                }
                                Text {
                                    anchors.centerIn: parent
                                    color: Theme.textOnAccent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 14
                                    text: qsTranslate("Application", "More info")
                                }
                                MouseArea {
                                    id: gridInfoBtn
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: moreInfoClicked(model.uuid)
                                }
                            }
                        }
                    }
                }
            }

            Item {
                id: devErrorTestButton
                property int kindIndex: 0
                readonly property var errorKinds: ["permission", "locked", "missing_original", "generic"]
                readonly property var errorLabels: ["Sim: Permission", "Sim: Locked", "Sim: Missing Orig", "Sim: Generic"]
                visible: mod_Manager.devMode
                anchors.right: applyModsButton.left
                anchors.bottom: parent.bottom
                anchors.rightMargin: 8
                anchors.bottomMargin: 16
                height: 60
                width: visible ? 180 : 0

                Rectangle {
                    anchors.fill: parent
                    radius: 30
                    color: devErrorMouse.pressed ? Theme.debugButtonPressed : devErrorMouse.containsMouse ? Theme.debugButtonHover : Theme.debugButton
                    Behavior on color { ColorAnimation { duration: 100 } }

                    Text {
                        anchors.centerIn: parent
                        text: devErrorTestButton.errorLabels[devErrorTestButton.kindIndex]
                        color: Theme.textOnColor
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                    }
                }

                MouseArea {
                    id: devErrorMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        testErrorClicked(devErrorTestButton.errorKinds[devErrorTestButton.kindIndex])
                        devErrorTestButton.kindIndex = (devErrorTestButton.kindIndex + 1) % devErrorTestButton.errorKinds.length
                    }
                }
            }

            Item {
                id: applyModsButton
                objectName: "tutorialApplyBtn"
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 16
                height: 60
                width: 220

                Rectangle {
                    anchors.fill: parent
                    anchors.topMargin: 4
                    radius: 30
                    color: btn_apply_mouse.containsMouse ? Theme.withAlpha(Theme.accent, 0.25) : Theme.withAlpha(Theme.shadow, 0.19)
                    Behavior on color { ColorAnimation { duration: 150 } }
                }

                Rectangle {
                    id: applyButtonBg
                    anchors.fill: parent
                    radius: 30
                    color: btn_apply_mouse.pressed ? Theme.accentDark : btn_apply_mouse.containsMouse ? Theme.accentLight : Theme.accent
                    scale: btn_apply_mouse.pressed ? 0.97 : 1.0
                    Behavior on color { ColorAnimation { duration: 100 } }
                    Behavior on scale { NumberAnimation { duration: 100; easing.type: Easing.OutQuad } }

                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 2
                        radius: 28
                        color: "transparent"
                        border.color: Theme.withAlpha(Theme.text, 0.25)
                        border.width: 1
                        opacity: btn_apply_mouse.containsMouse ? 0.5 : 0
                        Behavior on opacity { NumberAnimation { duration: 150 } }
                    }
                }

                Row {
                    anchors.centerIn: parent
                    spacing: 10

                    Text {
                        text: "\u25B6"
                        color: Theme.textOnAccent
                        font.pixelSize: 18
                        anchors.verticalCenter: parent.verticalCenter
                    }

                    Text {
                        text: gameWriteState.busy ? qsTranslate("Application", "Working...") : qsTranslate("Application", "Apply Mods")
                        color: Theme.textOnAccent
                        font.family: Theme.fontFamily
                        font.pixelSize: 22
                        font.bold: false
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }

                UiMouseArea {
                    id: btn_apply_mouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: applyModsClicked()
                }
            }
        }
    }

    function loadMods(modList) {
        console.log("Load mods called with", modList.length, "mods")
        modsModel.clear()
        for (var i = 0; i < modList.length; i++) {
            var mod = modList[i]
            modsModel.append({
                "uuid": mod.uuid || "",
                "name": mod.name || qsTranslate("Application", "Unknown"),
                "version": mod.version || "1.0.0",
                "author": mod.author || qsTranslate("Application", "Unknown"),
                "description": mod.description || "",
                "enabled": mod.enabled || false,
                "priority": mod.priority || 0,
                "thumbnailPath": mod.thumbnailPath || "",
                "installDate": mod.installDate || "",
                "fromGameBanana": mod.fromGameBanana || false
            })
        }
        if (currentSortMode !== 0) {
            applySorting()
        }
        var validUuids = []
        for (var j = 0; j < selectedModUuids.length; j++) {
            for (var k = 0; k < modsModel.count; k++) {
                if (modsModel.get(k).uuid === selectedModUuids[j]) {
                    validUuids.push(selectedModUuids[j])
                    break
                }
            }
        }
        selectedModUuids = validUuids
    }

    function applySorting() {
        if (modsModel.count <= 1) return

        var items = []
        for (var i = 0; i < modsModel.count; i++) {
            items.push({
                "uuid": modsModel.get(i).uuid,
                "name": modsModel.get(i).name,
                "version": modsModel.get(i).version,
                "author": modsModel.get(i).author,
                "description": modsModel.get(i).description,
                "enabled": modsModel.get(i).enabled,
                "priority": modsModel.get(i).priority,
                "thumbnailPath": modsModel.get(i).thumbnailPath,
                "installDate": modsModel.get(i).installDate,
                "fromGameBanana": modsModel.get(i).fromGameBanana
            })
        }

        switch (currentSortMode) {
            case 1:
                items.sort(function(a, b) { return a.name.toLowerCase().localeCompare(b.name.toLowerCase()) })
                break
            case 2:
                items.sort(function(a, b) { return b.name.toLowerCase().localeCompare(a.name.toLowerCase()) })
                break
            case 3:
                items.sort(function(a, b) { return a.author.toLowerCase().localeCompare(b.author.toLowerCase()) })
                break
            case 4:
                items.sort(function(a, b) { return b.author.toLowerCase().localeCompare(a.author.toLowerCase()) })
                break
            case 5:
                items.sort(function(a, b) { return b.installDate.localeCompare(a.installDate) })
                break
            case 6:
                items.sort(function(a, b) { return a.installDate.localeCompare(b.installDate) })
                break
            case 7:
                items.sort(function(a, b) {
                    if (a.enabled === b.enabled) return 0
                    return a.enabled ? -1 : 1
                })
                break
            default:
                items.sort(function(a, b) { return a.priority - b.priority })
                break
        }

        modsModel.clear()
        for (var j = 0; j < items.length; j++) {
            modsModel.append(items[j])
        }
    }

    function clearMods() {
        console.log("Clear mods called")
        modsModel.clear()
        selectedModUuids = []
    }

    function getSelectedModUuids() {
        return selectedModUuids
    }
}
