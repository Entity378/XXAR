import QtQuick 2.15
import "../app"
import "../components"
import HircTimeline 1.0

Item {
    id: lane

    property var timelineView: null
    property var track: ({})
    property bool muted: false
    property int audibleSub: -1
    property int dragIndex: -1
    property var dragClip: null
    property string dragKind: ""
    property real dragStartX: 0
    property real dragStartMs: 0
    property bool dragMoved: false
    property var dragStartClip: null
    property real pressX: 0
    property real pressMs: 0
    property var pressHit: null
    readonly property int subCount: Math.max(1, track.nsub || 1)
    readonly property real rowHeight: (height - 12) / subCount
    readonly property var liveClips: (track.clips || []).map(function(clip, index) { return index === lane.dragIndex && lane.dragClip ? lane.dragClip : clip })

    function startDrag(kind, index, item, mouse) {
        forceActiveFocus()
        dragKind = kind
        dragIndex = index
        dragStartX = item.mapToItem(lane, mouse.x, mouse.y).x
        dragStartMs = timelineView.posMs(dragStartX)
        dragMoved = false
        pressMs = timelineView.clickMsAt(dragStartX, (mouse.modifiers & Qt.AltModifier) !== 0, "cursor")
        dragStartClip = Object.assign({}, track.clips[index])
        dragClip = Object.assign({}, track.clips[index])
    }

    function moveDrag(item, mouse) {
        if (dragIndex < 0)
            return
        var x = item.mapToItem(lane, mouse.x, mouse.y).x
        if (!dragMoved && Math.abs(x - dragStartX) < 4)
            return
        dragMoved = true
        var free = (mouse.modifiers & Qt.AltModifier) !== 0
        var start = dragStartClip
        var clip = Object.assign({}, start)
        var ms = timelineView.posMs(x)
        var clipOwner = "clip " + track.id + " " + dragIndex
        if (dragKind === "move") {
            // The move counts in time, since the view can scroll under a drag and the lane is only as wide as the view.
            var movedStart = start.play_at + start.begin_trim + ms - dragStartMs
            var heardLength = start.src_dur + start.end_trim - start.begin_trim
            var audibleStart = timelineView.snapClipStart(movedStart, heardLength, free, clipOwner)
            clip.play_at = audibleStart - start.begin_trim
            timelineView.statusOverride = "<b>" + qsTranslate("Application", "Clip starts") + "</b> " + qsTranslate("Application", "at %1 · fPlayAt %2").arg(hircEditorBackend.formatTime(audibleStart)).arg(hircEditorBackend.formatTime(clip.play_at))
        } else if (dragKind === "trim-l") {
            var trimmedStart = timelineView.snap(ms, free, clipOwner)
            clip.begin_trim = timelineView.clamp(trimmedStart - start.play_at, Math.min(0, start.begin_trim), start.src_dur + start.end_trim - 100)
            timelineView.statusOverride = "<b>" + qsTranslate("Application", "Begin trim") + "</b> " + hircEditorBackend.formatTime(clip.begin_trim)
        } else if (dragKind === "trim-r") {
            var trimmedEnd = timelineView.snap(ms, free, clipOwner)
            clip.end_trim = timelineView.clamp(trimmedEnd - start.play_at - start.src_dur, -(start.src_dur - start.begin_trim - 100), Math.max(0, start.end_trim))
            timelineView.statusOverride = "<b>" + qsTranslate("Application", "End trim") + "</b> " + hircEditorBackend.formatTime(clip.end_trim)
        } else {
            var spanStart = start.play_at + start.begin_trim
            var spanEnd = start.play_at + start.src_dur + start.end_trim
            var length = spanEnd - spanStart
            if (dragKind === "fade-in") {
                clip.fade_in = timelineView.clamp(timelineView.roundToZoom(ms - spanStart), 0, length - start.fade_out)
                var fadeInMs = Math.round(clip.fade_in * 1000) / 1000
                timelineView.statusOverride = "<b>" + qsTranslate("Application", "Fade in") + "</b> " + fadeInMs + " ms"
            } else {
                clip.fade_out = timelineView.clamp(timelineView.roundToZoom(spanEnd - ms), 0, length - start.fade_in)
                var fadeOutMs = Math.round(clip.fade_out * 1000) / 1000
                timelineView.statusOverride = "<b>" + qsTranslate("Application", "Fade out") + "</b> " + fadeOutMs + " ms"
            }
        }
        dragClip = clip
    }

    function endDrag() {
        if (dragIndex < 0)
            return
        var start = dragStartClip
        var clip = dragClip
        var kind = dragKind
        var index = dragIndex
        dragIndex = -1
        dragClip = null
        dragKind = ""
        timelineView.statusOverride = ""
        var field = { "move": "play_at", "trim-l": "begin_trim", "trim-r": "end_trim", "fade-in": "fade_in", "fade-out": "fade_out" }[kind]
        var labels = { "move": qsTranslate("Application", "Clip moved."), "trim-l": qsTranslate("Application", "Trim changed."),
                       "trim-r": qsTranslate("Application", "Trim changed."), "fade-in": qsTranslate("Application", "Fade changed."),
                       "fade-out": qsTranslate("Application", "Fade changed.") }
        if (field && clip[field] !== start[field]) {
            hircEditorBackend.commitClip(track.id, index, { [field]: clip[field] }, labels[kind])
            return
        }
        if (!dragMoved)
            timelineView.setCursor(pressMs)
        hircEditorBackend.selectClip(track.id, index)
    }

    WaveformLane {
        width: lane.width
        height: lane.height
        clips: lane.liveClips
        viewStartMs: lane.timelineView ? lane.timelineView.scrollMs : 0
        pixelsPerSecond: lane.timelineView ? lane.timelineView.pixelsPerSecond : 6
        subCount: lane.subCount
        audibleSub: lane.audibleSub
        colors: uiTheme.colors
        muted: lane.muted
        revision: hircEditorBackend.waveRevision
    }

    UiMouseArea {
        anchors.fill: parent
        allowDuringWrite: true
        dimParentWhileLocked: false
        preventStealing: true
        onPressed: function(mouse) {
            forceActiveFocus()
            lane.pressX = mouse.x
            lane.pressMs = lane.timelineView.clickMsAt(mouse.x, (mouse.modifiers & Qt.AltModifier) !== 0, "cursor")
            var hit = lane.childAt(mouse.x, mouse.y)
            lane.pressHit = hit && hit.clipIndex !== undefined ? hit.clipIndex : -1
            lane.timelineView.selectionFromMs = lane.pressMs
            lane.timelineView.selectionToMs = lane.pressMs
        }
        onPositionChanged: function(mouse) {
            if (!pressed)
                return
            var free = (mouse.modifiers & Qt.AltModifier) !== 0
            lane.timelineView.selectionToMs = lane.timelineView.clickMsAt(mouse.x, free, "")
        }
        onReleased: function(mouse) {
            if (Math.abs(mouse.x - lane.pressX) < 4) {
                lane.timelineView.selectionFromMs = null
                lane.timelineView.selectionToMs = null
                lane.timelineView.commitSelection()
                lane.timelineView.setCursor(lane.pressMs)
                if (lane.pressHit >= 0)
                    hircEditorBackend.selectClip(lane.track.id, lane.pressHit)
            } else {
                lane.timelineView.commitSelection()
            }
        }
    }

    Repeater {
        model: lane.track.clips || []

        Item {
            id: overlay
            readonly property int clipIndex: index
            readonly property var clip: lane.dragIndex === index && lane.dragClip ? lane.dragClip : modelData
            readonly property real wemLeft: lane.timelineView.posX(clip.play_at)
            readonly property real audibleLeft: wemLeft + lane.timelineView.msToX(clip.begin_trim)
            readonly property real audibleRight: wemLeft + lane.timelineView.msToX(clip.src_dur + clip.end_trim)
            readonly property real clipLeft: Math.min(wemLeft, audibleLeft)
            readonly property real clipRight: Math.max(wemLeft + Math.max(4, lane.timelineView.msToX(clip.src_dur)), audibleRight)
            readonly property real shownAudibleLeft: lane.timelineView.clampToView(audibleLeft)
            readonly property real shownAudibleRight: lane.timelineView.clampToView(audibleRight)
            x: lane.timelineView.clampToView(clipLeft)
            y: 6 + clip.sub * lane.rowHeight
            width: lane.timelineView.clampToView(clipRight) - x
            height: Math.max(1, lane.rowHeight - 4)
            // A row that is not heard is dimmed, apart from its subtrack label, which stays readable over the waveform.
            readonly property real fade: lane.audibleSub === -1 || clip.sub === lane.audibleSub ? 1 : 0.35

            Rectangle {
                anchors.fill: parent
                opacity: overlay.fade
                color: "transparent"
                radius: 6
                border.width: modelData.selected ? 2 : modelData.replaced ? 1 : 0
                border.color: modelData.selected ? Theme.accentLight : Theme.accent
                z: 3
            }

            Rectangle {
                id: bar
                readonly property bool roomForText: height >= 14
                x: overlay.shownAudibleLeft - overlay.x
                width: Math.max(4, overlay.shownAudibleRight - overlay.shownAudibleLeft)
                height: Math.min(18, overlay.height)
                opacity: overlay.fade
                color: Theme.accentDark
                clip: true
                topLeftRadius: overlay.audibleLeft - overlay.clipLeft < 1 ? 6 : 0
                topRightRadius: overlay.clipRight - overlay.audibleRight < 1 ? 6 : 0
                Row {
                    id: clipName
                    visible: bar.roomForText
                    x: 6
                    width: Math.max(0, bar.width - 12 - (clipLength.visible ? clipLength.width + 8 : 0))
                    height: parent.height
                    spacing: 6
                    clip: true
                    Text { id: clipWem; text: "WEM " + overlay.clip.src; color: Theme.textOnAccent; font.family: Theme.fontFamily; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter }
                    Text {
                        width: Math.max(0, clipName.width - clipWem.width - clipName.spacing)
                        elide: Text.ElideRight
                        text: overlay.clip.src_name || ""
                        color: Theme.textOnAccent
                        opacity: 0.75
                        font.family: Theme.fontFamily
                        font.pixelSize: 11
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Text {
                    id: clipLength
                    anchors.right: parent.right
                    anchors.rightMargin: 6
                    anchors.verticalCenter: parent.verticalCenter
                    visible: bar.width > 160 && bar.roomForText
                    text: hircEditorBackend.formatShort(overlay.clip.src_dur + overlay.clip.end_trim - overlay.clip.begin_trim)
                    color: Theme.textOnAccent
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                }
                UiMouseArea {
                    anchors.fill: parent
                    dimParentWhileLocked: false
                    preventStealing: true
                    cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                    onPressed: function(mouse) { lane.startDrag("move", index, this, mouse) }
                    onPositionChanged: function(mouse) { if (pressed) lane.moveDrag(this, mouse) }
                    onReleased: lane.endDrag()
                }
            }

            TrimHandle { x: overlay.shownAudibleLeft - overlay.x - 1; opacity: overlay.fade; kind: "trim-l"; clipIndex: index }
            TrimHandle { x: overlay.shownAudibleRight - overlay.x - 8; opacity: overlay.fade; kind: "trim-r"; clipIndex: index }
            FadeHandle { x: lane.timelineView.clampToView(overlay.audibleLeft + lane.timelineView.msToX(overlay.clip.fade_in)) - overlay.x - 5; opacity: overlay.fade; kind: "fade-in"; clipIndex: index }
            FadeHandle { x: lane.timelineView.clampToView(overlay.audibleRight - lane.timelineView.msToX(overlay.clip.fade_out)) - overlay.x - 5; opacity: overlay.fade; kind: "fade-out"; clipIndex: index }

            Rectangle {
                visible: lane.subCount > 1 && overlay.height >= bar.height + 18
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.rightMargin: 4
                anchors.bottomMargin: 3
                width: subText.implicitWidth + 8
                height: 13
                radius: 3
                color: Theme.window
                z: 2
                Text {
                    id: subText
                    anchors.centerIn: parent
                    text: qsTranslate("Application", "subtrack %1").arg(overlay.clip.sub + 1)
                    color: overlay.fade < 1 ? Theme.textFaint : Theme.textMuted
                    font.family: Theme.fontFamily
                    font.pixelSize: 9
                }
            }
        }
    }

    component TrimHandle: Rectangle {
        id: trim
        property string kind: ""
        property int clipIndex: 0
        y: 18
        width: 9
        height: Math.max(0, parent.height - 18)
        color: trimMouse.containsMouse || trimMouse.pressed ? Theme.withAlpha(Theme.text, 0.1) : "transparent"
        z: 4
        Rectangle {
            visible: trimMouse.containsMouse || trimMouse.pressed
            x: trim.kind === "trim-l" ? 0 : parent.width - 2
            width: 2
            height: parent.height
            color: Theme.accentLight
        }
        UiMouseArea {
            id: trimMouse
            anchors.fill: parent
            hoverEnabled: true
            dimParentWhileLocked: false
            preventStealing: true
            cursorShape: Qt.SizeHorCursor
            onPressed: function(mouse) { lane.startDrag(trim.kind, trim.clipIndex, this, mouse) }
            onPositionChanged: function(mouse) { if (pressed) lane.moveDrag(this, mouse) }
            onReleased: lane.endDrag()
        }
    }

    component FadeHandle: Rectangle {
        id: fade
        property string kind: ""
        property int clipIndex: 0
        y: 19
        width: 10
        height: 10
        radius: 2
        color: fadeMouse.containsMouse || fadeMouse.pressed ? Theme.accentLight : Theme.marker
        border.width: 2
        border.color: Theme.accentDark
        z: 5
        UiMouseArea {
            id: fadeMouse
            anchors.fill: parent
            anchors.margins: -2
            hoverEnabled: true
            dimParentWhileLocked: false
            preventStealing: true
            cursorShape: Qt.SizeHorCursor
            onPressed: function(mouse) { lane.startDrag(fade.kind, fade.clipIndex, this, mouse) }
            onPositionChanged: function(mouse) { if (pressed) lane.moveDrag(this, mouse) }
            onReleased: lane.endDrag()
        }
    }
}
