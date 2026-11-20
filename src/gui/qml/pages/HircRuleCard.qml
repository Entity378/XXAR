import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

// One transition rule: where it applies, how the playing segment leaves and how the next one enters.
Rectangle {
    id: card

    property var rule: ({})
    property var playlistView: ({})
    property var options: hircEditorBackend.options
    property bool advancedOpen: false
    readonly property string repeatsText: qsTranslate("Application", "Applies when %1 repeats").arg(playlistView.seg_name || "")
    signal advancedToggled(bool open)

    function endOptions(current) {
        var list = [{ text: qsTranslate("Application", "Any segment"), value: "any" }]
        var segments = playlistView.segments || []
        var found = current === "any"
        for (var i = 0; i < segments.length; i++) {
            list.push({ text: segments[i].label, value: String(segments[i].id) })
            if (String(segments[i].id) === current)
                found = true
        }
        if (!found && current !== "multi")
            list.push({ text: qsTranslate("Application", "Object %1").arg(current), value: current })
        return list
    }

    function set(key, value) {
        hircEditorBackend.setRuleField(rule.id, key, value)
    }

    implicitHeight: column.implicitHeight + 20
    radius: 12
    color: Theme.raisedColor
    border.width: rule.hit ? 1 : 0
    border.color: Theme.primaryAccent

    ColumnLayout {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 10
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 9

        RepeatsBadge {
            visible: card.rule.hit === true && (card.playlistView.seg_name || "") !== ""
            Layout.maximumWidth: column.width
            Layout.bottomMargin: -3
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                text: qsTranslate("Application", "Rule %1").arg(card.rule.id)
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 12
                UiTipArea {
                    text: card.rule.index === 0
                          ? qsTranslate("Application", "Rule 1 (Any → Any) is used when no other rule matches, and it always stays.")
                          : qsTranslate("Application", "When several rules match a change, the lowest one in this list wins.")
                }
            }
            Text { text: qsTranslate("Application", "from"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            UiSelectBox {
                visible: card.rule.from !== "multi"
                Layout.fillWidth: true
                Layout.minimumWidth: 60
                Layout.preferredWidth: 150
                boxColor: Theme.surfaceDark
                options: card.endOptions(card.rule.from)
                value: card.rule.from
                onPicked: function(value) { card.set("from", value) }
            }
            Text {
                visible: card.rule.from === "multi"
                Layout.fillWidth: true
                text: card.rule.from_text
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 12
                elide: Text.ElideRight
            }
            Text { text: qsTranslate("Application", "to"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
            UiSelectBox {
                visible: card.rule.to !== "multi"
                Layout.fillWidth: true
                Layout.minimumWidth: 60
                Layout.preferredWidth: 150
                boxColor: Theme.surfaceDark
                options: card.endOptions(card.rule.to)
                value: card.rule.to
                onPicked: function(value) { card.set("to", value) }
            }
            Text {
                visible: card.rule.to === "multi"
                Layout.fillWidth: true
                text: card.rule.to_text
                color: Theme.textPrimary
                font.family: Theme.fontFamily
                font.pixelSize: 12
                elide: Text.ElideRight
            }
            Row {
                spacing: 0
                RuleAction { text: "▲"; enabled: card.rule.can_up === true; tip: qsTranslate("Application", "Move up (lower priority)"); onClicked: hircEditorBackend.ruleAction(card.rule.id, "up") }
                RuleAction { text: "▼"; enabled: card.rule.can_down === true; tip: qsTranslate("Application", "Move down (higher priority)"); onClicked: hircEditorBackend.ruleAction(card.rule.id, "down") }
                RuleAction { text: "✕"; enabled: card.rule.can_delete === true; tip: qsTranslate("Application", "Remove the rule"); onClicked: hircEditorBackend.ruleAction(card.rule.id, "del") }
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: width >= 412 ? 2 : 1
            columnSpacing: 12
            rowSpacing: 12

            RuleColumn {
                title: qsTranslate("Application", "Leaving (source)")
                UiFieldCell {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Exit source at")
                    tip: qsTranslate("Application", "When the game leaves this playlist, for example on a state change, the playing segment goes on until this point. Between the items of the playlist the segment changes at its Exit cue.")
                    UiSelectBox { width: parent.width; options: card.options.exit_at; value: card.rule.exit_at; onPicked: function(value) { card.set("exit_at", value) } }
                }
                UiFieldCell {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Fade-out (ms)")
                    UiTextBox { width: parent.width; numeric: true; value: String(card.rule.fade_out); onCommitted: function(text) { card.set("fade_out", text) } }
                }
                UiFieldCell {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Tail")
                    tip: qsTranslate("Application", "Play post-exit: the old pass rings on past its Exit, over the start of the next one.")
                    UiCheckLabel { text: qsTranslate("Application", "Play post-exit"); checked: card.rule.post_exit === true; onToggledByUser: function(on) { card.set("post_exit", on) } }
                }
            }
            RuleColumn {
                title: qsTranslate("Application", "Entering (destination)")
                UiFieldCell {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Sync to")
                    UiSelectBox { width: parent.width; options: card.options.sync_to; value: card.rule.sync_to; onPicked: function(value) { card.set("sync_to", value) } }
                }
                UiFieldCell {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Fade-in (ms)")
                    UiTextBox { width: parent.width; numeric: true; value: String(card.rule.fade_in); onCommitted: function(text) { card.set("fade_in", text) } }
                }
                UiFieldCell {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Pickup")
                    tip: qsTranslate("Application", "Play pre-entry: the next pass starts early, so that its Entry lands on the Exit and the part before the Entry is heard.")
                    UiCheckLabel { text: qsTranslate("Application", "Play pre-entry"); checked: card.rule.pre_entry === true; onToggledByUser: function(on) { card.set("pre_entry", on) } }
                }
            }
        }

        UiDisclosure {
            Layout.fillWidth: true
            topRule: false
            open: card.advancedOpen
            note: card.rule.in_use || ""
            onToggled: function(open) { card.advancedToggled(open) }

            GridLayout {
                Layout.fillWidth: true
                columns: Math.max(1, Math.floor((width + 12) / (280 + 12)))
                columnSpacing: 12
                rowSpacing: 12

                RuleColumn {
                    title: qsTranslate("Application", "Leaving")
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Cue filter")
                        UiTextBox { width: parent.width; value: card.rule.cue_filter || ""; placeholder: qsTranslate("Application", "any cue"); onCommitted: function(text) { card.set("cue_filter", text) } }
                    }
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Fade-out offset (ms)")
                        UiTextBox { width: parent.width; numeric: true; value: String(card.rule.fade_out_offset); onCommitted: function(text) { card.set("fade_out_offset", text) } }
                    }
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Fade-out curve")
                        UiSelectBox { width: parent.width; options: card.options.curves; value: card.rule.curve_out; onPicked: function(value) { card.set("curve_out", value) } }
                    }
                }
                RuleColumn {
                    title: qsTranslate("Application", "Entering")
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Jump to")
                        UiSelectBox {
                            width: parent.width
                            options: [{ text: qsTranslate("Application", "Start of playlist"), value: 0 }].concat((card.playlistView.leaves || []).map(function(leaf) { return { text: leaf.label, value: leaf.id } }))
                            value: card.rule.jump_to
                            onPicked: function(value) { card.set("jump_to", value) }
                        }
                    }
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Fade-in offset (ms)")
                        UiTextBox { width: parent.width; numeric: true; value: String(card.rule.fade_in_offset); onCommitted: function(text) { card.set("fade_in_offset", text) } }
                    }
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Fade-in curve")
                        UiSelectBox { width: parent.width; options: card.options.curves; value: card.rule.curve_in; onPicked: function(value) { card.set("curve_in", value) } }
                    }
                }
                RuleColumn {
                    title: qsTranslate("Application", "Transition segment")
                    UiFieldCell {
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Segment")
                        tip: qsTranslate("Application", "Optional segment played between the source and the destination. It has its own fades, pre-entry and post-exit, separate from the source and destination ones.")
                        UiSelectBox {
                            width: parent.width
                            options: [{ text: qsTranslate("Application", "None"), value: 0 }].concat((card.playlistView.all_segments || []).map(function(segment) { return { text: segment.label, value: segment.id } }))
                            value: card.rule.trans_seg
                            onPicked: function(value) { card.set("trans_seg", value) }
                        }
                    }
                    UiFieldCell {
                        visible: card.rule.trans_seg !== 0
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Transition fade-in (ms)")
                        UiTextBox { width: parent.width; numeric: true; value: String(card.rule.trans_fade_in); onCommitted: function(text) { card.set("trans_fade_in", text) } }
                    }
                    UiFieldCell {
                        visible: card.rule.trans_seg !== 0
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Transition fade-out (ms)")
                        UiTextBox { width: parent.width; numeric: true; value: String(card.rule.trans_fade_out); onCommitted: function(text) { card.set("trans_fade_out", text) } }
                    }
                    UiFieldCell {
                        visible: card.rule.trans_seg !== 0
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Transition pickup")
                        UiCheckLabel { text: qsTranslate("Application", "Play its pre-entry"); checked: card.rule.trans_pre_entry === true; onToggledByUser: function(on) { card.set("trans_pre_entry", on) } }
                    }
                    UiFieldCell {
                        visible: card.rule.trans_seg !== 0
                        Layout.fillWidth: true
                        label: qsTranslate("Application", "Transition tail")
                        UiCheckLabel { text: qsTranslate("Application", "Play its post-exit"); checked: card.rule.trans_post_exit === true; onToggledByUser: function(on) { card.set("trans_post_exit", on) } }
                    }
                }
            }
        }
    }

    component RepeatsBadge: Rectangle {
        Layout.preferredWidth: badgeLabel.implicitWidth + 18
        Layout.preferredHeight: 19
        radius: 9.5
        color: Theme.primaryAccent
        Text {
            id: badgeLabel
            anchors.fill: parent
            anchors.leftMargin: 9
            anchors.rightMargin: 9
            verticalAlignment: Text.AlignVCenter
            text: card.repeatsText
            color: Theme.textOnAccent
            font.family: Theme.fontFamily
            font.pixelSize: 11
            elide: Text.ElideRight
        }
    }

    component RuleColumn: ColumnLayout {
        property string title: ""
        default property alias fields: grid.data
        Layout.fillWidth: true
        Layout.preferredWidth: 100
        Layout.alignment: Qt.AlignTop
        spacing: 6
        Text {
            text: parent.title.toUpperCase()
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 10
            font.letterSpacing: 0.8
        }
        UiFieldGrid {
            id: grid
            Layout.fillWidth: true
            minCell: 120
        }
    }

    component RuleAction: Rectangle {
        id: action
        property string text: ""
        property string tip: ""
        signal clicked()
        width: 26
        height: 26
        radius: 8
        opacity: enabled ? 1 : 0.3
        color: actionMouse.containsMouse && enabled ? Theme.raisedColorLight : "transparent"
        Text {
            anchors.centerIn: parent
            text: action.text
            color: actionMouse.containsMouse && action.enabled ? Theme.textPrimary : Theme.textMuted
            font.family: Theme.fontFamilySymbols
            font.pixelSize: action.text === "✕" ? 13 : 11
        }
        UiMouseArea {
            id: actionMouse
            anchors.fill: parent
            hoverEnabled: true
            dimParentWhileLocked: false
            cursorShape: action.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: if (action.enabled) action.clicked()
        }
        UiTipArea { text: action.tip; hoverSource: actionMouse }
    }
}
