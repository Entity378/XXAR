import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Item {
    id: root
    visible: false
    anchors.fill: parent
    z: 2000
    objectName: "audioMatchDialog"

    property bool closing: false
    property bool isMatching: false
    property int matchProgress: 0
    property int matchCurrent: 0
    property int matchTotal: 0
    property string selectedFilePath: ""
    property string selectedFileName: ""
    property string matchStatus: ""
    property bool languageOnly: false

    signal fileSelectionRequested()
    signal matchStartRequested(string filePath, bool languageOnly)
    signal matchCancelled()

    onVisibleChanged: {
        if (visible) {
            isMatching = false
            matchProgress = 0
            matchCurrent = 0
            matchTotal = 0
            matchStatus = ""
        }
    }

    Timer {
        id: hideTimer
        interval: 200
        onTriggered: {
            visible = false
            closing = false
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.withAlpha(Theme.shadow, 0.5)
        opacity: (!closing && visible) ? 1.0 : 0.0
        Behavior on opacity { NumberAnimation { duration: 200 } }

        UiOverlayBackdropMouseArea {}
    }

    Rectangle {
        id: dialog
        width: Math.min(550, parent.width - 40)
        height: Math.min(contentCol.height + 60, parent.height - 80)
        anchors.centerIn: parent
        color: Theme.page
        radius: 20
        border.color: Theme.border
        border.width: 1
        scale: (!closing && visible) ? 1.0 : 0.9
        opacity: (!closing && visible) ? 1.0 : 0.0
        Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
        Behavior on opacity { NumberAnimation { duration: 200 } }

        Column {
            id: contentCol
            width: parent.width - 60
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 30
            spacing: 20

            Item { height: 10; width: 1 }

            Image {
                source: Theme.asset("AriaScared.png")
                width: 160
                height: 160
                fillMode: Image.PreserveAspectFit
                mipmap: true
                anchors.horizontalCenter: parent.horizontalCenter
            }

            Text {
                text: qsTranslate("Application", "Find Matching Sound")
                color: Theme.accent
                font.family: Theme.fontFamily
                font.pixelSize: 24
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
            }

            Column {
                width: parent.width
                spacing: 8

                Text {
                    text: qsTranslate("Application", "⚠️ Experimental Beta Feature")
                    color: Theme.accent
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                    font.bold: true
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                }

                Text {
                    text: qsTranslate("Application", "Audio matching is still being tested. Results may not always be accurate.")
                    color: Theme.textBody
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    lineHeight: 1.4
                }

                Text {
                    text: qsTranslate("Application", "Note: First time matching can take up to an hour as audio fingerprints are being cached.")
                    color: Theme.textDescription
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    font.italic: true
                    wrapMode: Text.WordWrap
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    lineHeight: 1.4
                }
            }

            Column {
                width: parent.width
                spacing: 12

                Text {
                    text: qsTranslate("Application", "Select Recording")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 14
                }

                Rectangle {
                    width: parent.width
                    height: 50
                    color: Theme.field
                    radius: 10
                    border.color: Theme.border
                    border.width: 1

                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 15
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.right: browseBtn.left
                        anchors.rightMargin: 10
                        text: root.selectedFileName || qsTranslate("Application", "No file selected")
                        color: root.selectedFileName ? Theme.text : Theme.textDescription
                        font.family: Theme.fontFamily
                        font.pixelSize: 13
                        elide: Text.ElideMiddle
                    }

                    Rectangle {
                        id: browseBtn
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        width: 90
                        height: 34
                        color: browseMouse.pressed ? Theme.accentDark : (browseMouse.containsMouse ? Theme.accentLight : Theme.accent)
                        radius: 8
                        scale: browseMouse.pressed ? 0.97 : (browseMouse.containsMouse ? 1.03 : 1.0)
                        Behavior on scale { NumberAnimation { duration: 100 } }
                        Behavior on color { ColorAnimation { duration: 100 } }

                        Text {
                            anchors.centerIn: parent
                            text: qsTranslate("Application", "Browse...")
                            color: Theme.textOnAccent
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                        }

                        MouseArea {
                            id: browseMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.fileSelectionRequested()
                        }
                    }
                }
            }

            Row {
                width: parent.width
                spacing: 10
                visible: !root.isMatching

                Rectangle {
                    id: languageOnlyBox
                    width: 20
                    height: 20
                    radius: 4
                    color: root.languageOnly ? Theme.accent : Theme.field
                    border.color: root.languageOnly ? Theme.accent : Theme.border
                    border.width: 1
                    anchors.verticalCenter: parent.verticalCenter
                    Behavior on color { ColorAnimation { duration: 100 } }
                    Behavior on border.color { ColorAnimation { duration: 100 } }

                    Text {
                        anchors.centerIn: parent
                        text: "✓"
                        color: Theme.textOnAccent
                        font.pixelSize: 14
                        font.bold: true
                        visible: root.languageOnly
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.languageOnly = !root.languageOnly
                    }
                }

                Text {
                    text: qsTranslate("Application", "Match only in current language folder")
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    anchors.verticalCenter: parent.verticalCenter

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.languageOnly = !root.languageOnly
                    }
                }
            }

            Column {
                width: parent.width
                spacing: 12
                visible: root.isMatching

                Rectangle {
                    width: parent.width
                    height: 8
                    radius: 4
                    color: Theme.field

                    Rectangle {
                        width: parent.width * (root.matchProgress / 100)
                        height: parent.height
                        radius: 4
                        color: Theme.accent
                        Behavior on width { NumberAnimation { duration: 150 } }
                    }
                }

                Text {
                    text: root.matchProgress + "%"
                    color: Theme.accent
                    font.family: Theme.fontFamily
                    font.pixelSize: 16
                    anchors.horizontalCenter: parent.horizontalCenter
                }

                Text {
                    text: root.matchStatus || (qsTranslate("Application", "Matching... %1/%2 sounds").arg(root.matchCurrent).arg(root.matchTotal))
                    color: Theme.textDescription
                    font.family: Theme.fontFamily
                    font.pixelSize: 13
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }
            }

            RowLayout {
                spacing: 20
                width: parent.width

                Item { Layout.fillWidth: true }

                Rectangle {
                    width: 120
                    height: 45
                    color: Theme.accentDisabled
                    radius: Theme.radiusMedium
                    scale: cancelMouse.pressed ? 0.97 : (cancelMouse.containsMouse ? 1.03 : 1.0)
                    Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }

                    Text {
                        anchors.centerIn: parent
                        text: qsTranslate("Application", "Cancel")
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeNormal
                    }

                    MouseArea {
                        id: cancelMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (root.isMatching) {
                                root.matchCancelled()
                            }
                            root.closing = true
                            hideTimer.start()
                        }
                    }
                }

                Rectangle {
                    width: 140
                    height: 45
                    color: (!root.selectedFilePath || root.isMatching) ? Theme.buttonDisabled : (startMouse.pressed ? Theme.accentDark : startMouse.containsMouse ? Theme.accentLight : Theme.accent)
                    radius: Theme.radiusMedium
                    opacity: (!root.selectedFilePath || root.isMatching) ? 0.5 : 1.0
                    scale: (root.selectedFilePath && !root.isMatching && startMouse.pressed) ? 0.97 : ((root.selectedFilePath && !root.isMatching && startMouse.containsMouse) ? 1.03 : 1.0)
                    Behavior on scale { NumberAnimation { duration: Theme.animationDuration } }
                    Behavior on color { ColorAnimation { duration: 100 } }

                    Row {
                        anchors.centerIn: parent
                        spacing: 8

                        Item {
                            width: 18
                            height: 18
                            visible: root.isMatching

                            RotationAnimation on rotation {
                                from: 0
                                to: 360
                                duration: 1000
                                loops: Animation.Infinite
                                running: root.isMatching
                            }

                            Canvas {
                                id: audioMatchSpinnerCanvas
                                anchors.fill: parent
                                onPaint: {
                                    var ctx = getContext("2d");
                                    ctx.reset();
                                    ctx.beginPath();
                                    ctx.arc(9, 9, 7, 0, Math.PI * 1.5);
                                    ctx.strokeStyle = Theme.accentDark;
                                    ctx.lineWidth = 2;
                                    ctx.stroke();
                                }

                                Connections {
                                    target: uiTheme
                                    function onThemeChanged() { audioMatchSpinnerCanvas.requestPaint() }
                                }
                            }
                        }

                        Text {
                            text: root.isMatching ? qsTranslate("Application", "Matching...") : qsTranslate("Application", "Start Matching")
                            color: (!root.selectedFilePath || root.isMatching) ? Theme.textSecondary : Theme.textOnAccent
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeNormal
                        }
                    }

                    UiMouseArea {
                        id: startMouse
                        anchors.fill: parent
                        enabled: root.selectedFilePath && !root.isMatching
                        hoverEnabled: enabled
                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                        onClicked: {
                            root.isMatching = true
                            root.matchStartRequested(root.selectedFilePath, root.languageOnly)
                        }
                    }
                }

                Item { Layout.fillWidth: true }
            }

            Item { height: 5; width: 1 }
        }
    }

    function show() {
        visible = true
    }

    function hide() {
        closing = true
        hideTimer.start()
    }

    function setSelectedFile(filePath) {
        selectedFilePath = filePath
        var parts = filePath.split("/")
        selectedFileName = parts[parts.length - 1]
    }

    function setProgress(current, total) {
        matchCurrent = current
        matchTotal = total
        if (total > 0) {
            matchProgress = Math.round(100 * current / total)
        }
    }

    function setStatus(message) {
        matchStatus = message
    }

    function setMatching(matching) {
        isMatching = matching
    }
}
