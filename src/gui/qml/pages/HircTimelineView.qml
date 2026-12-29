import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQuick.Shapes 1.15
import "../app"
import "../components"
import HircTimeline 1.0

ColumnLayout {
    id: timeline

    property bool narrow: false
    property bool active: false
    readonly property var segment: hircEditorBackend.segment
    readonly property var tracks: segment.tracks || []
    property real pixelsPerSecond: 6
    property bool fitted: true
    property bool fitPending: true
    property string timeFormat: "time"
    property bool snapOn: true
    property string snapMode: "points"
    readonly property int snapPixels: 8
    readonly property var snapPoints: {
        var points = []
        points.push({ owner: "start", ms: 0 })
        points.push({ owner: "entry", ms: segment.entry || 0 })
        points.push({ owner: "exit", ms: segment.exit || 0 })
        points.push({ owner: "cursor", ms: cursor })
        var cues = segment.cues || []
        for (var i = 0; i < cues.length; i++)
            points.push({ owner: "cue " + i, ms: cues[i].ms })
        for (var t = 0; t < tracks.length; t++) {
            var clips = tracks[t].clips || []
            for (var c = 0; c < clips.length; c++) {
                var clip = clips[c]
                var owner = "clip " + tracks[t].id + " " + c
                var heardStart = clip.play_at + clip.begin_trim
                var heardEnd = clip.play_at + clip.src_dur + clip.end_trim
                points.push({ owner: owner, ms: heardStart })
                points.push({ owner: owner, ms: heardEnd })
            }
        }
        return points
    }
    property var selectionFromMs: null
    property var selectionToMs: null
    property real cursor: 0
    property var liveVolumes: ({})
    readonly property bool playingHere: hircEditorBackend.playing && hircEditorBackend.playSegmentId === segment.id
    readonly property bool heldHere: (hircEditorBackend.playing || hircEditorBackend.paused) && hircEditorBackend.playSegmentId === segment.id
    readonly property real shownCursor: playingHere ? hircEditorBackend.playPosition : cursor
    property var muted: ({})
    property var soloed: ({})
    property string playMode: "segment"
    readonly property bool inPlaylist: hircEditorBackend.page.kind === "playlist"
    readonly property string effectiveMode: inPlaylist ? playMode : "segment"
    property bool loopOn: true
    property string statusOverride: ""
    property var liveEntry: null
    property var liveExit: null
    property int liveCueIndex: -1
    property var liveCueMs: null
    property var openedSegmentKey: ""
    readonly property real viewStart: segment.view_start || 0
    readonly property real viewLength: Math.max(1000, (segment.view_end || 1000) - viewStart)
    // The lanes are only as wide as the view and draw from scrollMs on, so a zoom down to the samples never builds an item millions of pixels wide.
    property real scrollMs: 0
    readonly property real viewWidth: lanesView.width
    readonly property bool sideways: msToX(viewLength) > viewWidth + 0.5
    readonly property real maxPixelsPerSecond: 48000 * 32
    // Positions are cut near the view, since items millions of pixels away overflow the software renderer's fixed-point coordinates and leave stray marks.
    readonly property int cutMargin: 1000
    readonly property int trackHeight: Math.max(18, Math.floor((area.height - (sideways ? 10 : 0) - 30 - 51) / Math.max(1, tracks.length)) - 1)
    readonly property real entryMs: liveEntry !== null ? liveEntry : (segment.entry || 0)
    readonly property real exitMs: liveExit !== null ? liveExit : (segment.exit || 0)
    readonly property bool hasSelection: selectionFromMs !== null && selectionToMs !== null && selectionFromMs !== selectionToMs
    property bool playSelectionOnly: false
    readonly property bool playsSelection: playSelectionOnly && hasSelection
    // A solo counts within the segment shown, as the player counts it within each segment it plays.
    readonly property bool anySolo: tracks.some(function(track) { return soloed[track.id] === true })
    readonly property var flags: {
        var allFlags = [{ ms: entryMs, text: qsTranslate("Application", "Entry") }, { ms: exitMs, text: qsTranslate("Application", "Exit") }]
        var cues = segment.cues || []
        for (var i = 0; i < cues.length; i++)
            allFlags.push({ ms: i === liveCueIndex && liveCueMs !== null ? liveCueMs : cues[i].ms, text: cues[i].name || qsTranslate("Application", "(unnamed)") })
        return allFlags
    }

    readonly property int flagMinWidth: 8

    // A flag of the cue lane ends short of the next flag on its right, as Audacity's labels do, so close cues never cover each other.
    function nextFlagX(ms) {
        var x = posX(ms)
        var nearest = Infinity
        for (var i = 0; i < flags.length; i++) {
            var otherX = posX(flags[i].ms)
            if (otherX >= x + flagMinWidth && otherX < nearest)
                nearest = otherX
        }
        return nearest
    }

    // Flags closer than the narrowest flag share one place, where the first of them in drawing order stands for the rest until a zoom parts them.
    // So Entry and Exit stay in sight and in reach.
    function flagLead(order) {
        if (order >= flags.length)
            return order
        var x = posX(flags[order].ms)
        for (var i = 0; i < order; i++) {
            if (Math.abs(posX(flags[i].ms) - x) < flagMinWidth && flagLead(i) === i)
                return i
        }
        return order
    }

    function msToX(ms) { return ms / 1000 * pixelsPerSecond }
    function posX(ms) { return msToX(ms - scrollMs) }
    function posMs(x) { return x / pixelsPerSecond * 1000 + scrollMs }
    function clamp(value, low, high) { return Math.max(low, Math.min(high, value)) }
    function clampToView(x) { return clamp(x, -cutMargin, viewWidth + cutMargin) }

    function scrollTo(ms) {
        var lastStart = viewStart + Math.max(0, viewLength - viewWidth / pixelsPerSecond * 1000)
        scrollMs = clamp(ms, viewStart, lastStart)
    }

    function snap(ms, free, moving) {
        if (!snapOn || free)
            return roundToZoom(ms)
        if (snapMode === "ms10")
            return Math.round(ms / 10) * 10
        if (snapMode === "ms100")
            return Math.round(ms / 100) * 100
        var point = nearestPoint(ms, moving)
        if (point === null)
            return roundToZoom(ms)
        return point.ms
    }

    function roundToZoom(ms) {
        var step = 1
        while (msToX(step) > 2 && step > 0.001)
            step = step / 10
        return Math.round(ms / step) * step
    }

    function clickMsAt(x, free, moving) {
        var ms = snap(posMs(x), free, moving)
        return clamp(ms, 0, segment.view_end)
    }

    function snapClipStart(start, length, free, moving) {
        if (!snapOn || free)
            return roundToZoom(start)
        if (snapMode !== "points")
            return snap(start, free, moving)
        var end = start + length
        var startPoint = nearestPoint(start, moving)
        var endPoint = nearestPoint(end, moving)
        if (startPoint === null && endPoint === null)
            return roundToZoom(start)
        if (endPoint === null)
            return startPoint.ms
        if (startPoint === null)
            return endPoint.ms - length
        var startDistance = Math.abs(startPoint.ms - start)
        var endDistance = Math.abs(endPoint.ms - end)
        if (endDistance < startDistance)
            return endPoint.ms - length
        return startPoint.ms
    }

    function nearestPoint(ms, moving) {
        var reach = snapPixels / pixelsPerSecond * 1000
        var nearest = null
        for (var i = 0; i < snapPoints.length; i++) {
            var point = snapPoints[i]
            if (point.owner === moving)
                continue
            var distance = Math.abs(point.ms - ms)
            if (distance > reach)
                continue
            if (nearest === null || distance < Math.abs(nearest.ms - ms))
                nearest = point
        }
        return nearest
    }

    function fitSegment() {
        if (lanesView.width <= 0) {
            fitPending = true
            return
        }
        fitPending = false
        var available = Math.max(240, lanesView.width - 24)
        pixelsPerSecond = timeline.clamp(available / (viewLength / 1000), 0.5, maxPixelsPerSecond)
        fitted = true
        scrollMs = viewStart
    }

    function zoomBy(factor, anchorX) {
        fitted = false
        var anchor = anchorX === undefined ? viewWidth / 2 : anchorX
        var anchorMs = posMs(anchor)
        pixelsPerSecond = timeline.clamp(pixelsPerSecond * factor, 0.5, maxPixelsPerSecond)
        scrollTo(anchorMs - anchor / pixelsPerSecond * 1000)
    }

    function zoomToSelection() {
        if (!hasSelection) {
            mainWindow.showErrorToast(qsTranslate("Application", "Select a range in a track first."))
            return
        }
        var start = Math.min(selectionFromMs, selectionToMs), end = Math.max(selectionFromMs, selectionToMs)
        var before = pixelsPerSecond
        pixelsPerSecond = timeline.clamp((viewWidth - 40) / ((end - start) / 1000), 0.5, maxPixelsPerSecond)
        if (pixelsPerSecond !== before)
            fitted = false
        scrollTo(start - 20 / pixelsPerSecond * 1000)
    }

    function setCursor(ms) {
        cursor = ms
        if (playingHere && effectiveMode === "segment")
            hircEditorBackend.seek(ms)
    }

    function skipToStart() {
        var start = playsSelection ? Math.min(selectionFromMs, selectionToMs) : 0
        setCursor(start)
        var shownStart = playsSelection ? start - 20 / pixelsPerSecond * 1000 : viewStart
        scrollTo(shownStart)
    }

    // In segment mode the music stops at the end, since going on from there would only start over; a playlist goes on with its next entry.
    function skipToEnd() {
        if (effectiveMode === "playlist") {
            if (hircEditorBackend.playing)
                hircEditorBackend.skipToNext()
            else
                cursor = exitMs
            return
        }
        hircEditorBackend.stopPlayback()
        var end = playsSelection ? Math.max(selectionFromMs, selectionToMs) : exitMs
        cursor = end
        scrollTo(end - (viewWidth - 40) / pixelsPerSecond * 1000)
    }

    function commitSelection() {
        hircEditorBackend.setSelection(playsSelection ? Math.min(selectionFromMs, selectionToMs) : -1, playsSelection ? Math.max(selectionFromMs, selectionToMs) : -1)
    }

    function pushTrackGains() {
        var gains = {}
        for (var mutedId in muted)
            gains["mute:" + mutedId] = muted[mutedId] === true
        for (var soloId in soloed)
            gains["solo:" + soloId] = soloed[soloId] === true
        for (var volumeId in liveVolumes)
            gains["vol:" + volumeId] = liveVolumes[volumeId]
        hircEditorBackend.setTrackGains(gains)
    }

    function setLiveVolume(trackId, value) {
        var copy = Object.assign({}, liveVolumes)
        if (value === null)
            delete copy[trackId]
        else
            copy[trackId] = value
        liveVolumes = copy
        pushTrackGains()
    }

    function togglePlay() {
        if (hircEditorBackend.playing) {
            hircEditorBackend.pausePlayback()
            return
        }
        hircEditorBackend.play(effectiveMode, cursor, playsSelection ? Math.min(selectionFromMs, selectionToMs) : -1, playsSelection ? Math.max(selectionFromMs, selectionToMs) : -1, loopOn)
    }

    onMutedChanged: pushTrackGains()
    onSoloedChanged: pushTrackGains()
    onPixelsPerSecondChanged: hircEditorBackend.setWaveZoom(pixelsPerSecond)
    onViewStartChanged: scrollTo(scrollMs)
    onViewLengthChanged: scrollTo(scrollMs)
    onShownCursorChanged: {
        if (!playingHere)
            return
        var x = posX(shownCursor)
        if (x > viewWidth - 40 || x < 0)
            scrollTo(shownCursor - 60 / pixelsPerSecond * 1000)
    }

    onPlayingHereChanged: {
        if (!playingHere && hircEditorBackend.playSegmentId === segment.id)
            cursor = hircEditorBackend.playPosition
    }

    // A segment opened together with the call fits itself later, so the scroll waits until after that.
    function showAt(ms) {
        cursor = ms
        Qt.callLater(function() { timeline.scrollTo(ms - timeline.viewWidth / 3 / timeline.pixelsPerSecond * 1000) })
    }

    function subtrackChoice(track) {
        var choice = hircEditorBackend.subtrackChoices[String(track.id)]
        return choice === undefined ? 0 : Math.min(choice, Math.max(1, track.nsub || 1) - 1)
    }

    function toggleIn(map, key) {
        return Object.assign({}, map, { [key]: !map[key] })
    }

    onSegmentChanged: {
        var key = (segment.key || "") + ":" + (segment.id || "")
        if (key !== openedSegmentKey) {
            openedSegmentKey = key
            selectionFromMs = null
            selectionToMs = null
            cursor = segment.entry || 0
            fitSegment()
        }
    }
    onActiveChanged: if (active && (fitPending || fitted)) Qt.callLater(fitSegment)
    onVisibleChanged: if (!visible) hircEditorBackend.stopPlayback()

    spacing: 10

    Rectangle {
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumHeight: 200
        radius: 20
        color: Theme.window
        clip: true

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: timeline.narrow ? 8 : 12
                Layout.rightMargin: timeline.narrow ? 8 : 12
                Layout.topMargin: 5
                Layout.bottomMargin: 5
                spacing: timeline.narrow ? 2 : 6

                ToolGroup {
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "start"; tip: qsTranslate("Application", "Skip to start"); onClicked: timeline.skipToStart() }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: hircEditorBackend.playing ? "pause" : "play"; primary: true; tip: qsTranslate("Application", "Play / Pause"); onClicked: timeline.togglePlay() }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "stop"; tip: qsTranslate("Application", "Stop"); onClicked: hircEditorBackend.stopPlayback() }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "end"; tip: qsTranslate("Application", "Skip to end"); onClicked: timeline.skipToEnd() }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "loop"; checked: timeline.loopOn; tip: qsTranslate("Application", "Loop: after the Exit cue go back to the Entry cue, as the game does"); onClicked: { timeline.loopOn = !timeline.loopOn; hircEditorBackend.setLoop(timeline.loopOn) } }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "selplay"; checked: timeline.playSelectionOnly; tip: qsTranslate("Application", "Play the selection only: from its start to its end, and from its start again with Loop on"); onClicked: { timeline.playSelectionOnly = !timeline.playSelectionOnly; timeline.commitSelection() } }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "seam"; tip: qsTranslate("Application", "Play the loop seam: 4 s before Exit, then on from Entry"); onClicked: hircEditorBackend.playSeam() }
                }
                ToolRule {}
                ToolGroup {
                    UiPillTabs {
                        tabPadding: timeline.narrow ? 7 : 9
                        tabHeight: timeline.narrow ? 22 : 24
                        allowDuringWrite: true
                        current: timeline.effectiveMode
                        items: {
                            var modes = [{ key: "segment", text: qsTranslate("Application", "Segment"), tip: qsTranslate("Application", "Play the open segment on its own, looping from the Exit back to the Entry.") }]
                            if (timeline.inPlaylist)
                                modes.push({ key: "playlist", text: qsTranslate("Application", "Playlist"), tip: qsTranslate("Application", "Play follows the playlist and its transition rules; the timeline shows each segment while it plays.") })
                            return modes
                        }
                        onPicked: function(key) {
                            hircEditorBackend.stopPlayback()
                            timeline.playMode = key
                        }
                    }
                }
                ToolRule {}
                ToolGroup {
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "zin"; tip: qsTranslate("Application", "Zoom in"); shortcuts: [["Ctrl", qsTranslate("Application", "Wheel ↑")], ["Ctrl", "+"]]; onClicked: timeline.zoomBy(2) }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "zout"; tip: qsTranslate("Application", "Zoom out"); shortcuts: [["Ctrl", qsTranslate("Application", "Wheel ↓")], ["Ctrl", "−"]]; onClicked: timeline.zoomBy(0.5) }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "zsel"; tip: qsTranslate("Application", "Fit selection"); onClicked: timeline.zoomToSelection() }
                    UiIconButton { compact: timeline.narrow; allowDuringWrite: true; icon: "zfit"; tip: qsTranslate("Application", "Fit segment"); onClicked: timeline.fitSegment() }
                }
                ToolRule {}
                ToolGroup {
                    UiIconButton { compact: timeline.narrow; icon: "undo"; enabled: hircEditorBackend.canUndo; tip: qsTranslate("Application", "Undo"); onClicked: hircEditorBackend.undo() }
                    UiIconButton { compact: timeline.narrow; icon: "redo"; enabled: hircEditorBackend.canRedo; tip: qsTranslate("Application", "Redo"); onClicked: hircEditorBackend.redo() }
                }
                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 28
                    RowLayout {
                        anchors.right: parent.right
                        width: Math.min(180, parent.width)
                        height: parent.height
                        // A small window has no room for it, and the volume is the one of the Browser anyway.
                        visible: parent.width >= 70
                        spacing: 6
                        UiSvgIcon {
                            Layout.preferredWidth: 20
                            Layout.preferredHeight: 20
                            name: audioBrowserBackend.volume > 0 ? "volume" : "volume-off"
                            color: Theme.text
                        }
                        UiSlider {
                            id: playbackVolume
                            Layout.fillWidth: true
                            allowDuringWrite: true
                            // In the text's color, since the accent marks the track's volume, the one the mod takes.
                            fillColor: Theme.text
                            handlePressedColor: Theme.text
                            trackColor: Theme.editorBorder
                            handleSize: 12
                            from: 0
                            to: 100
                            value: audioBrowserBackend.volume
                            onMoved: audioBrowserBackend.setVolume(value)
                            UiTipArea {
                                text: playbackVolume.pressed ? "" : qsTranslate("Application", "Playback volume: changes only what you hear in XXAR, not the mod")
                                hoverSource: playbackVolume
                            }
                        }
                        Text {
                            visible: !timeline.narrow
                            Layout.preferredWidth: 34
                            horizontalAlignment: Text.AlignRight
                            text: audioBrowserBackend.volume + "%"
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
                    }
                }
                Rectangle {
                    Layout.preferredHeight: timeline.narrow ? 28 : 30
                    Layout.preferredWidth: widestTime.implicitWidth + (timeline.narrow ? 8 : 16)
                    radius: 10
                    color: Theme.lane
                    // The time with a 0, the widest digit, in the place of each one, so the box keeps its width while the time runs.
                    // The digits of the font tags stay as they are.
                    Text {
                        id: widestTime
                        visible: false
                        textFormat: Text.StyledText
                        text: timeText.text.replace(/\d(?![^<]*>)/g, "0")
                        font: timeText.font
                    }
                    Text {
                        id: timeText
                        anchors.right: parent.right
                        anchors.rightMargin: timeline.narrow ? 4 : 8
                        anchors.verticalCenter: parent.verticalCenter
                        textFormat: Text.StyledText
                        text: {
                            var small = "<font size='1' color='" + Theme.textMuted + "'>"
                            if (timeline.timeFormat === "bars") {
                                var relative = timeline.shownCursor - timeline.segment.entry
                                var bar = Math.floor(relative / timeline.segment.bar_ms)
                                var beat = (relative - bar * timeline.segment.bar_ms) / timeline.segment.beat_ms + 1
                                return String(bar + 1).padStart(3, "0") + small + " " + qsTranslate("Application", "bar") + " </font>" + beat.toFixed(2) + small + " " + qsTranslate("Application", "beat") + "</font>"
                            }
                            var ms = Math.max(0, Math.round(timeline.shownCursor))
                            return String(Math.floor(ms / 60000)).padStart(2, "0") + small + " m </font>" + String(Math.floor(ms / 1000) % 60).padStart(2, "0")
                                   + "." + String(ms % 1000).padStart(3, "0") + small + " s</font>"
                        }
                        color: Theme.textAccent
                        font.family: Theme.fontFamilyTitle
                        font.pixelSize: timeline.narrow ? 13 : 15
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }

            Item {
                id: area
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                Rectangle { anchors.fill: parent; color: Theme.lane }

                Column {
                    id: heads
                    width: 214
                    height: parent.height
                    z: 5

                    Rectangle {
                        width: parent.width
                        height: 30
                        color: Theme.window
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            Text {
                                Layout.fillWidth: true
                                text: timeline.timeFormat === "time" ? qsTranslate("Application", "min:sec") : qsTranslate("Application", "bars")
                                color: Theme.textMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                            }
                            UiToggleButton {
                                radius: 5
                                allowDuringWrite: true
                                text: timeline.timeFormat === "time" ? qsTranslate("Application", "Show bars") : qsTranslate("Application", "Show time")
                                onClicked: timeline.timeFormat = timeline.timeFormat === "time" ? "bars" : "time"
                            }
                        }
                    }
                    Repeater {
                        model: timeline.tracks
                        Column {
                            width: heads.width
                            Rectangle { width: parent.width; height: 1; color: Theme.divider }
                            HircTrackHead {
                                width: parent.width
                                height: timeline.trackHeight
                                track: modelData
                                trackCount: timeline.tracks.length
                                subtrackChoice: timeline.subtrackChoice(modelData)
                                muted: timeline.muted[modelData.id] === true
                                soloed: timeline.soloed[modelData.id] === true
                                onMuteToggled: timeline.muted = timeline.toggleIn(timeline.muted, modelData.id)
                                onSoloToggled: timeline.soloed = timeline.toggleIn(timeline.soloed, modelData.id)
                                onReplaceRequested: hircEditorBackend.replaceAudio(modelData.id)
                                onVolumeMoved: function(value) { timeline.setLiveVolume(modelData.id, value) }
                                onVolumeCommitted: function(value) {
                                    var trackId = modelData.id
                                    var current = modelData.vol === null || modelData.vol === undefined ? 0 : modelData.vol
                                    timeline.setLiveVolume(trackId, null)
                                    if (value !== current || modelData.vol === null)
                                        hircEditorBackend.setTrackVolume(trackId, value)
                                }
                                onMenuRequested: function(anchor) { timeline.openTrackMenu(anchor, modelData, hasSubtracks && !pickerShown, sizeLevel === "tiny") }
                                onSubtrackPicked: function(choice) { hircEditorBackend.setSubtrackChoice(modelData.id, choice) }
                            }
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: Theme.divider }
                    Rectangle {
                        width: parent.width
                        height: 50
                        color: Theme.window
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            Text { Layout.fillWidth: true; text: qsTranslate("Application", "Cues"); color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: 12 }
                        }
                    }
                }
                Rectangle { x: heads.width; width: 1; height: parent.height; color: Theme.divider; z: 5 }

                Item {
                    id: lanesView
                    x: heads.width + 1
                    width: area.width - x
                    height: area.height
                    clip: true
                    onWidthChanged: {
                        if (timeline.fitted && timeline.active)
                            Qt.callLater(timeline.fitSegment)
                        else
                            timeline.scrollTo(timeline.scrollMs)
                    }

                    WheelHandler {
                        acceptedModifiers: Qt.NoModifier
                        onWheel: function(event) {
                            var delta = event.angleDelta.x !== 0 ? event.angleDelta.x : event.angleDelta.y
                            timeline.scrollTo(timeline.posMs(-delta))
                        }
                    }
                    WheelHandler {
                        id: zoomWheel
                        acceptedModifiers: Qt.ControlModifier
                        onWheel: function(event) {
                            if (event.angleDelta.y !== 0)
                                timeline.zoomBy(event.angleDelta.y > 0 ? 1.25 : 0.8, zoomWheel.point.position.x)
                        }
                    }

                    Item {
                        id: lanes
                        width: lanesView.width
                        height: lanesView.height

                        TimeRuler {
                            width: parent.width
                            height: 30
                            viewStartMs: timeline.scrollMs
                            pixelsPerSecond: timeline.pixelsPerSecond
                            barsMode: timeline.timeFormat === "bars"
                            entryMs: timeline.entryMs
                            exitMs: timeline.exitMs
                            beatMs: timeline.segment.tempo ? timeline.segment.beat_ms : 500
                            beatsPerBar: Math.max(1, timeline.segment.sig_n || 4)
                            colors: uiTheme.colors
                        }
                        Rectangle { width: parent.width; height: 30; color: Theme.window; z: -1 }
                        UiMouseArea {
                            width: parent.width
                            height: 30
                            allowDuringWrite: true
                            dimParentWhileLocked: false
                            cursorShape: Qt.PointingHandCursor
                            onPressed: function(mouse) { timeline.setCursor(timeline.clickMsAt(mouse.x, (mouse.modifiers & Qt.AltModifier) !== 0, "cursor")) }
                        }

                        Repeater {
                            model: timeline.tracks
                            Item {
                                y: 30 + index * (timeline.trackHeight + 1)
                                width: lanes.width
                                height: timeline.trackHeight + 1
                                Rectangle { width: parent.width; height: 1; color: Theme.divider }
                                HircTrackLane {
                                    y: 1
                                    width: parent.width
                                    height: timeline.trackHeight
                                    timelineView: timeline
                                    track: modelData
                                    muted: timeline.muted[modelData.id] === true || (timeline.anySolo && timeline.soloed[modelData.id] !== true)
                                    // -1 lights every row before anything here plays, and -2 none, when the game's pick has no subtrack.
                                    audibleSub: {
                                        if ((modelData.nsub || 1) < 2)
                                            return -1
                                        var choice = timeline.subtrackChoice(modelData)
                                        if (choice >= 0)
                                            return choice
                                        var picked = hircEditorBackend.playSubtracks[String(modelData.id)]
                                        if (!timeline.heldHere || picked === undefined)
                                            return -1
                                        return picked >= 0 ? picked : -2
                                    }
                                }
                            }
                        }

                        Item {
                            id: cueLane
                            y: 30 + timeline.tracks.length * (timeline.trackHeight + 1)
                            width: lanes.width
                            height: 51
                            Rectangle { width: parent.width; height: 1; color: Theme.divider }
                            Rectangle { y: 1; width: parent.width; height: 50; color: Theme.window }
                            UiMouseArea {
                                y: 1
                                width: parent.width
                                height: 50
                                allowDuringWrite: true
                                dimParentWhileLocked: false
                                onPressed: function(mouse) { timeline.setCursor(timeline.clickMsAt(mouse.x, (mouse.modifiers & Qt.AltModifier) !== 0, "cursor")) }
                            }

                            Rectangle {
                                x: timeline.clampToView(timeline.posX(timeline.entryMs))
                                y: 28
                                width: Math.max(2, timeline.clampToView(timeline.posX(timeline.exitMs)) - x)
                                height: 17
                                radius: 4
                                color: Theme.accentWash
                                border.width: 1
                                border.color: Theme.accent
                                clip: true
                                Text {
                                    x: 6
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: qsTranslate("Application", "Loop body · %1").arg(hircEditorBackend.formatShort(timeline.exitMs - timeline.entryMs))
                                    color: Theme.textAccent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                }
                            }

                            CueFlag { which: "entry"; text: qsTranslate("Application", "Entry"); ms: timeline.entryMs }
                            CueFlag { which: "exit"; text: qsTranslate("Application", "Exit"); ms: timeline.exitMs }
                            Repeater {
                                model: timeline.segment.cues || []
                                CueFlag {
                                    which: "custom"
                                    cueIndex: index
                                    custom: true
                                    text: modelData.name || qsTranslate("Application", "(unnamed)")
                                    ms: timeline.liveCueIndex === index && timeline.liveCueMs !== null ? timeline.liveCueMs : modelData.ms
                                }
                            }
                        }

                        Item {
                            id: overlay
                            width: lanes.width
                            height: 30 + timeline.tracks.length * (timeline.trackHeight + 1) + 51
                            z: 10
                            readonly property real zeroX: timeline.posX(0)
                            readonly property real lanesBottom: 30 + timeline.tracks.length * (timeline.trackHeight + 1)

                            Rectangle {
                                visible: timeline.viewStart < 0
                                x: timeline.clampToView(timeline.posX(timeline.viewStart))
                                y: 30
                                width: timeline.clampToView(overlay.zeroX) - x
                                height: overlay.height - 30
                                color: Theme.withAlpha(Theme.shadow, 0.3)
                                Text {
                                    visible: timeline.msToX(-timeline.viewStart) >= 130
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.rightMargin: 8
                                    anchors.bottomMargin: 6
                                    text: qsTranslate("Application", "before 0 · never plays")
                                    color: Theme.textMuted
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                }
                            }
                            Rectangle { visible: timeline.viewStart < 0; x: timeline.clampToView(overlay.zeroX); width: 1; height: overlay.height; color: Theme.timelineZero }
                            HatchShade {
                                startX: overlay.zeroX
                                endX: timeline.posX(timeline.entryMs)
                                y: 30
                                height: overlay.lanesBottom - 30
                                label: endX - startX >= 70 ? qsTranslate("Application", "pre-entry") : ""
                            }
                            HatchShade {
                                startX: timeline.posX(timeline.exitMs)
                                endX: timeline.posX(timeline.viewStart) + Math.max(timeline.msToX(timeline.viewLength), timeline.viewWidth)
                                y: 30
                                height: overlay.lanesBottom - 30
                                label: endX - startX >= 70 ? qsTranslate("Application", "post-exit") : ""
                            }
                            DashedLine { x: timeline.clampToView(timeline.posX(timeline.entryMs)); y: 30; height: overlay.height - 30 }
                            DashedLine { x: timeline.clampToView(timeline.posX(timeline.exitMs)); y: 30; height: overlay.height - 30 }
                            Rectangle {
                                visible: timeline.hasSelection
                                x: timeline.clampToView(timeline.posX(Math.min(timeline.selectionFromMs || 0, timeline.selectionToMs || 0)))
                                y: 30
                                width: timeline.clampToView(timeline.posX(Math.max(timeline.selectionFromMs || 0, timeline.selectionToMs || 0))) - x
                                height: overlay.lanesBottom - 30
                                color: Theme.withAlpha(Theme.text, 0.09)
                                Rectangle { width: 1; height: parent.height; color: Theme.withAlpha(Theme.text, 0.45) }
                                Rectangle { x: parent.width - 1; width: 1; height: parent.height; color: Theme.withAlpha(Theme.text, 0.45) }
                            }
                            Item {
                                x: timeline.clampToView(timeline.posX(timeline.shownCursor)) - 1
                                width: 2
                                height: overlay.height
                                opacity: timeline.playingHere ? 1 : 0.7
                                Rectangle {
                                    visible: timeline.playingHere
                                    x: -3
                                    width: 8
                                    height: parent.height
                                    radius: 4
                                    color: Theme.withAlpha(Theme.accent, 0.25)
                                }
                                Rectangle { anchors.fill: parent; color: timeline.playingHere ? Theme.accentLight : Theme.marker }
                                Shape {
                                    x: -5
                                    y: 0
                                    preferredRendererType: Shape.CurveRenderer
                                    ShapePath {
                                        fillColor: timeline.playingHere ? Theme.accentLight : Theme.marker
                                        strokeColor: "transparent"
                                        PathSvg { path: "M0 0 L12 0 L6 6 Z" }
                                    }
                                }
                            }
                        }
                    }

                    ScrollBar {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        height: 10
                        orientation: Qt.Horizontal
                        policy: timeline.sideways ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                        size: timeline.viewWidth / Math.max(timeline.viewWidth, timeline.msToX(timeline.viewLength))
                        position: (timeline.scrollMs - timeline.viewStart) / timeline.viewLength
                        minimumSize: 24 / Math.max(1, width)
                        onPositionChanged: if (pressed) timeline.scrollTo(timeline.viewStart + position * timeline.viewLength)
                        contentItem: Rectangle { radius: 5; color: parent.pressed ? Theme.withAlpha(Theme.text, 0.34) : Theme.withAlpha(Theme.text, 0.22) }
                        background: Rectangle { color: Theme.withAlpha(Theme.text, 0.04) }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }

            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                Layout.topMargin: 6
                Layout.bottomMargin: 6
                spacing: 14

                Row {
                    spacing: 6
                    UiCheckLabel {
                        text: qsTranslate("Application", "Snap")
                        checked: timeline.snapOn
                        allowDuringWrite: true
                        onToggledByUser: function(on) { timeline.snapOn = on }
                        UiTipArea {
                            text: qsTranslate("Application", "Points: nearby cues, clip edges, cursor and start.\n10 ms: multiples of 10 ms.\n100 ms: multiples of 100 ms.\nHold Alt to skip snapping.")
                            hoverSource: parent
                        }
                    }
                    UiSelectBox {
                        width: 104
                        allowDuringWrite: true
                        enabled: timeline.snapOn
                        opacity: enabled ? 1 : 0.5
                        options: [
                            { text: qsTranslate("Application", "Points"), value: "points" },
                            { text: qsTranslate("Application", "10 ms"), value: "ms10" },
                            { text: qsTranslate("Application", "100 ms"), value: "ms100" }
                        ]
                        value: timeline.snapMode
                        onPicked: function(value) { timeline.snapMode = value }
                    }
                }
                Row {
                    spacing: 6
                    Text {
                        text: qsTranslate("Application", "Selection")
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: 11
                        anchors.verticalCenter: parent.verticalCenter
                        UiTipArea { text: qsTranslate("Application", "Drag in a track to select a range.") }
                    }
                    UiTextBox {
                        width: 80
                        allowDuringWrite: true
                        placeholder: qsTranslate("Application", "start")
                        value: timeline.hasSelection ? hircEditorBackend.formatTime(Math.min(timeline.selectionFromMs, timeline.selectionToMs)) : ""
                        onCommitted: function(text) { timeline.setSelectionText(text, null) }
                    }
                    UiTextBox {
                        width: 80
                        allowDuringWrite: true
                        placeholder: qsTranslate("Application", "end")
                        value: timeline.hasSelection ? hircEditorBackend.formatTime(Math.max(timeline.selectionFromMs, timeline.selectionToMs)) : ""
                        onCommitted: function(text) { timeline.setSelectionText(null, text) }
                    }
                    UiButton {
                        height: 26
                        implicitHeight: 26
                        fontSize: 12
                        enabled: timeline.hasSelection
                        text: qsTranslate("Application", "Set cues to selection")
                        buttonColor: enabled ? Theme.accent : Theme.accentDisabled
                        onClicked: hircEditorBackend.setCuesToSelection(Math.min(timeline.selectionFromMs, timeline.selectionToMs), Math.max(timeline.selectionFromMs, timeline.selectionToMs))
                    }
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    textFormat: Text.StyledText
                    text: timeline.statusOverride !== "" ? timeline.statusOverride : hircEditorBackend.playStatus
                    color: Theme.textMuted
                    linkColor: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }
        }
    }

    HircTimelineFields {
        Layout.fillWidth: true
        Layout.preferredHeight: 165
        narrow: timeline.narrow
        cursorMs: timeline.cursor
        onSourcePickerRequested: function(anchor, target) { sourcePicker.openForTarget(anchor, target) }
    }

    function setSelectionText(startText, endText) {
        var typed = (startText !== null ? startText : endText).trim()
        if (typed === "") {
            selectionFromMs = null
            selectionToMs = null
            commitSelection()
            return
        }
        var parsed = hircEditorBackend.parseTime(typed)
        if (parsed === null || parsed === undefined) {
            mainWindow.showErrorToast(qsTranslate("Application", "%1 is not a time.").arg(typed))
            return
        }
        var start = startText !== null ? parsed : (hasSelection ? Math.min(selectionFromMs, selectionToMs) : entryMs)
        var end = endText !== null ? parsed : (hasSelection ? Math.max(selectionFromMs, selectionToMs) : exitMs)
        if (start === end) {
            mainWindow.showErrorToast(qsTranslate("Application", "A selection needs a start and an end that differ."))
            return
        }
        selectionFromMs = Math.min(start, end)
        selectionToMs = Math.max(start, end)
        commitSelection()
    }

    // A head too short for its buttons or its subtrack picker leaves the same choices to the track menu.
    function openTrackMenu(anchor, track, offerSubtracks, offerButtons) {
        var trackId = track.id
        var entries = hircEditorBackend.trackMenu(trackId)
        if (offerButtons) {
            entries = entries.concat([{ sep: true }, { label: qsTranslate("Application", "Mute"), checked: timeline.muted[trackId] === true, action: "mute" }])
            if (timeline.tracks.length > 1)
                entries.push({ label: qsTranslate("Application", "Solo"), checked: timeline.soloed[trackId] === true, action: "solo" })
        }
        if (offerSubtracks) {
            var choice = subtrackChoice(track)
            entries = entries.concat([{ sep: true }, { head: qsTranslate("Application", "Subtrack") }])
            for (var sub = 0; sub < track.nsub; sub++)
                entries.push({ label: String(sub + 1), checked: choice === sub, action: "sub:" + sub })
            entries.push({ label: qsTranslate("Application", "Game"), checked: choice === -1, action: "sub:-1" })
        }
        page.openMenu(anchor, entries, function(action) {
            if (action === "mute")
                timeline.muted = timeline.toggleIn(timeline.muted, trackId)
            else if (action === "solo")
                timeline.soloed = timeline.toggleIn(timeline.soloed, trackId)
            else if (action.startsWith("sub:"))
                hircEditorBackend.setSubtrackChoice(trackId, Number(action.slice(4)))
            else if (action === "addwem") {
                var fields = hircEditorBackend.timelineFields
                var clipIndex = fields.track_id === trackId && fields.clip_index !== undefined && fields.clip.src ? fields.clip_index : 0
                addWemOverlay.openFor({ tid: trackId, ci: clipIndex, new_sub: track.clips.length === 0 })
            } else if (action === "addsub")
                sourcePicker.openForTarget(anchor, { tid: trackId, ci: 0, new_sub: true })
            else
                hircEditorBackend.trackAction(trackId, action)
        })
    }

    Shortcut { sequences: ["Ctrl++", "Ctrl+="]; enabled: timeline.active; onActivated: timeline.zoomBy(2) }
    Shortcut { sequence: "Ctrl+-"; enabled: timeline.active; onActivated: timeline.zoomBy(0.5) }

    component ToolGroup: Row {
        spacing: timeline.narrow ? 2 : 4
    }

    component ToolRule: Rectangle {
        Layout.preferredWidth: 1
        Layout.preferredHeight: 24
        color: Theme.divider
    }

    // The stripes keep their place on the stretch, so they scroll with it where the view cuts it.
    component HatchShade: Item {
        id: shade
        property string label: ""
        property real startX: 0
        property real endX: 0
        readonly property real cutLeft: x - startX
        x: timeline.clampToView(startX)
        width: Math.max(0, timeline.clampToView(endX) - x)
        clip: true
        Rectangle { anchors.fill: parent; color: Theme.withAlpha(Theme.shadow, 0.28) }
        Repeater {
            model: Math.ceil((shade.width + shade.height) / 12) + 1
            Rectangle {
                x: index * 12 - shade.height - shade.cutLeft % 12
                y: 0
                width: 6 * Math.SQRT2
                height: shade.height * Math.SQRT2 + 12
                rotation: 45
                transformOrigin: Item.TopLeft
                color: Theme.withAlpha(Theme.shadow, 0.16)
            }
        }
        Text {
            x: 8
            y: 28
            text: shade.label
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: 10
        }
    }

    component DashedLine: Column {
        spacing: 3
        clip: true
        width: 1
        Repeater {
            model: Math.ceil(parent.height / 7)
            Rectangle { width: 1; height: 4; color: Theme.accent }
        }
    }

    component CueFlag: Item {
        id: flag
        property string which: "entry"
        property int cueIndex: -1
        property bool custom: false
        property string text: ""
        property real ms: 0
        readonly property int order: which === "entry" ? 0 : which === "exit" ? 1 : 2 + cueIndex
        readonly property string snapOwner: custom ? "cue " + cueIndex : which
        readonly property var ledFlagTexts: {
            var texts = []
            for (var otherOrder = order + 1; otherOrder < timeline.flags.length; otherOrder++) {
                if (timeline.flagLead(otherOrder) === order)
                    texts.push(timeline.flags[otherOrder].text)
            }
            return texts
        }
        visible: flagMouse.pressed || timeline.flagLead(order) === order
        x: timeline.clampToView(timeline.posX(ms)) - 1
        y: 5
        width: flagRectangle.width
        height: 18
        z: 6
        Rectangle {
            id: flagRectangle
            width: Math.max(timeline.flagMinWidth, Math.min(flagText.implicitWidth + 13, timeline.nextFlagX(flag.ms) - flag.x - 3))
            height: 18
            color: flag.custom ? Theme.flagCustom : (flagMouse.pressed ? Theme.accentLight : Theme.accent)
            topRightRadius: 6
            bottomRightRadius: 6
            Rectangle { width: 2; height: parent.height; color: flag.custom ? Theme.textMuted : Theme.accentLight }
            Text {
                id: flagText
                x: 6
                width: flagRectangle.width - 9
                anchors.verticalCenter: parent.verticalCenter
                text: flag.text
                color: flag.custom ? Theme.text : Theme.textOnAccent
                font.family: Theme.fontFamily
                font.pixelSize: 11
                elide: Text.ElideRight
            }
        }
        UiTipArea {
            text: {
                if (flag.ledFlagTexts.length)
                    return flag.text + " · " + flag.ledFlagTexts.join(" · ")
                return flagText.truncated ? flag.text : ""
            }
            hoverSource: flagMouse
        }
        UiMouseArea {
            id: flagMouse
            anchors.fill: parent
            hoverEnabled: true
            dimParentWhileLocked: false
            preventStealing: true
            cursorShape: Qt.SizeHorCursor
            onPositionChanged: function(mouse) {
                if (!pressed)
                    return
                var free = (mouse.modifiers & Qt.AltModifier) !== 0
                var pointerMs = timeline.posMs(mapToItem(cueLane, mouse.x, mouse.y).x)
                var ms = timeline.snap(pointerMs, free, flag.snapOwner)
                var segment = timeline.segment
                if (flag.which === "custom") {
                    timeline.liveCueIndex = flag.cueIndex
                    timeline.liveCueMs = timeline.clamp(ms, 0, segment.view_end)
                    timeline.statusOverride = "<b>" + flag.text + "</b> " + hircEditorBackend.formatTime(timeline.liveCueMs)
                } else if (flag.which === "entry") {
                    timeline.liveEntry = timeline.clamp(ms, 0, timeline.exitMs - 100)
                    timeline.statusOverride = "<b>" + qsTranslate("Application", "Entry") + "</b> " + hircEditorBackend.formatTime(timeline.liveEntry)
                } else {
                    timeline.liveExit = Math.max(ms, timeline.entryMs + 100)
                    timeline.statusOverride = "<b>" + qsTranslate("Application", "Exit") + "</b> " + hircEditorBackend.formatTime(timeline.liveExit)
                }
            }
            onReleased: {
                var which = flag.which, cueIndex = flag.cueIndex
                var ms = which === "custom" ? timeline.liveCueMs : which === "entry" ? timeline.liveEntry : timeline.liveExit
                timeline.liveEntry = null
                timeline.liveExit = null
                timeline.liveCueIndex = -1
                timeline.liveCueMs = null
                timeline.statusOverride = ""
                // Moving a cue rebuilds the custom flags, so it runs once the released flag has finished with its own event.
                if (ms !== null)
                    Qt.callLater(function() { hircEditorBackend.moveCue(which, which === "custom" ? cueIndex : -1, ms) })
            }
        }
    }
}
