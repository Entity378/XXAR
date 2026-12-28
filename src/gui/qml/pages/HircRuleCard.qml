import QtQuick 2.15
import QtQuick.Layouts 1.15
import "../app"
import "../components"

Rectangle {
    id: card

    property var rule: ({})
    property var playlistView: ({})
    property var options: hircEditorBackend.options
    property bool advancedOpen: false
    // The advanced fields are made the first time the section opens, and then stay, so most cards never make them.
    property bool advancedMade: false
    property var endChoices: {
        var choices = [{ text: playlistView.any_label || qsTranslate("Application", "Any segment"), value: "any" }]
        var segments = playlistView.segments || []
        for (var i = 0; i < segments.length; i++)
            choices.push({ text: segments[i].label, value: String(segments[i].id) })
        return choices
    }
    readonly property string repeatsText: qsTranslate("Application", "Applies when %1 repeats").arg(playlistView.seg_name || "")
    readonly property bool twoColumns: column.width >= 412
    signal advancedToggled(bool open)

    TextMetrics {
        id: titleMetrics
        font.family: Theme.fontFamily
        font.pixelSize: 12
        text: qsTranslate("Application", "Rule %1").arg("88")
    }

    // An end that is not one of the choices, like an object of another bank, is offered by its id.
    function endOptions(current) {
        var known = current === "multi" || endChoices.some(function(choice) { return choice.value === current })
        if (known)
            return endChoices
        var options = endChoices.slice()
        options.push({ text: qsTranslate("Application", "Object %1").arg(String(current)), value: current })
        return options
    }

    function set(key, value) {
        hircEditorBackend.setRuleField(rule.id, key, value)
    }

    onAdvancedOpenChanged: if (advancedOpen) advancedMade = true
    Component.onCompleted: advancedMade = advancedOpen

    implicitHeight: column.implicitHeight + 20
    radius: 12
    color: Theme.editorPanel
    border.width: rule.hit ? 1 : 0
    border.color: Theme.accent

    ColumnLayout {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 10
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 9

        Rectangle {
            visible: card.rule.hit === true && (card.playlistView.seg_name || "") !== ""
            Layout.maximumWidth: column.width
            Layout.bottomMargin: -3
            Layout.preferredWidth: badgeLabel.implicitWidth + 18
            Layout.preferredHeight: 19
            radius: 9.5
            color: Theme.accent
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

        GridLayout {
            Layout.fillWidth: true
            columns: card.twoColumns ? 2 : 1
            columnSpacing: 12
            rowSpacing: 6

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 100
                spacing: 8

                Text {
                    id: ruleTitle
                    Layout.minimumWidth: Math.ceil(titleMetrics.advanceWidth)
                    text: qsTranslate("Application", "Rule %1").arg(String(card.rule.id))
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    UiTipArea {
                        text: card.rule.index === 0
                              ? qsTranslate("Application", "Rule 1 (Any → Any) is used when no other rule matches, and it always stays.")
                              : qsTranslate("Application", "When several rules match a change, the lowest one in this list wins.")
                    }
                }
                Text { id: fromLabel; text: qsTranslate("Application", "from"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
                UiSelectBox {
                    visible: card.rule.from !== "multi"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 60
                    Layout.preferredWidth: 150
                    boxColor: Theme.window
                    options: card.endOptions(card.rule.from)
                    value: card.rule.from
                    onPicked: function(value) { card.set("from", value) }
                }
                Text {
                    visible: card.rule.from === "multi"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 150
                    text: card.rule.from_text
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                Item { visible: !card.twoColumns; Layout.preferredWidth: ruleActions.width }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: 100
                spacing: 8

                Text {
                    Layout.preferredWidth: card.twoColumns ? implicitWidth : ruleTitle.width + 8 + fromLabel.width
                    horizontalAlignment: Text.AlignRight
                    text: qsTranslate("Application", "to")
                    color: Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                }
                UiSelectBox {
                    visible: card.rule.to !== "multi"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 60
                    Layout.preferredWidth: 150
                    boxColor: Theme.window
                    options: card.endOptions(card.rule.to)
                    value: card.rule.to
                    onPicked: function(value) { card.set("to", value) }
                }
                Text {
                    visible: card.rule.to === "multi"
                    Layout.fillWidth: true
                    Layout.preferredWidth: 150
                    text: card.rule.to_text
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                Row {
                    id: ruleActions
                    spacing: 0
                    RuleAction { icon: "up"; enabled: card.rule.can_up === true; tip: qsTranslate("Application", "Move up (lower priority)"); onClicked: hircEditorBackend.ruleAction(card.rule.id, "up") }
                    RuleAction { icon: "down"; enabled: card.rule.can_down === true; tip: qsTranslate("Application", "Move down (higher priority)"); onClicked: hircEditorBackend.ruleAction(card.rule.id, "down") }
                    RuleAction { icon: "remove"; enabled: card.rule.can_delete === true; tip: qsTranslate("Application", "Remove the rule"); onClicked: hircEditorBackend.ruleAction(card.rule.id, "del") }
                }
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: card.twoColumns ? 2 : 1
            columnSpacing: 12
            rowSpacing: 12

            RuleColumn {
                title: qsTranslate("Application", "Leaving (source)")
                UiLabeledField {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Exit source at")
                    tip: qsTranslate("Application", "When the game leaves this playlist, for example on a state change, the playing segment goes on until this point. Between the items of the playlist the segment changes at its Exit cue.")
                    UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.exit_at; value: card.rule.exit_at; onPicked: function(value) { card.set("exit_at", value) } }
                }
                UiLabeledField {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Fade-out (ms)")
                    UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.fade_out); onCommitted: function(text) { card.set("fade_out", text) } }
                }
                UiLabeledField {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Tail")
                    tip: qsTranslate("Application", "Play post-exit: the old pass rings on past its Exit, over the start of the next one.")
                    UiCheckLabel { text: qsTranslate("Application", "Play post-exit"); checked: card.rule.post_exit === true; onToggledByUser: function(on) { card.set("post_exit", on) } }
                }
            }
            RuleColumn {
                title: qsTranslate("Application", "Entering (destination)")
                UiLabeledField {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Sync to")
                    UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.sync_to; value: card.rule.sync_to; onPicked: function(value) { card.set("sync_to", value) } }
                }
                UiLabeledField {
                    Layout.fillWidth: true
                    label: qsTranslate("Application", "Fade-in (ms)")
                    UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.fade_in); onCommitted: function(text) { card.set("fade_in", text) } }
                }
                UiLabeledField {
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

            Loader {
                Layout.fillWidth: true
                active: card.advancedMade
                sourceComponent: GridLayout {
                    columns: Math.max(1, Math.floor((width + 12) / (280 + 12)))
                    columnSpacing: 12
                    rowSpacing: 12

                    RuleColumn {
                        title: qsTranslate("Application", "Leaving")
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Cue filter")
                            UiTextBox { width: parent.width; color: Theme.window; value: card.rule.cue_filter || ""; placeholder: qsTranslate("Application", "any cue"); onCommitted: function(text) { card.set("cue_filter", text) } }
                        }
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Fade-out offset (ms)")
                            UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.fade_out_offset); onCommitted: function(text) { card.set("fade_out_offset", text) } }
                        }
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Fade-out curve")
                            UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.curves; value: card.rule.curve_out; onPicked: function(value) { card.set("curve_out", value) } }
                        }
                    }
                    RuleColumn {
                        title: qsTranslate("Application", "Entering")
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Cue filter")
                            UiTextBox { width: parent.width; color: Theme.window; value: card.rule.destination_cue_filter || ""; placeholder: qsTranslate("Application", "any cue"); onCommitted: function(text) { card.set("destination_cue_filter", text) } }
                        }
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Jump to")
                            UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.jump_types; value: card.rule.jump_type; onPicked: function(value) { card.set("jump_type", value) } }
                        }
                        UiLabeledField {
                            visible: card.rule.jump_items.length > 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Item")
                            UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.rule.jump_items; value: card.rule.jump_to; onPicked: function(value) { card.set("jump_to", value) } }
                        }
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Fade-in offset (ms)")
                            UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.fade_in_offset); onCommitted: function(text) { card.set("fade_in_offset", text) } }
                        }
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Fade-in curve")
                            UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.curves; value: card.rule.curve_in; onPicked: function(value) { card.set("curve_in", value) } }
                        }
                    }
                    RuleColumn {
                        title: qsTranslate("Application", "Transition segment")
                        UiLabeledField {
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Segment")
                            tip: qsTranslate("Application", "Optional segment played between the source and the destination. It has its own fades, pre-entry and post-exit, separate from the source and destination ones.")
                            UiSelectBox {
                                width: parent.width
                                boxColor: Theme.window
                                options: {
                                    var choices = [{ text: qsTranslate("Application", "None"), value: 0 }]
                                    var segments = card.playlistView.all_segments || []
                                    for (var i = 0; i < segments.length; i++)
                                        choices.push({ text: segments[i].label, value: segments[i].id })
                                    return choices
                                }
                                value: card.rule.trans_seg
                                onPicked: function(value) { card.set("trans_seg", value) }
                            }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition fade-in (ms)")
                            UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.trans_fade_in); onCommitted: function(text) { card.set("trans_fade_in", text) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition fade-in offset (ms)")
                            UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.trans_fade_in_offset); onCommitted: function(text) { card.set("trans_fade_in_offset", text) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition fade-in curve")
                            UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.curves; value: card.rule.trans_curve_in; onPicked: function(value) { card.set("trans_curve_in", value) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition fade-out (ms)")
                            UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.trans_fade_out); onCommitted: function(text) { card.set("trans_fade_out", text) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition fade-out offset (ms)")
                            UiTextBox { width: parent.width; color: Theme.window; numeric: true; value: String(card.rule.trans_fade_out_offset); onCommitted: function(text) { card.set("trans_fade_out_offset", text) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition fade-out curve")
                            UiSelectBox { width: parent.width; boxColor: Theme.window; options: card.options.curves; value: card.rule.trans_curve_out; onPicked: function(value) { card.set("trans_curve_out", value) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition pickup")
                            UiCheckLabel { text: qsTranslate("Application", "Play its pre-entry"); checked: card.rule.trans_pre_entry === true; onToggledByUser: function(on) { card.set("trans_pre_entry", on) } }
                        }
                        UiLabeledField {
                            visible: card.rule.trans_seg !== 0
                            Layout.fillWidth: true
                            label: qsTranslate("Application", "Transition tail")
                            UiCheckLabel { text: qsTranslate("Application", "Play its post-exit"); checked: card.rule.trans_post_exit === true; onToggledByUser: function(on) { card.set("trans_post_exit", on) } }
                        }
                    }
                }
            }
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
        property string icon: ""
        property string tip: ""
        signal clicked()
        width: 26
        height: 26
        radius: 8
        opacity: enabled ? 1 : 0.3
        color: actionMouse.containsMouse && enabled ? Theme.editorButton : "transparent"
        UiSvgIcon {
            anchors.centerIn: parent
            name: action.icon
            color: actionMouse.containsMouse && action.enabled ? Theme.text : Theme.textMuted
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
