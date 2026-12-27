import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Effects
import "../app"
import "../components"

Item {
    id: audioConversionPage
    objectName: "audioConversionPage"
    clip: true

    signal browseInputFileRequested()
    signal browseInputDirectoryRequested()
    signal browseOutputDirectoryRequested()
    signal convertAudioRequested(int mode, string inputPath, string outputPath, int sampleRate, bool normalize, int lufs)
    signal normalizeAudioToggled(bool checked)
    signal normalizeTargetLufsSet(int lufs)

    property string inputPath: ""
    property string outputPath: ""
    property int currentMode: 0
    property bool converting: false
    property bool normalizeChecked: true
    property int normalizeTargetLufs: -9
    property string logText: ""

    UiPageFrame {
        UiScrollColumn {
            anchors.fill: parent
            anchors.margins: Theme.spacingMedium
            spacing: Theme.spacingMedium
            minimumColumnHeight: height

            Text {
                text: qsTranslate("Application", "Conversion Mode")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
            }

            UiComboBox {
                id: modeCombo
                itemHeight: Theme.buttonHeightLarge
                itemInset: 0
                indicatorColor: Theme.textSecondary
                showsFocus: true
                allowDuringWrite: true
                objectName: "tutorialModeCombo"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.buttonHeightLarge
                model: [
                    qsTranslate("Application", "WEM → WAV"),
                    qsTranslate("Application", "MP3/FLAC/OGG → WAV"),
                    qsTranslate("Application", "WAV → WEM")
                ]
                currentIndex: currentMode
                onCurrentIndexChanged: {
                    currentMode = currentIndex
                }
            }

            UiCheckLabel {
                text: qsTranslate("Application", "Normalize Audio")
                fontSize: Theme.fontSizeSmall
                boxHeight: 20
                spacing: 8
                tick.size: 20
                tick.radius: 4
                tick.fill: Theme.card
                tick.borderColor: Theme.textSecondary
                tick.tickSize: 16
                tick.fadeDuration: 100
                tick.checkedBorderWidth: 1
                checked: normalizeChecked
                allowDuringWrite: true
                onToggledByUser: function(on) {
                    normalizeChecked = on
                    normalizeAudioToggled(on)
                }
            }

            Row {
                spacing: Theme.spacingSmall
                visible: normalizeChecked
                leftPadding: 28

                Text {
                    text: qsTranslate("Application", "Target:")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    anchors.verticalCenter: parent.verticalCenter
                }

                UiSlider {
                    id: lufsSlider
                    fillOpacity: 0.7
                    handlePressedColor: Theme.accent
                    allowDuringWrite: true
                    from: -24
                    to: -5
                    stepSize: 1
                    value: normalizeTargetLufs
                    implicitWidth: 120
                    topPadding: 12
                    bottomPadding: 12
                    anchors.verticalCenter: parent.verticalCenter

                    onMoved: {
                        normalizeTargetLufs = Math.round(value)
                    }
                    onPressedChanged: {
                        if (!pressed) {
                            normalizeTargetLufsSet(normalizeTargetLufs)
                        }
                    }
                }

                Text {
                    text: normalizeTargetLufs === -9 ? qsTranslate("Application", "Default") : (normalizeTargetLufs + " LUFS")
                    color: Theme.accent
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            Text {
                text: qsTranslate("Application", "Input")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
                Layout.topMargin: Theme.spacingSmall
            }

            Rectangle {
                Layout.fillWidth: true
                height: Theme.buttonHeight
                color: Theme.card
                radius: Theme.radiusMedium

                TextInput {
                    id: inputField
                    objectName: "tutorialInputField"
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 14
                    verticalAlignment: Text.AlignVCenter
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                    selectByMouse: true
                    clip: true
                    text: inputPath

                    Text {
                        anchors.fill: parent
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        text: qsTranslate("Application", "Select file or directory")
                        visible: !inputField.text && !inputField.activeFocus
                    }
                }
            }

            RowLayout {
                objectName: "tutorialBrowseRow"
                Layout.fillWidth: true
                spacing: Theme.spacingSmall

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Browse File")
                    onClicked: browseInputFileRequested()
                }

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Browse Directory")
                    onClicked: browseInputDirectoryRequested()
                }
            }

            Text {
                text: qsTranslate("Application", "Output Settings")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
                Layout.topMargin: Theme.spacingSmall
            }

            Text {
                text: qsTranslate("Application", "Output Directory:")
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeSmall
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spacingSmall

                Rectangle {
                    Layout.fillWidth: true
                    height: Theme.buttonHeight
                    color: Theme.card
                    radius: Theme.radiusMedium

                    TextInput {
                        id: outputField
                        objectName: "tutorialOutputField"
                        anchors.fill: parent
                        anchors.leftMargin: 14
                        anchors.rightMargin: 14
                        verticalAlignment: Text.AlignVCenter
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        selectByMouse: true
                        clip: true
                        text: outputPath

                        Text {
                            anchors.fill: parent
                            verticalAlignment: Text.AlignVCenter
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            text: qsTranslate("Application", "Auto (same as input)")
                            visible: !outputField.text && !outputField.activeFocus
                        }
                    }
                }

                UiButton {
                    allowDuringWrite: true
                    text: qsTranslate("Application", "Browse")
                    onClicked: browseOutputDirectoryRequested()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.spacingSmall

                Text {
                    text: qsTranslate("Application", "Sample Rate (Hz):")
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fontSizeSmall
                }

                UiComboBox {
                    id: sampleRateCombo
                    allowDuringWrite: true
                    objectName: "tutorialSampleRate"
                    Layout.preferredWidth: 150
                    Layout.preferredHeight: Theme.buttonHeight
                    model: ["44100", "48000", "96000"]
                    currentIndex: 1
                }

                Item { Layout.fillWidth: true }
            }

            UiButton {
                allowDuringWrite: true
                objectName: "tutorialConvertButton"
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.buttonHeightLarge
                text: converting ? qsTranslate("Application", "Converting...") : qsTranslate("Application", "Convert Audio")
                enabled: !converting && inputField.text !== ""
                buttonColor: enabled ? Theme.accent : Theme.accentDisabled
                fontSize: Theme.fontSizeNormal
                onClicked: {
                    convertAudioRequested(
                        currentMode,
                        inputField.text,
                        outputField.text,
                        parseInt(sampleRateCombo.currentText),
                        normalizeChecked,
                        normalizeTargetLufs
                    )
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 8
                color: Theme.card
                radius: 4
                visible: converting

                Rectangle {
                    id: progressBar
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    width: parent.width * 0.5
                    color: Theme.accent
                    radius: 4

                    SequentialAnimation on width {
                        running: converting
                        loops: Animation.Infinite
                        NumberAnimation {
                            from: 0
                            to: progressBar.parent.width
                            duration: 1500
                            easing.type: Easing.InOutQuad
                        }
                    }
                }
            }

            Text {
                text: qsTranslate("Application", "Log:")
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fontSizeNormal
                font.bold: true
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 100
                color: Theme.window
                radius: Theme.radiusMedium

                ScrollView {
                    id: logView
                    anchors.fill: parent
                    anchors.margins: Theme.spacingSmall
                    clip: true

                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    ScrollBar.vertical.policy: ScrollBar.AsNeeded

                    TextEdit {
                        id: logTextEdit
                        width: parent.width
                        text: logText
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fontSizeSmall
                        readOnly: true
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true

                        Text {
                            anchors.centerIn: parent
                            text: qsTranslate("Application", "Conversion log will appear here...")
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fontSizeSmall
                            visible: logTextEdit.text === ""
                        }
                    }
                }
            }
        }
    }

    function setInputPath(path) {
        inputPath = path
        inputField.text = path
    }

    function setOutputPath(path) {
        outputPath = path
        outputField.text = path
    }

    function setConvertingState(isConverting) {
        converting = isConverting
    }

    function appendLog(message) {
        if (logText === "") {
            logText = message
        } else {
            logText += "\n" + message
        }
        logView.ScrollBar.vertical.position = 1 - logView.ScrollBar.vertical.size
    }
}
