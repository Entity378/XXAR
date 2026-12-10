import struct
from dataclasses import dataclass, field
from typing import Optional

from src.system.logger import get_logger
from src.wwise.hirc_music_bank import iter_hirc_objects
from src.wwise.hirc_objects import ENTRY_CUE_ID, EXIT_CUE_ID, HIRC_TYPE_MUSIC_SEGMENT, HIRC_TYPE_MUSIC_TRACK, VOLUME_PROP_ID

logger = get_logger(__name__)

# Timings that differ by less than this slack count as equal, absorbing sub-ms rounding.
# It stays far below the hundreds-of-ms gap that marks a loop-with-tail segment.
_CONCAT_TOLERANCE_MS = 2.0

# AkTrackSrcInfo layout (44 bytes per item).
# Fields: trackID(4) + sourceID(4) + eventID(4) + fPlayAt(8) + fBeginTrimOffset(8) + fEndTrimOffset(8) + fSrcDuration(8).
_TRACK_SRC_INFO_SIZE = 44
_TRACK_SRC_PLAY_AT_OFFSET_IN_ITEM = 12   # offset of fPlayAt within a playlist item
_TRACK_SRC_DURATION_OFFSET_IN_ITEM = 36  # offset of fSrcDuration within a playlist item

# AkBankSourceData layout (14 bytes per source).
# Fields: pluginID(4) + streamType(1) + sourceID(4) + mediaSize(4) + sourceBits(1).
_SOURCE_DATA_SIZE = 14
_SOURCE_ID_OFFSET_IN_SOURCE = 5  # after pluginID(4) + streamType(1)


@dataclass
class TrackPatchInfo:
    source_id: int
    source_duration_offset: int
    play_at_offset: int
    clear_region_offset: int # Offset of the eventID, where the playlist fields rewritten by a duration patch begin.


@dataclass
class VolumePatchInfo:
    source_id: int
    prop_count_offset: int   # absolute offset of the cProps byte
    volume_value_offset: int         # absolute offset of the volume float (overwrite) or values-array insertion point
    has_existing_volume: bool        # True = overwrite in-place, False = need insert
    object_size_field_offset: int = 0  # absolute offset of the enclosing MusicTrack object's u32 size field
    prop_count: int = 0                  # current property count in this AkPropBundle
    ids_start_offset: int = 0        # absolute offset where the prop-id array begins (prop_count_offset + 1)


@dataclass
class SegmentPatchInfo:
    duration_offset: int
    exit_marker_position_offset: int
    entry_marker_position_offset: Optional[int] = None  # None when the segment has no entry cue
    associated_source_ids: set = field(default_factory=set)
    member_clips: list = field(default_factory=list)  # TrackPatchInfo of the segment's clips (for timeline re-timing)
    has_alternative_subtracks: bool = False


@dataclass
class BankPatchTargets:
    tracks: list = field(default_factory=list)
    segments: list = field(default_factory=list)
    volume_patches: list = field(default_factory=list)


def scan_bank_for_patch_targets(content, source_ids):
    # Find MusicTrack/MusicSegment HIRC objects referencing source_ids; return absolute duration-field offsets.
    if not source_ids:
        return BankPatchTargets()

    source_id_set = set(int(source_id) for source_id in source_ids)
    all_tracks = []
    all_segments = []
    all_volume = []

    for hirc_data_start, hirc_data_size in _find_hirc_sections(content):
        section_end = hirc_data_start + hirc_data_size
        num_objects = struct.unpack_from("<I", content, hirc_data_start)[0]
        object_offset = hirc_data_start + 4

        section_tracks = []
        source_ids_by_track_id = {}
        clips_by_track_id = {}
        subtrack_count_by_track_id = {}
        section_segment_candidates = []

        for _ in range(num_objects):
            if object_offset + 5 > section_end:
                break
            object_type = content[object_offset]
            object_size = struct.unpack_from("<I", content, object_offset + 1)[0]
            object_data_start = object_offset + 5
            if object_data_start + object_size > len(content):
                break

            if object_type == HIRC_TYPE_MUSIC_TRACK:
                parsed_track = _parse_track_clips(content, object_data_start, object_size)
                if parsed_track is not None:
                    clips_by_track_id[parsed_track[0]] = parsed_track[2]
                    if parsed_track[3] + 4 <= object_data_start + object_size:
                        subtrack_count_by_track_id[parsed_track[0]] = struct.unpack_from("<I", content, parsed_track[3])[0]
                result = _parse_music_track(
                    content, object_data_start, object_size, parsed_track, source_id_set
                )
                if result is not None:
                    track_id, patches, volume_patches = result
                    section_tracks.extend(patches)
                    all_volume.extend(volume_patches)
                    source_ids_by_track_id[track_id] = {
                        patch.source_id for patch in patches
                    }

            elif object_type == HIRC_TYPE_MUSIC_SEGMENT:
                segment_info = _parse_music_segment(content, object_data_start, object_size)
                if segment_info is not None:
                    section_segment_candidates.append(
                        (object_data_start, object_size, segment_info)
                    )

            object_offset = object_data_start + object_size

        if not section_tracks:
            continue

        # A track belongs to a segment whose MusicNodeParams region (before fDuration) holds its obj_id bytes, at any offset.
        # Each 4-byte window of the region is looked up among the tracks' ids, so a bank of thousands of tracks and segments takes one pass.
        track_ids_by_bytes = {struct.pack("<I", track_id): track_id for track_id in clips_by_track_id}
        track_positions = {track_id: position for position, track_id in enumerate(clips_by_track_id)}

        for segment_data_start, segment_size, segment_info in section_segment_candidates:
            node_params_end = segment_info.duration_offset - segment_data_start
            segment_node_data = bytes(content[segment_data_start : segment_data_start + node_params_end])
            windows = {segment_node_data[index:index + 4] for index in range(len(segment_node_data) - 3)}
            linked_track_ids = sorted((track_ids_by_bytes[window] for window in windows if window in track_ids_by_bytes), key=track_positions.__getitem__)
            associated = set()
            for track_id in linked_track_ids:
                associated.update(source_ids_by_track_id.get(track_id, set()))
            if associated:
                segment_info.associated_source_ids = associated
                # Untouched clips are members too, so a chain re-timing sees the whole timeline (e.g. a loop after a replaced intro).
                segment_info.member_clips = [clip for track_id in linked_track_ids for clip in clips_by_track_id[track_id]]
                segment_info.has_alternative_subtracks = any(subtrack_count_by_track_id.get(track_id, 1) > 1 for track_id in linked_track_ids)
                all_segments.append(segment_info)

        all_tracks.extend(section_tracks)

    return BankPatchTargets(
        tracks=all_tracks, segments=all_segments, volume_patches=all_volume,
    )


def music_track_source_ids(bnk_bytes):
    # The WEMs the MusicTracks of a bank play, read with the clip parser of scan_bank_for_patch_targets.
    # So a WEM counts as music exactly when the patches below find a track to change for it.
    source_ids = set()
    for object_type, _, data_start, data_end in iter_hirc_objects(bnk_bytes):
        if object_type != HIRC_TYPE_MUSIC_TRACK:
            continue
        parsed_track = _parse_track_clips(bnk_bytes, data_start, data_end - data_start)
        if parsed_track is not None:
            source_ids.update(clip.source_id for clip in parsed_track[2] if clip.source_id in parsed_track[1])
    return source_ids


def apply_volume_patches(content, volume_patches, volume_db_by_source):
    # In-place overwrite only: tracks without an existing Volume property in their AkPropBundle are skipped to avoid shifting offsets/corrupting.
    patched = 0
    skipped = 0

    for volume_patch in volume_patches:
        volume_db = volume_db_by_source.get(volume_patch.source_id)
        if volume_db is None:
            continue
        if not volume_patch.has_existing_volume:
            skipped += 1
            continue
        volume_bytes = struct.pack("<f", volume_db)
        content[volume_patch.volume_value_offset : volume_patch.volume_value_offset + 4] = volume_bytes
        patched += 1

    if skipped:
        logger.info(f"[HIRC Patch] Volume: skipped {skipped} track(s) without existing volume property")

    return {"patched": patched, "inserted": 0, "total_shift": 0}


def apply_volume_inserts(content, volume_patches, volume_db_by_source):
    # Insert a Volume (0x00) prop into MusicTracks that lack one, growing an isolated bnk buffer.
    # 0x00 sorts to the front so the bundle stays ascending, and only the object size field is bumped.
    inserts = {}
    for volume_patch in volume_patches:
        if volume_patch.has_existing_volume:
            continue
        volume_db = volume_db_by_source.get(volume_patch.source_id)
        if volume_db is None:
            continue
        # One insert per bundle even if several sources share the same MusicTrack.
        if volume_patch.prop_count_offset not in inserts:
            inserts[volume_patch.prop_count_offset] = (volume_patch, volume_db)

    inserted = 0
    for prop_count_offset in sorted(inserts.keys(), reverse=True):
        volume_patch, volume_db = inserts[prop_count_offset]
        values_start = volume_patch.ids_start_offset + volume_patch.prop_count
        # Insert the value then the id, both at the front of their arrays.
        # Doing the higher offset first keeps the lower insertion point valid.
        content[values_start:values_start] = struct.pack("<f", volume_db)
        content[volume_patch.ids_start_offset:volume_patch.ids_start_offset] = bytes([VOLUME_PROP_ID])
        content[prop_count_offset] = volume_patch.prop_count + 1
        if volume_patch.object_size_field_offset:
            old_size = struct.unpack_from("<I", content, volume_patch.object_size_field_offset)[0]
            struct.pack_into("<I", content, volume_patch.object_size_field_offset, old_size + 5)
        inserted += 1

    if inserted:
        logger.info(f"[HIRC Patch] Volume: inserted {inserted} new volume property(ies)")

    return {"patched": 0, "inserted": inserted, "total_shift": inserted * 5}


def apply_duration_patches(content, targets, duration_ms_by_source):
    # Timings are read before the first write, so every step works on the timeline as it was.
    original_timings = {}
    for clip in [*targets.tracks, *(clip for segment in targets.segments for clip in segment.member_clips)]:
        if clip.clear_region_offset not in original_timings:
            original_timings[clip.clear_region_offset] = _read_clip_timing(content, clip)
    replaced_clip_offsets = {track.clear_region_offset for track in targets.tracks if track.source_id in duration_ms_by_source}
    patched_offsets = 0
    patched_source_ids = set()

    # Pass 1 starts each replaced clip where its old audio became audible, clears eventID and trims and sets fSrcDuration.
    # Keeping fPlayAt under a cleared begin trim would put the start of the new audio before the segment and cut it.
    for track in targets.tracks:
        if track.clear_region_offset not in replaced_clip_offsets:
            continue
        item_fields = slice(track.clear_region_offset, track.source_duration_offset + 8)
        new_item_fields = struct.pack("<Idddd", 0, original_timings[track.clear_region_offset].audible_start, 0.0, 0.0, float(duration_ms_by_source[track.source_id]))
        if content[item_fields] == new_item_fields:
            continue
        content[item_fields] = new_item_fields
        patched_offsets += 1
        patched_source_ids.add(track.source_id)

    # Pass 2 re-times every sequential chain, keeping any silence after it, and elsewhere only replaced clips that end their segment.
    # A loop-with-tail keeps its musical fDuration and is not re-timed.
    for segment in targets.segments:
        chain = _sequential_chain(segment, original_timings, replaced_clip_offsets)
        if chain is not None:
            segment_offsets, segment_source_ids = _retime_chain(content, segment, chain, original_timings, replaced_clip_offsets, duration_ms_by_source)
        else:
            segment_offsets, segment_source_ids = _retime_replaced_clips(content, segment, original_timings, replaced_clip_offsets, duration_ms_by_source)
        patched_offsets += segment_offsets + _follow_entry_cue(content, segment, original_timings, replaced_clip_offsets)
        patched_source_ids.update(segment_source_ids)

    return {
        "patched_offsets": patched_offsets,
        "patched_source_ids": patched_source_ids,
    }


@dataclass(frozen=True)
class _ClipTiming:
    play_at: float
    begin_trim: float
    end_trim: float
    source_duration: float

    @property
    def audible_start(self):
        return self.play_at + self.begin_trim

    @property
    def audible_end(self):
        return self.play_at + self.source_duration + self.end_trim

    @property
    def audible_length(self):
        return self.audible_end - self.audible_start


def _read_clip_timing(content, clip):
    # fPlayAt, fBeginTrimOffset, fEndTrimOffset and fSrcDuration are consecutive doubles in a playlist item.
    return _ClipTiming(*struct.unpack_from("<dddd", content, clip.play_at_offset))


def _retime_replaced_clips(content, segment, original_timings, replaced_clip_offsets, duration_ms_by_source):
    # Outside a sequential chain only the replaced clips move, each by how much the replaced clips before it grew.
    # Spans include the trims, so an end trim landing on fDuration reads as a concatenation; returns (patched offsets, source ids).
    clips = [clip for clip in segment.member_clips if clip.clear_region_offset in replaced_clip_offsets]
    if not clips:
        return 0, set()
    old_clips_end = max(original_timings[clip.clear_region_offset].audible_end for clip in clips)
    old_segment_duration = struct.unpack_from("<d", content, segment.duration_offset)[0]
    # A loop-with-tail and a segment with silence after the replaced clips keep their fDuration and timing.
    if abs(old_segment_duration - old_clips_end) > _CONCAT_TOLERANCE_MS:
        return 0, set()

    patched_offsets = 0
    new_clip_ends = []
    for clip in clips:
        timing = original_timings[clip.clear_region_offset]
        # Pass 1 left the clip at its old audible start, so only the growth of the clips that finish before it moves it again.
        shift = sum(
            float(duration_ms_by_source[other.source_id]) - original_timings[other.clear_region_offset].audible_length
            for other in clips
            if other is not clip and original_timings[other.clear_region_offset].audible_end <= timing.audible_start + _CONCAT_TOLERANCE_MS
        )
        if abs(shift) > 1e-6:
            struct.pack_into("<d", content, clip.play_at_offset, timing.audible_start + shift)
            patched_offsets += 1
        new_clip_ends.append(timing.audible_start + shift + float(duration_ms_by_source[clip.source_id]))

    patched_offsets += _write_segment_duration(content, segment, max(new_clip_ends))
    if not patched_offsets:
        return 0, set()
    return patched_offsets, {clip.source_id for clip in clips}


def _follow_entry_cue(content, segment, original_timings, replaced_clip_offsets):
    # The entry cue stays on the clip that plays at it, and moves to the start of a replaced one so none of it is skipped as pre-entry.
    # Untouched layers playing at the cue keep it on their downbeat instead; returns the number of patched offsets.
    if segment.entry_marker_position_offset is None:
        return 0
    entry = struct.unpack_from("<d", content, segment.entry_marker_position_offset)[0]
    clips_at_entry = []
    for clip in segment.member_clips:
        timing = original_timings[clip.clear_region_offset]
        if clip.source_id and timing.audible_start < timing.audible_end and timing.audible_start - _CONCAT_TOLERANCE_MS <= entry < timing.audible_end:
            clips_at_entry.append(clip)
    if not clips_at_entry:
        return 0
    # On the boundary between two clips the cue belongs to the one that starts there.
    latest_start = max(original_timings[clip.clear_region_offset].audible_start for clip in clips_at_entry)
    clips_at_entry = [clip for clip in clips_at_entry if original_timings[clip.clear_region_offset].audible_start >= latest_start - _CONCAT_TOLERANCE_MS]
    untouched_clips = [clip for clip in clips_at_entry if clip.clear_region_offset not in replaced_clip_offsets]
    if untouched_clips:
        clip = untouched_clips[0]
        new_entry = entry + _read_clip_timing(content, clip).audible_start - original_timings[clip.clear_region_offset].audible_start
    else:
        new_entry = min(_read_clip_timing(content, clip).audible_start for clip in clips_at_entry)
    if abs(new_entry - entry) <= 1e-6:
        return 0
    struct.pack_into("<d", content, segment.entry_marker_position_offset, new_entry)
    return 1


def _sequential_chain(segment, original_timings, replaced_clip_offsets):
    # Member clips sorted by audible start when distinct sources play one after another, like an intro then its loop.
    # Parallel layers, splices of one source and switch/random alternatives return None and keep the replaced-clips-only re-timing.
    if segment.has_alternative_subtracks:
        return None
    chain = [clip for clip in segment.member_clips if clip.source_id != 0 and original_timings[clip.clear_region_offset].source_duration > 0]
    if len(chain) < 2 or len({clip.source_id for clip in chain}) != len(chain):
        return None
    if not any(clip.clear_region_offset in replaced_clip_offsets for clip in chain):
        return None
    chain.sort(key=lambda clip: original_timings[clip.clear_region_offset].audible_start)
    chain_timings = [original_timings[clip.clear_region_offset] for clip in chain]
    for index, earlier in enumerate(chain_timings):
        for later in chain_timings[index + 1:]:
            overlap = min(earlier.audible_end, later.audible_end) - later.audible_start
            if later.audible_start <= earlier.audible_start + _CONCAT_TOLERANCE_MS or overlap > 0.5 * min(earlier.audible_length, later.audible_length):
                return None
    return chain


def _retime_chain(content, segment, chain, original_timings, replaced_clip_offsets, duration_ms_by_source):
    # Each clip moves by how much the clips before it grew, so an untouched loop starts where a replaced intro now ends.
    # Silence after the chain keeps its length and a loop-with-tail keeps its musical fDuration; returns (patched offsets, replaced or moved source ids).
    old_chain_end = max(original_timings[clip.clear_region_offset].audible_end for clip in chain)
    old_segment_duration = struct.unpack_from("<d", content, segment.duration_offset)[0]
    trailing_silence_ms = old_segment_duration - old_chain_end
    if trailing_silence_ms < -_CONCAT_TOLERANCE_MS:
        return 0, set()
    if trailing_silence_ms <= _CONCAT_TOLERANCE_MS:
        trailing_silence_ms = 0.0

    patched_offsets = 0
    changed_source_ids = set()
    shift = 0.0
    new_clip_ends = []
    for clip in chain:
        timing = original_timings[clip.clear_region_offset]
        if clip.clear_region_offset in replaced_clip_offsets:
            # Pass 1 already moved a replaced clip to where its old audio became audible.
            play_at = timing.audible_start
            new_end = timing.audible_start + float(duration_ms_by_source[clip.source_id])
            changed_source_ids.add(clip.source_id)
        else:
            play_at = timing.play_at
            new_end = timing.audible_end
        if abs(shift) > 1e-6:
            struct.pack_into("<d", content, clip.play_at_offset, play_at + shift)
            patched_offsets += 1
            changed_source_ids.add(clip.source_id)
        new_clip_ends.append(new_end + shift)
        shift = new_end + shift - timing.audible_end

    patched_offsets += _write_segment_duration(content, segment, max(new_clip_ends) + trailing_silence_ms)
    if not patched_offsets:
        return 0, set()
    return patched_offsets, changed_source_ids


def _write_segment_duration(content, segment, new_segment_duration):
    # fDuration and the exit marker always move together; returns 1 when they were rewritten.
    old_segment_duration = struct.unpack_from("<d", content, segment.duration_offset)[0]
    old_marker_position = struct.unpack_from("<d", content, segment.exit_marker_position_offset)[0]
    if abs(new_segment_duration - old_segment_duration) > 1e-6 or abs(new_segment_duration - old_marker_position) > 1e-6:
        struct.pack_into("<d", content, segment.duration_offset, new_segment_duration)
        struct.pack_into("<d", content, segment.exit_marker_position_offset, new_segment_duration)
        return 1
    return 0


# Internal helpers


def _find_hirc_sections(content):
    # Yield (data_start, data_size) for each HIRC section in raw bytes.
    # data_start points to the first byte after the 8-byte header (HIRC + u32 size), i.e. the numItems u32.
    # data_size is the section payload size.
    results = []
    content_length = len(content)
    position = -1
    while True:
        position = content.find(b"HIRC", position + 1)
        if position == -1:
            break
        if position + 12 > content_length:
            break
        section_size = struct.unpack_from("<I", content, position + 4)[0]
        if section_size < 4 or position + 8 + section_size > content_length:
            continue
        results.append((position + 8, section_size))
    return results


def _parse_track_clips(content, data_start, object_size):
    # Returns (obj_id, track_source_ids, every playlist clip as TrackPatchInfo, playlist end offset), or None on an unexpected layout.
    end = data_start + object_size
    if data_start + 9 > end:
        return None

    object_id = struct.unpack_from("<I", content, data_start)[0]
    # flags: 1 byte at d+4
    num_sources = struct.unpack_from("<I", content, data_start + 5)[0]
    if num_sources > 100:
        return None

    p = data_start + 9
    source_end = p + num_sources * _SOURCE_DATA_SIZE
    if source_end > end:
        return None

    track_source_ids = set()
    for _ in range(num_sources):
        source_id = struct.unpack_from("<I", content, p + _SOURCE_ID_OFFSET_IN_SOURCE)[0]
        track_source_ids.add(source_id)
        p += _SOURCE_DATA_SIZE

    if p + 4 > end:
        return None
    num_playlist = struct.unpack_from("<I", content, p)[0]
    p += 4
    if num_playlist > 100:
        return None

    items_end = p + num_playlist * _TRACK_SRC_INFO_SIZE
    if items_end > end:
        return None

    clips = []
    for _ in range(num_playlist):
        clips.append(
            TrackPatchInfo(
                source_id=struct.unpack_from("<I", content, p + 4)[0],
                source_duration_offset=p + _TRACK_SRC_DURATION_OFFSET_IN_ITEM,
                play_at_offset=p + _TRACK_SRC_PLAY_AT_OFFSET_IN_ITEM,
                clear_region_offset=p + 8,
            )
        )
        p += _TRACK_SRC_INFO_SIZE
    return object_id, track_source_ids, clips, p


def _parse_music_track(content, data_start, object_size, parsed_track, source_ids):
    # Returns (obj_id, [TrackPatchInfo], [VolumePatchInfo]) when the track references any id in `source_ids`, else None.
    end = data_start + object_size
    if parsed_track is None:
        return None
    object_id, track_source_ids, clips, p = parsed_track

    if not (track_source_ids & source_ids):
        return None

    patches = [clip for clip in clips if clip.source_id in source_ids]
    if not patches:
        return None

    # parse AkPropBundle for volume
    try:
        object_size_field_offset = data_start - 4  # u32 size field precedes the object data
        volume_patches = _parse_volume_from_track(
            content, p, end, patches, object_size_field_offset
        )
    except Exception:
        # If parsing fails (unexpected layout), skip volume for this track.
        volume_patches = []
    return (object_id, patches, volume_patches)


def _parse_volume_from_track(content, p, end, track_patches, object_size_field_offset=0):
    # Post-playlist section of a MusicTrack; walks NodeBaseParams to find the AkPropBundle Volume entry.
    # Layout reference: parse_hirc_examples.py.
    if p + 8 > end:
        return []

    # numSubTrack + numClipAutomation
    p += 4  # numSubTrack
    num_clip = struct.unpack_from("<I", content, p)[0]
    p += 4
    if num_clip > 200:
        return []

    # Skip clip automation items
    for _ in range(num_clip):
        if p + 12 > end:
            return []
        p += 8  # uClipIndex(4) + eAutoType(4)
        num_points = struct.unpack_from("<I", content, p)[0]
        p += 4
        if num_points > 10000:
            return []
        p += 12 * num_points  # AkRTPCGraphPoint: from(f32) + to(f32) + interp(u32)

    # eTrackType(4) + bIsTransitionEnabled(1)
    if p + 5 > end:
        return []
    p += 4  # eTrackType
    p += 1  # bIsTransitionEnabled

    # NodeBaseParams (Music variant)
    if p + 2 > end:
        return []
    p += 1  # bIsOverrideParentFX
    fx_count = content[p]
    p += 1

    if fx_count > 0:
        if p + 1 > end:
            return []
        p += 1  # bitsMainFXBypass
        p += 6 * fx_count  # FXChunk: fxIndex(1) + fxID(4) + bIsShareSet(1)

    # directParentID(4) + byBitVector(1)
    if p + 5 > end:
        return []
    p += 4  # directParentID
    p += 1  # byBitVector

    # AkPropBundle
    if p + 1 > end:
        return []
    prop_count = content[p]
    prop_count_offset = p
    p += 1

    if prop_count > 50:
        return []
    if p + prop_count + prop_count * 4 > end:
        return []

    # Read property IDs
    ids_start_offset = p  # start of the prop-id array (= prop_count_offset + 1)
    prop_ids = list(content[p : p + prop_count])
    p += prop_count  # now at start of values array

    # Look for Volume (property ID 0x00)
    volume_value_offset = None
    has_existing = False
    for i, prop_id in enumerate(prop_ids):
        if prop_id == VOLUME_PROP_ID:
            volume_value_offset = p + i * 4
            has_existing = True
            break

    if not has_existing:
        # Volume sorts to the front, so its value goes at the start of the values array.
        volume_value_offset = p

    # Create one VolumePatchInfo per matched source in this track
    results = []
    for track_patch in track_patches:
        results.append(
            VolumePatchInfo(
                source_id=track_patch.source_id,
                prop_count_offset=prop_count_offset,
                volume_value_offset=volume_value_offset,
                has_existing_volume=has_existing,
                object_size_field_offset=object_size_field_offset,
                prop_count=prop_count,
                ids_start_offset=ids_start_offset,
            )
        )
    return results


def _parse_music_segment(content, data_start, object_size):
    # Parse a MusicSegment (0x0A) HIRC object.
    # Uses marker-scanning heuristic to locate fDuration and the fPosition of the entry and end markers.
    # Returns SegmentPatchInfo or None.
    data = content[data_start : data_start + object_size]

    for try_offset in range(40, object_size - 15):
        marker_count = struct.unpack_from("<I", data, try_offset)[0]
        if marker_count < 1 or marker_count > 500:
            continue

        p = try_offset + 4
        parsed_ok = True
        last_id = None
        last_position_data_offset = None
        entry_position_data_offset = None

        for _ in range(marker_count):
            if p + 16 > object_size:
                parsed_ok = False
                break
            marker_id = struct.unpack_from("<I", data, p)[0]
            name_length = struct.unpack_from("<I", data, p + 12)[0]
            if name_length > 500:
                parsed_ok = False
                break
            if marker_id == ENTRY_CUE_ID:
                entry_position_data_offset = p + 4
            last_id = marker_id
            last_position_data_offset = p + 4  # fPosition is 4 bytes after marker start
            p += 16 + name_length

        if not parsed_ok or p != object_size or last_id != EXIT_CUE_ID:
            continue

        return SegmentPatchInfo(
            duration_offset=data_start + try_offset - 8,
            exit_marker_position_offset=data_start + last_position_data_offset,
            entry_marker_position_offset=None if entry_position_data_offset is None else data_start + entry_position_data_offset,
        )

    return None
