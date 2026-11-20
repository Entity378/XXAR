import QtQuick 2.15
import "../components"
import "."

// The source of a clip, or the WEM of a new subtrack: the WEMs added in the draft, the ones of the bank, or any id typed in.
SearchPicker {
    id: sourcePicker

    property var target: ({})
    signal addWemRequested(var target)

    function openForTarget(anchor, wantedTarget) {
        target = wantedTarget
        title = wantedTarget.new_sub
                ? qsTranslate("Application", "New subtrack of track %1").arg(wantedTarget.tid)
                : qsTranslate("Application", "Source of clip %1 · track %2").arg(wantedTarget.ci + 1).arg(wantedTarget.tid)
        openFor(anchor)
    }

    placeholder: qsTranslate("Application", "WEM id or name")
    footerText: qsTranslate("Application", "Add WEM…")
    rowsFor: function(query) {
        var rows = hircEditorBackend.pickerRows(query, target)
        return rows.map(function(row) { return row.kind === "wem" ? { kind: "item", id: row.id, name: row.name, where: row.where, current: row.current } : row })
    }
    onPicked: function(row) {
        if (target.new_sub)
            hircEditorBackend.addSubtrackWith(target.tid, row.id)
        else
            hircEditorBackend.pickClipSource(target.tid, target.ci, row.id)
    }
    onFooterClicked: addWemRequested(target)
}
