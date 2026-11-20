import pytest

from helpers import build_bnk, make_wem
from hirc_builders import (
    PITCH,
    VOLUME,
    clip,
    music_ranseq,
    music_ranseq_intro_loop,
    music_segment,
    music_switch,
    music_track,
    playlist_item,
    read_f32,
    read_f64,
    read_u32,
    sound,
)
from src.wwise.bnk_file import BNKFile
from src.wwise.legacy_music_patches import (
    _scan_bnk_music_objects,
    _scan_bnk_playlists,
    apply_playlist_patches_to_bnk,
    apply_track_patches_to_bnk,
)
from src.wwise.music_bank import RS_TYPE_CONTINUOUS_SEQUENCE, RS_TYPE_STEP_RANDOM

BANK_ID = 1376947663
TRACK_ID = 0x21F0B0D5
SECOND_TRACK_ID = 0x21F0B0D6
PLACEHOLDER_TRACK_ID = 0x21F0B0D7
SEGMENT_ID = 0x14874D4C
LOOP_SEGMENT_ID = 0x14874D4D
SWITCH_ID = 0x30000100
PLAYLIST_ID = 0x30000000
SFX_ID = 0x40000000
FIRST_SOURCE = 0x3C7B454C
SECOND_SOURCE = 0x3C7B454D
SFX_SOURCE = 0x3C7B4500
REMAPPED_SOURCE = 0x7A000001
MISSING_TRACK_ID = 0x7FFFFFFF
BANK_WEMS = {FIRST_SOURCE: make_wem(1, 40), 0x77: make_wem(2, 23)}
BANK_BASE_IN_PCK = 0x10000
ROOT_ITEM_ID = 0x31000001
GROUP_ITEM_ID = 0x31000002
INTRO_ITEM_ID = 0x31000003
LOOP_ITEM_ID = 0x31000004
MISSING_ITEM_ID = 0x31FFFFFF
MISSING_PLAYLIST_ID = 0x30FFFFFF


def music_bank(first_track_props=(), second_track_props=(), first_source=FIRST_SOURCE, first_ms=5000.0, wems=None):
    return build_bnk(BANK_ID, wems=wems, hirc_objects=[
        music_track(TRACK_ID, [clip(first_source, duration=first_ms)], props=first_track_props, parent_id=SEGMENT_ID),
        music_segment(SEGMENT_ID, [TRACK_ID], first_ms),
        music_track(SECOND_TRACK_ID, [clip(SECOND_SOURCE, duration=8000.0)], props=second_track_props, parent_id=LOOP_SEGMENT_ID),
        music_segment(LOOP_SEGMENT_ID, [SECOND_TRACK_ID], 8000.0),
        music_track(PLACEHOLDER_TRACK_ID, [], source_ids=[]),
        music_ranseq_intro_loop(PLAYLIST_ID, SEGMENT_ID, LOOP_SEGMENT_ID),
        music_switch(SWITCH_ID, [PLAYLIST_ID]),
        sound(SFX_ID, SFX_SOURCE, props=[(VOLUME, -3.0)]),
    ])


def objects_by_id(bnk_bytes, bank_base=0):
    return {music_object["obj_id"]: music_object for music_object in _scan_bnk_music_objects(bnk_bytes, bank_base)}


def test_scan_music_objects_describes_every_music_type():
    bnk_bytes = music_bank(first_track_props=[(VOLUME, -9.0)], second_track_props=[(PITCH, 100.0)], wems=BANK_WEMS)

    music_objects = objects_by_id(bnk_bytes, BANK_BASE_IN_PCK)

    assert {obj_id: music_object["type"] for obj_id, music_object in music_objects.items()} == {
        TRACK_ID: "MusicTrack",
        SEGMENT_ID: "MusicSegment",
        SECOND_TRACK_ID: "MusicTrack",
        LOOP_SEGMENT_ID: "MusicSegment",
        PLACEHOLDER_TRACK_ID: "MusicTrack",
        PLAYLIST_ID: "MusicRanSeqCntr",
        SWITCH_ID: "MusicSwitchCntr",
    }
    volume_fields = {
        obj_id: (music_object["has_volume"], music_object["volume_db"], music_object["volume_insertable"])
        for obj_id, music_object in music_objects.items()
    }
    assert volume_fields == {
        TRACK_ID: (True, -9.0, True),
        SEGMENT_ID: (False, None, False),
        SECOND_TRACK_ID: (False, None, True),
        LOOP_SEGMENT_ID: (False, None, False),
        PLACEHOLDER_TRACK_ID: (False, None, False),
        PLAYLIST_ID: (False, None, False),
        SWITCH_ID: (False, None, False),
    }
    assert not any(key.startswith("_") for music_object in music_objects.values() for key in music_object)


def test_scan_music_objects_reports_offsets_inside_the_pck():
    bnk_bytes = music_bank(first_track_props=[(VOLUME, -9.0)])

    first_track = objects_by_id(bnk_bytes, BANK_BASE_IN_PCK)[TRACK_ID]

    assert first_track["loop_ms"] == 5000.0
    assert [slot["source_id"] for slot in first_track["sources"] + first_track["playlist"]] == [FIRST_SOURCE, FIRST_SOURCE]
    for slot in first_track["sources"] + first_track["playlist"]:
        assert read_u32(bnk_bytes, slot["abs_offset_in_pck"] - BANK_BASE_IN_PCK) == FIRST_SOURCE
    assert read_f32(bnk_bytes, first_track["volume_offset_abs"] - BANK_BASE_IN_PCK) == -9.0
    assert read_f64(bnk_bytes, first_track["loop_duration_offset_abs"] - BANK_BASE_IN_PCK) == 5000.0
    assert first_track["loop_clear_offset_abs"] == first_track["playlist"][0]["abs_offset_in_pck"] + 4


def test_tracks_sharing_a_source_keep_their_own_volume():
    bnk_bytes = build_bnk(BANK_ID, hirc_objects=[
        music_track(TRACK_ID, [clip(FIRST_SOURCE)], props=[(VOLUME, -9.0)]),
        music_track(SECOND_TRACK_ID, [clip(FIRST_SOURCE)], props=[(VOLUME, -2.0)]),
    ])

    music_objects = objects_by_id(bnk_bytes)

    assert (music_objects[TRACK_ID]["volume_db"], music_objects[SECOND_TRACK_ID]["volume_db"]) == (-9.0, -2.0)


def test_track_patches_need_a_mutable_bank():
    with pytest.raises(TypeError):
        apply_track_patches_to_bnk(music_bank(), [{"track_obj_id": TRACK_ID, "volume_db": -3.0}])


def test_no_track_patches_leave_the_bank_alone():
    bnk_bytes = bytearray(music_bank())

    assert apply_track_patches_to_bnk(bnk_bytes, []) == {"remaps": 0, "loops": 0, "volumes": 0}
    assert bytes(bnk_bytes) == music_bank()


def test_volume_patch_overwrites_an_existing_volume_in_place():
    bnk_bytes = bytearray(music_bank(first_track_props=[(VOLUME, -9.0)], wems=BANK_WEMS))

    result = apply_track_patches_to_bnk(bnk_bytes, [{"track_obj_id": TRACK_ID, "volume_db": -3.0}])

    assert result == {"remaps": 0, "loops": 0, "volumes": 1}
    assert bytes(bnk_bytes) == music_bank(first_track_props=[(VOLUME, -3.0)], wems=BANK_WEMS)


def test_volume_patch_inserts_a_missing_volume_and_grows_the_bank():
    original_bnk = music_bank(first_track_props=[(PITCH, 100.0)], wems=BANK_WEMS)
    bnk_bytes = bytearray(original_bnk)

    result = apply_track_patches_to_bnk(bnk_bytes, [{"track_obj_id": TRACK_ID, "volume_db": -4.5}])

    assert result == {"remaps": 0, "loops": 0, "volumes": 1}
    assert bytes(bnk_bytes) == music_bank(first_track_props=[(VOLUME, -4.5), (PITCH, 100.0)], wems=BANK_WEMS)
    assert len(bnk_bytes) == len(original_bnk) + 5
    assert BNKFile(bnk_bytes=bytes(bnk_bytes)).extract_wem(FIRST_SOURCE) == BANK_WEMS[FIRST_SOURCE]


def test_loop_patch_rewrites_the_clip_and_its_segment():
    bnk_bytes = bytearray(music_bank())

    result = apply_track_patches_to_bnk(bnk_bytes, [{"track_obj_id": TRACK_ID, "loop_ms": 7250.0}])

    assert result["loops"] > 0
    assert bytes(bnk_bytes) == music_bank(first_ms=7250.0)


def test_source_remap_rewrites_both_slots():
    bnk_bytes = bytearray(music_bank())
    remaps = [
        {"slot": "src", "index": 0, "old_source_id": FIRST_SOURCE, "new_source_id": REMAPPED_SOURCE},
        {"slot": "playlist", "index": 0, "old_source_id": FIRST_SOURCE, "new_source_id": REMAPPED_SOURCE},
    ]

    result = apply_track_patches_to_bnk(bnk_bytes, [{"track_obj_id": TRACK_ID, "source_remaps": remaps}])

    assert result == {"remaps": 2, "loops": 0, "volumes": 0}
    assert bytes(bnk_bytes) == music_bank(first_source=REMAPPED_SOURCE)


def test_source_remap_is_idempotent_and_skips_bad_descriptors():
    bnk_bytes = bytearray(music_bank())
    remaps = [
        {"slot": "src", "index": 0, "old_source_id": FIRST_SOURCE, "new_source_id": REMAPPED_SOURCE},
        {"slot": "playlist", "index": 0, "old_source_id": FIRST_SOURCE, "new_source_id": REMAPPED_SOURCE},
        {"slot": "playlist", "index": 3, "new_source_id": REMAPPED_SOURCE},
        {"slot": "src", "index": 0, "new_source_id": "not a number"},
    ]
    patches = [{"track_obj_id": TRACK_ID, "source_remaps": remaps}, {"track_obj_id": MISSING_TRACK_ID, "source_remaps": remaps}]
    apply_track_patches_to_bnk(bnk_bytes, patches)

    second_result = apply_track_patches_to_bnk(bnk_bytes, patches)

    assert second_result == {"remaps": 0, "loops": 0, "volumes": 0}
    assert bytes(bnk_bytes) == music_bank(first_source=REMAPPED_SOURCE)


def test_loop_patch_follows_a_remap_in_the_same_patch():
    bnk_bytes = bytearray(music_bank())
    remaps = [
        {"slot": "src", "index": 0, "new_source_id": REMAPPED_SOURCE},
        {"slot": "playlist", "index": 0, "new_source_id": REMAPPED_SOURCE},
    ]

    apply_track_patches_to_bnk(bnk_bytes, [{"track_obj_id": TRACK_ID, "source_remaps": remaps, "loop_ms": 6100.0, "volume_db": -2.0}])

    assert bytes(bnk_bytes) == music_bank(first_track_props=[(VOLUME, -2.0)], first_source=REMAPPED_SOURCE, first_ms=6100.0)


def intro_then_loop_playlist(group_rs_type=RS_TYPE_CONTINUOUS_SEQUENCE, group_loop=0, intro_loop=1, loop_loop=0):
    # Genshin's Chasm battle theme: the intro segment plays once, then the loop segment repeats forever.
    return [
        playlist_item(0, ROOT_ITEM_ID, 1, 1, rs_type=RS_TYPE_CONTINUOUS_SEQUENCE),
        playlist_item(0, GROUP_ITEM_ID, 2, group_loop, rs_type=group_rs_type),
        playlist_item(SEGMENT_ID, INTRO_ITEM_ID, 0, intro_loop),
        playlist_item(LOOP_SEGMENT_ID, LOOP_ITEM_ID, 0, loop_loop),
    ]


def playlist_bank(playlist_items=None):
    # Both tracks play the same source, as the two halves of one song do in the game.
    return build_bnk(BANK_ID, hirc_objects=[
        music_track(TRACK_ID, [clip(FIRST_SOURCE)], parent_id=SEGMENT_ID),
        music_segment(SEGMENT_ID, [TRACK_ID], 1000.0),
        music_track(SECOND_TRACK_ID, [clip(FIRST_SOURCE)], parent_id=LOOP_SEGMENT_ID),
        music_segment(LOOP_SEGMENT_ID, [SECOND_TRACK_ID], 1000.0),
        music_ranseq(PLAYLIST_ID, [SEGMENT_ID, LOOP_SEGMENT_ID], playlist_items or intro_then_loop_playlist()),
    ])


def playlist_items_by_id(bnk_bytes):
    return dict(_scan_bnk_playlists(bnk_bytes))


def test_playlist_tree_lists_its_items_depth_first():
    items = playlist_items_by_id(playlist_bank())[PLAYLIST_ID]

    assert [(item["item_id"], item["depth"], item["rs_type"], item["loop_count"], item["segment_id"]) for item in items] == [
        (ROOT_ITEM_ID, 0, RS_TYPE_CONTINUOUS_SEQUENCE, 1, 0),
        (GROUP_ITEM_ID, 1, RS_TYPE_CONTINUOUS_SEQUENCE, 0, 0),
        (INTRO_ITEM_ID, 2, -1, 1, SEGMENT_ID),
        (LOOP_ITEM_ID, 2, -1, 0, LOOP_SEGMENT_ID),
    ]


def test_a_trailing_subtree_is_not_taken_for_the_whole_playlist():
    # The intro item ends with avoidRepeat 2 and two zero flags, which reads as a count of 2 before the loop subtree.
    playlist_items = [
        playlist_item(0, ROOT_ITEM_ID, 2, 1, rs_type=RS_TYPE_CONTINUOUS_SEQUENCE),
        playlist_item(SEGMENT_ID, INTRO_ITEM_ID, 0, 1, avoid_repeat=2),
        playlist_item(0, GROUP_ITEM_ID, 1, 0, rs_type=RS_TYPE_CONTINUOUS_SEQUENCE),
        playlist_item(LOOP_SEGMENT_ID, LOOP_ITEM_ID, 0, 1),
    ]

    items = playlist_items_by_id(playlist_bank(playlist_items))[PLAYLIST_ID]

    assert [item["item_id"] for item in items] == [ROOT_ITEM_ID, INTRO_ITEM_ID, GROUP_ITEM_ID, LOOP_ITEM_ID]


def test_a_playlist_naming_an_unknown_segment_stays_unread():
    playlist_items = [playlist_item(0, ROOT_ITEM_ID, 1, 0, rs_type=RS_TYPE_CONTINUOUS_SEQUENCE), playlist_item(0x7FFFFFF0, INTRO_ITEM_ID, 0, 1)]

    assert PLAYLIST_ID not in playlist_items_by_id(playlist_bank(playlist_items))


def test_playlist_patch_sets_play_types_and_loop_counts_in_place():
    bnk_bytes = bytearray(playlist_bank())
    patches = [{"playlist_obj_id": PLAYLIST_ID, "item_edits": [
        {"item_id": GROUP_ITEM_ID, "rs_type": RS_TYPE_STEP_RANDOM, "loop_count": 1},
        {"item_id": INTRO_ITEM_ID, "loop_count": 0},
        {"item_id": LOOP_ITEM_ID, "loop_count": 0},
    ]}]

    assert apply_playlist_patches_to_bnk(bnk_bytes, patches) == 3
    assert bytes(bnk_bytes) == playlist_bank(intro_then_loop_playlist(group_rs_type=RS_TYPE_STEP_RANDOM, group_loop=1, intro_loop=0))
    assert apply_playlist_patches_to_bnk(bnk_bytes, patches) == 0


def test_playlist_patch_skips_unknown_ids_and_invalid_values():
    bnk_bytes = bytearray(playlist_bank())
    patches = [
        {"playlist_obj_id": PLAYLIST_ID, "item_edits": [
            {"item_id": MISSING_ITEM_ID, "loop_count": 3},
            {"item_id": GROUP_ITEM_ID, "rs_type": 7},
            {"item_id": INTRO_ITEM_ID, "loop_count": -1},
            {"item_id": INTRO_ITEM_ID, "rs_type": RS_TYPE_STEP_RANDOM},
            {"item_id": "not a number", "loop_count": 2},
        ]},
        {"playlist_obj_id": MISSING_PLAYLIST_ID, "item_edits": [{"item_id": GROUP_ITEM_ID, "loop_count": 2}]},
        {"playlist_obj_id": None, "item_edits": [{"item_id": GROUP_ITEM_ID, "loop_count": 2}]},
    ]

    assert apply_playlist_patches_to_bnk(bnk_bytes, patches) == 0
    assert bytes(bnk_bytes) == playlist_bank()


def test_playlist_patches_need_a_mutable_bank():
    with pytest.raises(TypeError):
        apply_playlist_patches_to_bnk(playlist_bank(), [])
