import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Rectangle {
    id: box

    property bool narrow: false
    property real cursorMs: 0
    property var modes: ({ "seg": "fields", "trk": "fields", "clip": "fields" })
    property string tab: "seg"
    readonly property int contentTop: 12
    readonly property int sectionHeaderHeight: 21
    readonly property var segment: hircEditorBackend.segment
    readonly property bool onSegmentPage: (hircEditorBackend.page || {}).kind === "segment"
    readonly property var fields: hircEditorBackend.timelineFields
    readonly property var options: hircEditorBackend.options
    readonly property var clip: fields.clip || {}
    readonly property bool eventClip: !clip.src && !!clip.event_id
    readonly property string cueTip: qsTranslate("Application", "Named markers. They count only for transition rules that use cues: Exit source at Next cue or Next custom cue, Sync to Random cue or Random custom cue, or a Cue filter with their name.")
    signal sourcePickerRequested(Item anchor, var target)

    function setMode(key, mode) {
        modes = Object.assign({}, modes, { [key]: mode })
    }

    function advanced(key) {
        return modes[key] === "adv"
    }

    radius: 20
    color: Theme.window

    UiPillTabs {
        id: narrowTabs
        visible: box.narrow
        z: 2
        anchors.right: parent.right
        anchors.rightMargin: 12
        y: box.contentTop + Math.max(0, box.sectionHeaderHeight - height) / 2
        tabHeight: 20
        allowDuringWrite: true
        current: box.tab
        items: [
            { key: "seg", text: qsTranslate("Application", "Segment") },
            { key: "trk", text: qsTranslate("Application", "Track") },
            { key: "clip", text: qsTranslate("Application", "Clip") }
        ]
        onPicked: function(key) { box.tab = key }
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        anchors.topMargin: box.contentTop
        anchors.bottomMargin: 12
        spacing: 0

        // The three preferred widths are the sections' shares of the row, which grows them in that ratio.
        Section {
            key: "seg"
            Layout.preferredWidth: 250
            titleItem: Row {
                spacing: 10
                Text {
                    text: box.onSegmentPage ? qsTranslate("Application", "SEGMENT") : qsTranslate("Application", "SEGMENT %1").arg(String(box.segment.id))
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    font.letterSpacing: 1
                    anchors.verticalCenter: parent.verticalCenter
                }
                Rectangle { width: 9; height: 9; radius: 3; color: box.segment.color || Theme.textFaint; anchors.verticalCenter: parent.verticalCenter }
            }

            UiFieldGrid {
                Layout.fillWidth: true
                fixedColumns: 3
                columnSpacing: 12
                rowSpacing: 10
                visible: !box.advanced("seg")
                PropField { label: qsTranslate("Application", "Entry cue"); UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; value: hircEditorBackend.formatTime(box.segment.entry || 0); onCommitted: function(text) { hircEditorBackend.setSegmentField("entry", text) } } }
                PropField { label: qsTranslate("Application", "Exit cue"); UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; value: hircEditorBackend.formatTime(box.segment.exit || 0); onCommitted: function(text) { hircEditorBackend.setSegmentField("exit", text) } } }
                PropField { label: qsTranslate("Application", "Duration"); UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; value: hircEditorBackend.formatTime(box.segment.dur || 0); onCommitted: function(text) { hircEditorBackend.setSegmentField("dur", text) } } }
                PropField {
                    label: qsTranslate("Application", "Tempo (BPM)")
                    UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; numeric: true; value: String(Math.round((box.segment.tempo || 0) * 1000) / 1000); onCommitted: function(text) { hircEditorBackend.setSegmentField("tempo", text) } }
                }
                PropField {
                    label: qsTranslate("Application", "Time signature")
                    RowLayout {
                        width: parent.width
                        spacing: 4
                        UiTextBox { Layout.fillWidth: true; boxHeight: 31; fontSize: 13; numeric: true; value: String(box.segment.sig_n || 4); onCommitted: function(text) { hircEditorBackend.setSegmentField("sig_n", text) } }
                        Text { text: "/"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                        UiSelectBox {
                            Layout.fillWidth: true
                            boxHeight: 31
                            fontSize: 13
                            options: [2, 4, 8, 16].map(function(value) { return { text: String(value), value: value } })
                            value: box.segment.sig_d || 4
                            onPicked: function(value) { hircEditorBackend.setSegmentField("sig_d", Number(value)) }
                        }
                    }
                }
            }
            UiFieldGrid {
                Layout.fillWidth: true
                fixedColumns: 3
                columnSpacing: 12
                rowSpacing: 10
                visible: box.advanced("seg")
                PropField {
                    label: qsTranslate("Application", "Grid period (ms)"); tip: qsTranslate("Application", "Only used by transitions that leave at Next grid.")
                    UiTextBox {
                        width: parent.width; boxHeight: 31; fontSize: 13; numeric: true
                        value: String(Math.round((box.segment.grid_period || box.segment.bar_ms) * 1000) / 1000)
                        onCommitted: function(text) { hircEditorBackend.setSegmentField("grid_period", text) }
                    }
                }
                PropField {
                    label: qsTranslate("Application", "Grid offset (ms)"); tip: qsTranslate("Application", "Only used by transitions that leave at Next grid.")
                    UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; numeric: true; value: String(Math.round((box.segment.grid_offset || 0) * 1000) / 1000); onCommitted: function(text) { hircEditorBackend.setSegmentField("grid_offset", text) } }
                }
                PropField {
                    label: qsTranslate("Application", "Meter")
                    UiCheckLabel { boxHeight: 31; fontSize: 13; text: qsTranslate("Application", "Own tempo"); checked: box.segment.meter_override === true; onToggledByUser: function(on) { hircEditorBackend.setSegmentField("meter_override", on) } }
                }
                PropField {
                    Layout.columnSpan: 3
                    label: qsTranslate("Application", "Custom cues")
                    tip: box.cueTip
                    RowLayout {
                        width: parent.width
                        spacing: 4
                        readonly property var cues: box.segment.cues || []
                        readonly property var cue: cues.length ? cues[Math.min(box.fields.cue_index || 0, cues.length - 1)] : null
                        UiSelectBox {
                            visible: parent.cue !== null
                            Layout.fillWidth: true
                            Layout.preferredWidth: 140
                            boxHeight: 31
                            fontSize: 13
                            options: parent.cues.map(function(cue, index) { return { text: (index + 1) + ". " + (cue.name || qsTranslate("Application", "(unnamed)")), value: index } })
                            value: box.fields.cue_index || 0
                            onPicked: function(value) { hircEditorBackend.selectCue(Number(value)) }
                        }
                        UiTextBox {
                            visible: parent.cue !== null
                            Layout.fillWidth: true
                            Layout.preferredWidth: 100
                            boxHeight: 31
                            fontSize: 13
                            value: parent.cue ? parent.cue.name : ""
                            onCommitted: function(text) { hircEditorBackend.renameCue(text) }
                        }
                        UiTextBox {
                            visible: parent.cue !== null
                            Layout.preferredWidth: 92
                            boxHeight: 31
                            fontSize: 13
                            value: parent.cue ? hircEditorBackend.formatTime(parent.cue.ms) : ""
                            onCommitted: function(text) { hircEditorBackend.setCueTime(text) }
                        }
                        UiGlyphButton {
                            visible: parent.cue !== null
                            implicitWidth: 33
                            implicitHeight: 31
                            iconName: "remove"
                            buttonColor: Theme.editorButton
                            hoverColor: Theme.editorButtonHover
                            onClicked: hircEditorBackend.removeCue()
                            UiTipArea { text: qsTranslate("Application", "Remove this cue"); hoverSource: parent }
                        }
                        Text {
                            visible: parent.cue === null
                            Layout.fillWidth: true
                            text: qsTranslate("Application", "None yet")
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
                        UiToggleButton {
                            text: qsTranslate("Application", "+ Cue")
                            boxHeight: 31
                            fontSize: 13
                            radius: 8
                            tip: qsTranslate("Application", "Add a custom cue at the cursor")
                            onClicked: hircEditorBackend.addCue(box.cursorMs)
                        }
                    }
                }
            }
        }

        Separator { visible: !box.narrow }

        Section {
            id: trackSection
            key: "trk"
            Layout.preferredWidth: 170
            note: box.fields.trk_note || ""
            hasContent: box.fields.has_track === true
            titleTruncated: trackTitle.truncated
            titleItem: Text {
                id: trackTitle
                width: Math.min(implicitWidth, trackSection.titleWidth)
                text: box.fields.has_track ? qsTranslate("Application", "TRACK %1").arg(String(box.fields.track_id)) : qsTranslate("Application", "NO TRACK")
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: 11
                font.letterSpacing: 1
                elide: Text.ElideRight
            }
            titleTip: box.fields.has_track ? qsTranslate("Application", "Track %1").arg(String(box.fields.track_id)) : ""

            UiFieldGrid {
                Layout.fillWidth: true
                fixedColumns: box.narrow ? 3 : 2
                columnSpacing: 12
                rowSpacing: 10
                visible: box.fields.has_track === true && !box.advanced("trk")
                PropField {
                    label: qsTranslate("Application", "Volume (dB)")
                    UiTextBox {
                        width: parent.width; boxHeight: 31; fontSize: 13; numeric: true; placeholder: qsTranslate("Application", "none")
                        value: box.fields.vol || ""
                        onCommitted: function(text) { hircEditorBackend.setTrackVolume(box.fields.track_id, text) }
                    }
                }
                PropField {
                    label: qsTranslate("Application", "Track type")
                    tip: box.fields.type_tip || ""
                    RowLayout {
                        width: parent.width
                        spacing: 4
                        UiSelectBox {
                            Layout.fillWidth: true
                            boxHeight: 31
                            fontSize: 13
                            // Switch shows only on a track that is one already, since a track can't become a Switch track.
                            options: box.options.track_types.filter(function(choice) { return choice.value !== 3 || box.fields.type === 3 })
                            value: box.fields.type
                            onPicked: function(value) { hircEditorBackend.setTrackType(box.fields.track_id, Number(value)) }
                        }
                        Text {
                            visible: (box.fields.nsub || 1) > 1
                            text: "×" + (box.fields.nsub || 1)
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            UiTipArea { text: qsTranslate("Application", "Subtracks of this track") }
                        }
                    }
                }
            }
            UiFieldGrid {
                Layout.fillWidth: true
                fixedColumns: box.narrow ? 3 : 2
                columnSpacing: 12
                rowSpacing: 10
                visible: box.fields.has_track === true && box.advanced("trk")
                PropField {
                    label: qsTranslate("Application", "Source list")
                    tip: qsTranslate("Application", "The WEMs the track loads. A clip plays only a WEM that is in this list; picking a source keeps the list in step.")
                    UiSelectBox {
                        width: parent.width; boxHeight: 31; fontSize: 13
                        options: (box.fields.src_list || []).map(function(id, index, list) { return { text: qsTranslate("Application", "Entry %1 of %2").arg(index + 1).arg(list.length), value: index } })
                        value: box.fields.source_index || 0
                        onPicked: function(value) { hircEditorBackend.selectSourceEntry(Number(value)) }
                    }
                }
                PropField {
                    label: qsTranslate("Application", "WEM id")
                    UiTextBox {
                        width: parent.width; boxHeight: 31; fontSize: 13; numeric: true
                        value: (box.fields.src_list || []).length ? String(box.fields.src_list[box.fields.source_index || 0]) : ""
                        onCommitted: function(text) { hircEditorBackend.setSourceEntry(box.fields.source_index || 0, text) }
                    }
                }
            }
        }

        Separator { visible: !box.narrow }

        Section {
            key: "clip"
            Layout.preferredWidth: 300
            hasContent: box.fields.has_clip === true
            titleItem: Row {
                spacing: 5
                Text {
                    text: box.fields.has_track ? qsTranslate("Application", "CLIP") : qsTranslate("Application", "NO CLIP")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    font.letterSpacing: 1
                    anchors.verticalCenter: parent.verticalCenter
                }
                Row {
                    visible: (box.fields.clip_count || 0) > 1
                    spacing: 3
                    anchors.verticalCenter: parent.verticalCenter
                    Repeater {
                        model: (box.fields.clip_count || 0) > 1 ? box.fields.clip_count : 0
                        UiToggleButton {
                            text: String(index + 1)
                            boxHeight: 20
                            fontSize: 10
                            sidePadding: 7
                            allowDuringWrite: true
                            checked: box.fields.clip_index === index
                            onClicked: hircEditorBackend.selectClip(box.fields.track_id, index)
                        }
                    }
                }
                Text {
                    visible: box.fields.has_track === true && ((box.fields.clip_count || 0) > 1 || !box.fields.has_clip)
                    text: box.fields.has_clip ? qsTranslate("Application", "OF %1").arg(box.fields.clip_count) : qsTranslate("Application", "NONE ON THIS TRACK")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    font.letterSpacing: 1
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            UiFieldGrid {
                Layout.fillWidth: true
                fixedColumns: 3
                columnSpacing: 12
                rowSpacing: 10
                visible: box.fields.has_clip === true && !box.advanced("clip")
                PropField {
                    label: qsTranslate("Application", "Source")
                    tip: qsTranslate("Application", "Pick another WEM of the game or of this draft, type an id, or add a new one. Only the source changes: Replace audio… in the track menu also re-times the segment.")
                    Rectangle {
                        id: sourceButton
                        width: parent.width
                        height: 31
                        radius: 9
                        color: Theme.editorPanel
                        border.width: 1
                        border.color: sourceMouse.containsMouse ? Theme.accent : Theme.editorBorder
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 9
                            anchors.rightMargin: 2
                            spacing: 6
                            Text { text: box.eventClip ? qsTranslate("Application", "Event %1").arg(String(box.clip.event_id)) : String(box.clip.src || ""); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
                            Text { Layout.fillWidth: true; text: box.fields.src_name || ""; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 13; elide: Text.ElideRight }
                            UiSvgIcon { visible: !box.eventClip; Layout.preferredWidth: 20; Layout.preferredHeight: 20; name: "drop-down"; color: Theme.textFaint }
                        }
                        UiMouseArea {
                            id: sourceMouse
                            anchors.fill: parent
                            enabled: !box.eventClip
                            hoverEnabled: true
                            dimParentWhileLocked: false
                            cursorShape: Qt.PointingHandCursor
                            onClicked: box.sourcePickerRequested(sourceButton, { tid: box.fields.track_id, ci: box.fields.clip_index, new_sub: false })
                        }
                    }
                }
                PropField { visible: !box.eventClip; label: qsTranslate("Application", "Source length"); ReadOnly { text: hircEditorBackend.formatTime(box.clip.src_dur || 0) } }
                PropField {
                    visible: !box.eventClip
                    label: qsTranslate("Application", "Heard")
                    tip: qsTranslate("Application", "Where the clip is heard in the segment: from Play at + Begin trim to Play at + Source length + End trim.")
                    ReadOnly { text: hircEditorBackend.formatTime(box.clip.span_a || 0) + " → " + hircEditorBackend.formatTime(box.clip.span_b || 0) }
                }
                PropField { label: qsTranslate("Application", "Play at"); UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; value: hircEditorBackend.formatTime(box.clip.play_at || 0); onCommitted: function(text) { hircEditorBackend.setClipField("play_at", text) } } }
                PropField { visible: !box.eventClip; label: qsTranslate("Application", "Begin trim"); tip: qsTranslate("Application", "Where the clip goes past the ends of its WEM, the WEM repeats: with a Begin trim below 0 or an End trim above 0."); UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; value: hircEditorBackend.formatTime(box.clip.begin_trim || 0); onCommitted: function(text) { hircEditorBackend.setClipField("begin_trim", text) } } }
                PropField { visible: !box.eventClip; label: qsTranslate("Application", "End trim"); tip: qsTranslate("Application", "Where the clip goes past the ends of its WEM, the WEM repeats: with a Begin trim below 0 or an End trim above 0."); UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; value: hircEditorBackend.formatTime(box.clip.end_trim || 0); onCommitted: function(text) { hircEditorBackend.setClipField("end_trim", text) } } }
            }
            UiFieldGrid {
                Layout.fillWidth: true
                fixedColumns: 3
                columnSpacing: 12
                rowSpacing: 10
                visible: box.fields.has_clip === true && box.advanced("clip")
                PropField {
                    visible: !box.eventClip
                    label: qsTranslate("Application", "Fade in (ms)"); tip: qsTranslate("Application", "Also set by dragging the white handle at the start of the clip.")
                    UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; numeric: true; value: String(Math.round((box.clip.fade_in || 0) * 1000) / 1000); onCommitted: function(text) { hircEditorBackend.setClipField("fade_in", text) } }
                }
                PropField {
                    visible: !box.eventClip
                    label: qsTranslate("Application", "Fade-in curve")
                    UiSelectBox { width: parent.width; boxHeight: 31; fontSize: 13; options: box.options.curves; value: box.clip.curve_in; onPicked: function(value) { hircEditorBackend.setClipField("curve_in", value) } }
                }
                PropField {
                    label: qsTranslate("Application", "Subtrack")
                    tip: qsTranslate("Application", "The subtrack this clip belongs to: each pass plays the clips of one subtrack. Add or remove subtracks from the track menu (…).")
                    UiSelectBox {
                        width: parent.width; boxHeight: 31; fontSize: 13
                        options: { var list = []; for (var i = 0; i < (box.fields.nsub || 1); i++) list.push({ text: qsTranslate("Application", "%1 of %2").arg(i + 1).arg(box.fields.nsub || 1), value: i }); return list }
                        value: box.clip.sub
                        onPicked: function(value) { hircEditorBackend.setClipField("sub", value) }
                    }
                }
                PropField {
                    visible: !box.eventClip
                    label: qsTranslate("Application", "Fade out (ms)"); tip: qsTranslate("Application", "Also set by dragging the white handle at the end of the clip.")
                    UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; numeric: true; value: String(Math.round((box.clip.fade_out || 0) * 1000) / 1000); onCommitted: function(text) { hircEditorBackend.setClipField("fade_out", text) } }
                }
                PropField {
                    visible: !box.eventClip
                    label: qsTranslate("Application", "Fade-out curve")
                    UiSelectBox { width: parent.width; boxHeight: 31; fontSize: 13; options: box.options.curves; value: box.clip.curve_out; onPicked: function(value) { hircEditorBackend.setClipField("curve_out", value) } }
                }
                PropField {
                    visible: !box.eventClip
                    label: qsTranslate("Application", "Source id")
                    tip: qsTranslate("Application", "Changes only the id in this clip: the source length and the track's source list stay as they are.")
                    UiTextBox { width: parent.width; boxHeight: 31; fontSize: 13; numeric: true; value: String(box.clip.src || ""); onCommitted: function(text) { hircEditorBackend.setClipSourceOnly(text) } }
                }
            }
        }
    }

    component Separator: Rectangle {
        Layout.fillHeight: true
        Layout.preferredWidth: 1
        Layout.leftMargin: 16
        Layout.rightMargin: 16
        color: Theme.divider
    }

    component Section: ColumnLayout {
        id: section
        property string key: ""
        property string note: ""
        property string titleTip: ""
        property alias titleItem: titleRow.data
        property bool titleTruncated: false
        property bool hasContent: true
        readonly property real titleWidth: titleHolder.width
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.alignment: Qt.AlignTop
        visible: !box.narrow || box.tab === key
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: box.sectionHeaderHeight
            Layout.rightMargin: box.narrow ? 210 : 0
            spacing: 6
            Item {
                id: titleHolder
                Layout.fillWidth: true
                Layout.preferredHeight: box.sectionHeaderHeight
                clip: true
                UiTipArea { text: titleRow.implicitWidth > parent.width || section.titleTruncated ? section.titleTip : "" }
                Row {
                    id: titleRow
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Rectangle {
                visible: section.hasContent
                Layout.preferredWidth: modeRow.implicitWidth + 4
                Layout.preferredHeight: box.narrow ? narrowTabs.height : modeRow.implicitHeight + 4
                radius: height / 2
                color: Theme.editorPanel
                Row {
                    id: modeRow
                    anchors.centerIn: parent
                    spacing: 0
                    ModeButton { text: qsTranslate("Application", "Fields"); selected: !box.advanced(section.key); onClicked: box.setMode(section.key, "fields") }
                    ModeButton {
                        text: qsTranslate("Application", "Advanced")
                        selected: box.advanced(section.key)
                        dot: section.note !== "" && !selected
                        tip: section.note
                        onClicked: box.setMode(section.key, "adv")
                    }
                }
            }
        }
    }

    component ModeButton: Rectangle {
        id: mode
        property string text: ""
        property bool selected: false
        property bool dot: false
        property string tip: ""
        signal clicked()
        width: modeLabel.implicitWidth + 12 + (dot ? 10 : 0)
        height: box.narrow ? narrowTabs.height - 4 : 16
        radius: height / 2
        color: selected ? Theme.accent : "transparent"
        Row {
            anchors.centerIn: parent
            spacing: 5
            Text {
                id: modeLabel
                text: mode.text
                color: mode.selected ? Theme.textOnAccent : modeMouse.containsMouse ? Theme.text : Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: box.narrow ? 12 : 10
                anchors.verticalCenter: parent.verticalCenter
            }
            Rectangle {
                visible: mode.dot
                width: 5
                height: 5
                radius: 2.5
                color: Theme.accent
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        UiMouseArea {
            id: modeMouse
            anchors.fill: parent
            hoverEnabled: true
            allowDuringWrite: true
            dimParentWhileLocked: false
            cursorShape: Qt.PointingHandCursor
            onClicked: mode.clicked()
        }
        UiTipArea { text: mode.dot ? mode.tip : ""; hoverSource: modeMouse }
    }

    component PropField: UiLabeledField {
        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        labelSize: 12
    }

    component ReadOnly: Text {
        width: parent ? parent.width : 100
        height: 31
        verticalAlignment: Text.AlignVCenter
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: 13
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: 10
        elide: Text.ElideRight
    }
}
