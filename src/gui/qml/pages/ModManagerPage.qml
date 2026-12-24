import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Shapes 1.15
import "../app"
import "../components"

Item {
    id: modManagerPage
    objectName: "modManagerPage"

    clip: true
    signal installModRequested()
    signal importModRequested()
    signal removeModsRequested(var modUuids)
    signal refreshRequested()
    signal openFolderRequested()
    signal applyModsRequested()
    signal enableAllRequested()
    signal disableAllRequested()
    signal clearModsRequested()
    signal modToggled(string modUuid, bool enabled)
    signal modSelected(string modUuid)
    signal moreInfoRequested(string modUuid)

    property var selectedModUuids: []
    property int currentSortMode: 0
    property bool gridViewMode: false
    property int inGameCount: 0
    property int modCount: 0
    property int changesToApplyCount: 0
    property var sortOptions: [qsTranslate("Application", "Default"), qsTranslate("Application", "Name (A-Z)"), qsTranslate("Application", "Name (Z-A)"), qsTranslate("Application", "Author (A-Z)"), qsTranslate("Application", "Author (Z-A)"), qsTranslate("Application", "Newest First"), qsTranslate("Application", "Oldest First"), qsTranslate("Application", "Enabled First")]

    Keys.onEscapePressed: selectedModUuids = []

    ListModel {
        id: modsModel
    }

    UiPageFrame {
        radius: 36.44

        TapHandler { onTapped: selectedModUuids = [] }

        RowLayout {
            id: toolbar
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 16
            spacing: 10

            Row {
                objectName: "tutorialButtonRow"
                Layout.fillWidth: true
                Layout.minimumWidth: implicitWidth
                spacing: 10

                UiButton {
                    id: installButton
                    objectName: "tutorialInstallButton"
                    text: qsTranslate("Application", "Install %1 Mod").arg(modFileExt)
                    pressedScale: 0.95
                    onClicked: installModRequested()
                }
                UiButton {
                    objectName: "tutorialImportButton"
                    text: qsTranslate("Application", "Import Non-%1 Mod").arg(appName)
                    buttonColor: Theme.card
                    hoverColor: Theme.cardHover
                    pressedColor: Theme.cardPressed
                    textColor: Theme.text
                    pressedScale: 0.95
                    onClicked: importModRequested()
                }
                UiButton {
                    visible: selectedModUuids.length > 0
                    text: selectedModUuids.length > 1 ? qsTranslate("Application", "Remove Mods (%1)").arg(selectedModUuids.length) : qsTranslate("Application", "Remove Mod")
                    buttonColor: Theme.card
                    hoverColor: Theme.cardHover
                    pressedColor: Theme.cardPressed
                    textColor: Theme.text
                    borderColor: Theme.accent
                    borderWidth: 2
                    pressedScale: 0.95
                    onClicked: removeModsRequested(selectedModUuids)
                }
            }

            UiGlyphButton {
                id: moreButton
                implicitWidth: 31
                implicitHeight: 31
                iconName: "more"
                allowDuringWrite: true
                onClicked: moreMenu.popup(moreButton, 0, moreButton.height + 4)
            }

            UiComboBox {
                Layout.fillWidth: true
                Layout.preferredWidth: Math.max(installButton.width, implicitWidth)
                Layout.maximumWidth: Layout.preferredWidth
                Layout.preferredHeight: Theme.buttonHeight
                displayText: qsTranslate("Application", "Sort: %1").arg(currentText)
                allowDuringWrite: true
                model: sortOptions
                currentIndex: currentSortMode

                onCurrentIndexChanged: {
                    if (currentSortMode !== currentIndex) {
                        currentSortMode = currentIndex
                        applySorting()
                    }
                }
            }

            Row {
                spacing: 4

                UiGlyphButton {
                    implicitWidth: 31
                    implicitHeight: 31
                    iconName: "list"
                    checked: !gridViewMode
                    allowDuringWrite: true
                    onClicked: gridViewMode = false
                }

                UiGlyphButton {
                    implicitWidth: 31
                    implicitHeight: 31
                    iconName: "cards"
                    checked: gridViewMode
                    allowDuringWrite: true
                    onClicked: gridViewMode = true
                }
            }
        }

        UiMenu {
            id: moreMenu
            background: UiMenuPanel { implicitWidth: 220 }

            property int enabledCount: 0
            onAboutToShow: {
                enabledCount = 0
                for (var i = 0; i < modsModel.count; i++) {
                    if (modsModel.get(i).enabled)
                        enabledCount++
                }
            }

            UiMenuItem {
                text: qsTranslate("Application", "Enable All Mods")
                enabled: !gameWriteState.busy && moreMenu.enabledCount < modsModel.count
                onTriggered: enableAllRequested()
            }
            UiMenuItem {
                text: qsTranslate("Application", "Disable All Mods")
                enabled: !gameWriteState.busy && moreMenu.enabledCount > 0
                onTriggered: disableAllRequested()
            }
            MenuSeparator {}
            UiMenuItem {
                text: qsTranslate("Application", "Open Mod Folder")
                onTriggered: openFolderRequested()
            }
            UiMenuItem {
                text: qsTranslate("Application", "Refresh")
                enabled: !gameWriteState.busy
                onTriggered: refreshRequested()
            }
        }

        ListView {
            id: modsList
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: toolbar.bottom
            anchors.bottom: applyModsButton.top
            anchors.margins: 16
            spacing: 16
            clip: true
            boundsBehavior: Flickable.DragOverBounds
            flickDeceleration: 5000
            maximumFlickVelocity: 2500
            visible: !gridViewMode
            ScrollBar.vertical: UiScrollBar {}
            TapHandler { onTapped: selectedModUuids = [] }

            model: modsModel

            Text {
                anchors.centerIn: parent
                text: qsTranslate("Application", "No mods installed.\nClick 'Install %1 Mod' to get started.").arg(modFileExt)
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
                    onClicked: toggleSelection(model.uuid)
                }

                Row {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 0

                    UiRoundedImage {
                        id: thumbnailContainer
                        width: 92
                        height: 92
                        radius: 36.44
                        source: model.thumbnailPath || ""
                        name: model.name
                        initialSize: 36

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
                        width: parent.width - 92 - modButtonsColumn.width - 16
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
                            text: qsTranslate("Application", "By: %1").arg(model.author)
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
                        id: modButtonsColumn
                        width: Math.max(enableButton.contentItem.implicitWidth, infoButton.contentItem.implicitWidth) + 32
                        height: parent.height
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.rightMargin: 8
                        spacing: 9

                        UiButton {
                            id: enableButton
                            objectName: "tutorialEnableButton"
                            implicitHeight: 47
                            implicitWidth: parent.width
                            text: model.enabled ? qsTranslate("Application", "Enabled") : qsTranslate("Application", "Disabled")
                            buttonColor: model.enabled ? Theme.modEnabled : Theme.accentDisabled
                            hoverColor: model.enabled ? Theme.accentDark : Theme.modDisabledHover
                            pressedColor: model.enabled ? Theme.modEnabledPressed : Theme.modDisabledPressed
                            buttonRadius: 20
                            fontSize: 20
                            pressedScale: 0.95
                            onClicked: {
                                var newState = !model.enabled
                                modsModel.setProperty(index, "enabled", newState)
                                modToggled(model.uuid, newState)
                            }
                        }

                        UiButton {
                            id: infoButton
                            implicitHeight: 31
                            implicitWidth: parent.width
                            text: qsTranslate("Application", "More info")
                            buttonRadius: 20
                            fontSize: 20
                            pressedScale: 0.95
                            allowDuringWrite: true
                            onClicked: {
                                moreInfoRequested(model.uuid)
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
            anchors.top: toolbar.bottom
            anchors.bottom: applyModsButton.top
            anchors.margins: 16
            clip: true
            boundsBehavior: Flickable.DragOverBounds
            flickDeceleration: 5000
            maximumFlickVelocity: 2500
            visible: gridViewMode
            ScrollBar.vertical: UiScrollBar {}
            TapHandler { onTapped: selectedModUuids = [] }

            property int gridWidth: width - 16
            property int cols: Math.max(2, Math.floor(gridWidth / 210))
            cellWidth: Math.floor(gridWidth / cols)
            cellHeight: 300

            model: modsModel

            Text {
                anchors.centerIn: parent
                text: qsTranslate("Application", "No mods installed.\nClick 'Install %1 Mod' to get started.").arg(modFileExt)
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
                        onClicked: toggleSelection(model.uuid)
                    }

                    Column {
                        anchors.fill: parent
                        anchors.margins: 6
                        spacing: 6

                        UiRoundedImage {
                            id: gridThumbContainer
                            width: 140
                            height: 140
                            anchors.horizontalCenter: parent.horizontalCenter
                            radius: 55
                            source: model.thumbnailPath || ""
                            name: model.name
                            initialSize: 40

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
                            text: qsTranslate("Application", "By: %1").arg(model.author)
                            elide: Text.ElideRight
                        }

                        UiButton {
                            implicitHeight: 32
                            implicitWidth: parent.width
                            text: model.enabled ? qsTranslate("Application", "Enabled") : qsTranslate("Application", "Disabled")
                            buttonColor: model.enabled ? Theme.modEnabled : Theme.accentDisabled
                            hoverColor: model.enabled ? Theme.accentDark : Theme.modDisabledHover
                            pressedColor: model.enabled ? Theme.modEnabledPressed : Theme.modDisabledPressed
                            buttonRadius: 16
                            fontSize: 16
                            pressedScale: 0.95
                            onClicked: {
                                var newState = !model.enabled
                                modsModel.setProperty(index, "enabled", newState)
                                modToggled(model.uuid, newState)
                            }
                        }

                        UiButton {
                            implicitHeight: 26
                            implicitWidth: parent.width
                            text: qsTranslate("Application", "More info")
                            buttonRadius: 13
                            fontSize: 14
                            pressedScale: 0.95
                            allowDuringWrite: true
                            onClicked: moreInfoRequested(model.uuid)
                        }
                    }
                }
            }
        }

        Row {
            anchors.left: parent.left
            anchors.leftMargin: 16
            anchors.verticalCenter: applyModsButton.verticalCenter
            visible: modCount > 0
            spacing: 12

            Rectangle {
                y: (stateHeadline.height - height) / 2
                width: 10
                height: 10
                radius: 5
                color: changesToApplyCount > 0 ? Theme.warning : Theme.modEnabled
            }

            Column {
                Text {
                    id: stateHeadline
                    text: {
                        if (changesToApplyCount === 0) return qsTranslate("Application", "All changes applied")
                        if (changesToApplyCount === 1) return qsTranslate("Application", "1 change to apply")
                        return qsTranslate("Application", "%1 changes to apply").arg(changesToApplyCount)
                    }
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeNormal
                }
                Text {
                    text: {
                        if (inGameCount === 0) return qsTranslate("Application", "No mods in game")
                        if (modCount === 1) return qsTranslate("Application", "1 of 1 mod in game")
                        return qsTranslate("Application", "%1 of %2 mods in game").arg(inGameCount).arg(modCount)
                    }
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                }
            }
        }

        UiFloatingButton {
            anchors.right: applyModsButton.left
            anchors.rightMargin: 10
            anchors.verticalCenter: applyModsButton.verticalCenter
            visible: inGameCount > 0
            text: qsTranslate("Application", "Remove from Game")
            buttonColor: Theme.card
            hoverColor: Theme.cardHover
            pressedColor: Theme.cardPressed
            textColor: Theme.text
            onClicked: clearModsRequested()
        }

        UiFloatingButton {
            id: applyModsButton
            objectName: "tutorialApplyButton"
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 16
            iconName: "play"
            working: gameWriteState.busy
            text: {
                if (!gameWriteState.busy)
                    return qsTranslate("Application", "Apply Mods")
                if (gameWriteState.progress < 0)
                    return qsTranslate("Application", "Working...")
                return qsTranslate("Application", "Working... %1%").arg(gameWriteState.progress)
            }
            onClicked: applyModsRequested()
        }
    }

    function toggleSelection(modUuid) {
        var position = selectedModUuids.indexOf(modUuid)
        var newList = selectedModUuids.slice()
        if (position !== -1)
            newList.splice(position, 1)
        else
            newList.push(modUuid)
        selectedModUuids = newList
        // Esc reaches the page only while it has the focus, so a dialog opened over it still closes with Esc.
        modManagerPage.forceActiveFocus()
        modSelected(modUuid)
    }

    function loadMods(modList) {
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
}
