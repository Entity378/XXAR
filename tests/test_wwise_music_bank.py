import copy

import pytest

from helpers import build_bnk, hirc_object
from hirc_builders import (
    VOLUME,
    clip,
    music_ranseq,
    music_segment,
    music_switch,
    music_track,
    object_bodies_by_id,
    playlist_item,
    transition_rule,
)
from src.wwise import music_bank

BANK_ID = 640
TRACK_ID = 641
SECOND_TRACK_ID = 642
EMPTY_TRACK_ID = 643
SEGMENT_ID = 650
SECOND_SEGMENT_ID = 651
PLAYLIST_ID = 660
SWITCH_ID = 670
ROOT_ITEM_ID = 661
FIRST_ITEM_ID = 662
SECOND_ITEM_ID = 663
SOURCE_ID = 700
SECOND_SOURCE_ID = 701
NEW_SOURCE_ID = 900000001
CUE_ID = music_bank.fnv1_hash("Drop")
FADE_IN = (music_bank.FADE_IN_AUTOMATION, [(0.0, 0.0, 1), (0.25, 1.0, 9)])
FADE_OUT = (music_bank.FADE_OUT_AUTOMATION, [(0.0, 1.0, 9), (1.4, 1.0, 5), (1.9, 0.0, 9)])
VOLUME_CURVE = (0, [(0.0, 0.5, 4), (1.0, 1.0, 4)])


def bank(rule_flag=1, track_props=(), track_automations=(), fade_out=FADE_OUT):
    automations = [(0, *VOLUME_CURVE), (0, *FADE_IN), (0, *fade_out)] if fade_out else [(0, *VOLUME_CURVE), (0, *FADE_IN)]
    return build_bnk(BANK_ID, hirc_objects=[
        music_track(TRACK_ID, [clip(SOURCE_ID, play_at=-100.0, duration=2000.0, begin_trim=100.0)], props=track_props, parent_id=SEGMENT_ID,
                    automations=list(track_automations) or automations),
        music_track(SECOND_TRACK_ID, [clip(SECOND_SOURCE_ID, duration=3000.0)], parent_id=SECOND_SEGMENT_ID),
        # A track without clips, laid out as the games write it: no subtrack count after the empty clip list.
        music_track(EMPTY_TRACK_ID, [], source_ids=[], subtrack_count=None),
        music_segment(SEGMENT_ID, [TRACK_ID], 1900.0, entry_marker_position=200.0, cues=[(CUE_ID, 900.0, b"Drop\x00")]),
        music_segment(SECOND_SEGMENT_ID, [SECOND_TRACK_ID, EMPTY_TRACK_ID], 3000.0),
        music_ranseq(PLAYLIST_ID, [SEGMENT_ID, SECOND_SEGMENT_ID], [
            playlist_item(0, ROOT_ITEM_ID, 2, 1, rs_type=0),
            playlist_item(SEGMENT_ID, FIRST_ITEM_ID, 0, 1),
            playlist_item(SECOND_SEGMENT_ID, SECOND_ITEM_ID, 0, 0),
        ], rules=[transition_rule(post_exit=rule_flag, pre_entry=rule_flag), transition_rule(from_ids=(SEGMENT_ID,), post_exit=rule_flag, pre_entry=0, fade_in_ms=40,
                                                                                         transition_segment_id=SECOND_SEGMENT_ID)]),
        music_switch(SWITCH_ID, [PLAYLIST_ID]),
    ])


def patched(content, patches):
    new_content, count = music_bank.apply_object_patches(content, patches)
    return new_content, count, music_bank.parse_music_bank(new_content)[0]


@pytest.mark.parametrize("rule_flag", [1, 255])
def test_every_object_writes_back_byte_for_byte(rule_flag):
    content = bank(rule_flag=rule_flag)
    model, layouts = music_bank.parse_music_bank(content)

    assert model["unreadable"] == []
    for obj_type, obj_id, data_start, data_end in music_bank.iter_hirc_objects(content):
        if obj_type in (music_bank.HIRC_TYPE_MUSIC_SEGMENT, music_bank.HIRC_TYPE_MUSIC_TRACK, music_bank.HIRC_TYPE_MUSIC_RANSEQ):
            assert music_bank.write_music_object(model, layouts, obj_type, obj_id) == content[data_start:data_end]
    assert music_bank.write_music_bank(content, model, layouts, set(layouts)) == content


def test_the_model_reads_cues_fades_rules_and_the_playlist_tree():
    model, _ = music_bank.parse_music_bank(bank(rule_flag=255))

    segment = model["segments"][SEGMENT_ID]
    assert (segment["entry"], segment["exit"], segment["dur"]) == (200.0, 1900.0, 1900.0)
    assert segment["cues"] == [{"id": CUE_ID, "ms": 900.0, "name": "Drop"}]
    track_clip = model["tracks"][TRACK_ID]["clips"][0]
    assert (track_clip["fade_in"], track_clip["curve_in"], track_clip["fade_out"], track_clip["curve_out"]) == (250.0, 1, 500.0, 5)
    assert track_clip["automations"] == [{"type": 0, "points": [list(point) for point in VOLUME_CURVE[1]]}]
    assert model["tracks"][EMPTY_TRACK_ID]["clips"] == []
    rules = model["playlists"][PLAYLIST_ID]["rules"]
    assert [(rule["pre_entry"], rule["post_exit"], rule["trans_seg"]) for rule in rules] == [(True, True, 0), (False, True, SECOND_SEGMENT_ID)]
    tree = model["playlists"][PLAYLIST_ID]["tree"]
    assert [(kid["kind"], kid["seg"], kid["loop"]) for kid in tree["kids"]] == [("s", SEGMENT_ID, 1), ("s", SECOND_SEGMENT_ID, 0)]
    assert model["playlists"][PLAYLIST_ID]["sw"] == SWITCH_ID


def test_patches_carry_only_the_fields_that_changed():
    original, _ = music_bank.parse_music_bank(bank())
    edited = copy.deepcopy(original)
    edited["segments"][SEGMENT_ID]["entry"] = 300.0
    edited["tracks"][TRACK_ID]["vol"] = -3.0
    edited["playlists"][PLAYLIST_ID]["tree"]["kids"][1]["loop"] = 2

    patches = music_bank.object_patches(original, edited)

    assert [(patch["kind"], patch["id"], sorted(patch["fields"])) for patch in patches] == [
        ("segment", SEGMENT_ID, ["entry"]), ("track", TRACK_ID, ["vol"]), ("playlist", PLAYLIST_ID, ["tree"]),
    ]


def test_segment_patches_move_the_cues_and_name_a_cue_by_its_hash():
    content = bank()

    new_content, count, model = patched(content, [{"kind": "segment", "id": SEGMENT_ID, "fields": {
        "entry": 250.0, "exit": 1800.0, "cues": [{"id": 0, "name": "Build", "ms": 400.0}, {"id": CUE_ID, "name": "Drop", "ms": 1000.0}],
    }}])

    segment = model["segments"][SEGMENT_ID]
    assert count == 1
    assert (segment["entry"], segment["exit"]) == (250.0, 1800.0)
    assert segment["cues"] == [{"id": music_bank.fnv1_hash("Build"), "ms": 400.0, "name": "Build"}, {"id": CUE_ID, "ms": 1000.0, "name": "Drop"}]
    unchanged = {obj_id for obj_id, body in object_bodies_by_id(new_content).items() if body == object_bodies_by_id(content)[obj_id]}
    assert unchanged == set(object_bodies_by_id(content)) - {SEGMENT_ID}


@pytest.mark.parametrize(("track_props", "volume_db", "size_change"), [
    ((), -6.0, 5),
    (((VOLUME, -2.0),), -6.0, 0),
    (((VOLUME, -2.0),), None, -5),
])
def test_a_track_volume_is_inserted_overwritten_or_removed(track_props, volume_db, size_change):
    content = bank(track_props=track_props)

    new_content, _, model = patched(content, [{"kind": "track", "id": TRACK_ID, "fields": {"vol": volume_db}}])

    assert model["tracks"][TRACK_ID]["vol"] == volume_db
    assert len(new_content) - len(content) == size_change


def test_a_new_wem_in_the_source_list_is_streamed_like_the_entry_it_replaces():
    content = bank()
    original, _ = music_bank.parse_music_bank(content)
    clips = copy.deepcopy(original["tracks"][TRACK_ID]["clips"])
    clips[0]["src"] = NEW_SOURCE_ID

    new_content, _, model = patched(content, [{"kind": "track", "id": TRACK_ID, "fields": {"src_list": [NEW_SOURCE_ID], "clips": clips}}])

    _, layouts = music_bank.parse_music_bank(new_content)
    [entry] = layouts[TRACK_ID]["source_entries"]
    assert (entry["source_id"], entry["stream_type"], entry["plugin_id"]) == (NEW_SOURCE_ID, music_bank.STREAM_TYPE_STREAMING, music_bank.VORBIS_PLUGIN_ID)
    assert model["tracks"][TRACK_ID]["clips"][0]["src"] == NEW_SOURCE_ID


def test_fades_follow_their_clip_and_a_zero_length_fade_out_stays():
    zero_fade_out = (music_bank.FADE_OUT_AUTOMATION, [(0.0, 1.0, 9), (1.9, 1.0, 4), (1.9, 0.0, 9)])
    content = bank(fade_out=zero_fade_out)
    model, layouts = music_bank.parse_music_bank(content)
    assert music_bank.write_music_bank(content, model, layouts, {TRACK_ID}) == content

    clips = copy.deepcopy(model["tracks"][TRACK_ID]["clips"])
    clips[0].update(end_trim=-500.0, fade_out=300.0, fade_in=0.0)
    _, _, edited = patched(content, [{"kind": "track", "id": TRACK_ID, "fields": {"clips": clips}}])

    edited_clip = edited["tracks"][TRACK_ID]["clips"][0]
    assert (edited_clip["fade_in"], round(edited_clip["fade_out"], 3), round(edited_clip["fade_out_end"], 3)) == (0.0, 300.0, 1400.0)
    assert edited_clip["automations"] == model["tracks"][TRACK_ID]["clips"][0]["automations"]


def test_an_empty_track_takes_a_clip_and_its_subtrack_count():
    content = bank()
    new_clip = {"sub": 0, "src": SECOND_SOURCE_ID, "event_id": 0, "play_at": 0.0, "begin_trim": 0.0, "end_trim": 0.0, "src_dur": 1000.0,
                "fade_in": 0.0, "curve_in": 4, "fade_out": 0.0, "curve_out": 4}

    _, _, model = patched(content, [{"kind": "track", "id": EMPTY_TRACK_ID, "fields": {"clips": [new_clip], "src_list": [SECOND_SOURCE_ID], "sub_count": 1}}])

    track = model["tracks"][EMPTY_TRACK_ID]
    assert ([clip_entry["src"] for clip_entry in track["clips"]], track["src_list"], track["sub_count"]) == ([SECOND_SOURCE_ID], [SECOND_SOURCE_ID], 1)


@pytest.mark.parametrize("rule_flag", [1, 255])
def test_a_playlist_patch_rewrites_the_tree_and_keeps_the_banks_true_flag(rule_flag):
    content = bank(rule_flag=rule_flag)
    original, _ = music_bank.parse_music_bank(content)
    playlist = copy.deepcopy(original["playlists"][PLAYLIST_ID])
    playlist["tree"]["rs"] = 3
    playlist["tree"]["kids"].reverse()
    playlist["rules"][1]["pre_entry"] = True

    new_content, _, model = patched(content, [{"kind": "playlist", "id": PLAYLIST_ID, "fields": {"tree": playlist["tree"], "rules": playlist["rules"]}}])

    assert model["playlists"][PLAYLIST_ID]["tree"] == playlist["tree"]
    assert model["playlists"][PLAYLIST_ID]["rules"] == playlist["rules"]
    rule_bytes = object_bodies_by_id(new_content)[PLAYLIST_ID]
    assert rule_bytes.count(bytes([rule_flag])) >= object_bodies_by_id(content)[PLAYLIST_ID].count(bytes([rule_flag]))
    assert len(new_content) == len(content)


def test_an_unknown_object_is_skipped_and_leaves_the_bank_alone():
    content = bank()

    new_content, count = music_bank.apply_object_patches(content, [{"kind": "track", "id": 999, "fields": {"vol": 1.0}}])

    assert (new_content, count) == (content, 0)


def test_a_patch_that_would_break_an_object_is_refused():
    content = bank()

    with pytest.raises(ValueError):
        music_bank.apply_object_patches(content, [{"kind": "track", "id": SECOND_TRACK_ID, "fields": {"type": music_bank.TRACK_TYPE_SWITCH}}])


def test_renamed_sources_follow_into_the_track_patches():
    patches = [{"kind": "track", "id": TRACK_ID, "fields": {"src_list": [SOURCE_ID, NEW_SOURCE_ID], "clips": [{"src": NEW_SOURCE_ID}]}}]

    music_bank.rename_patch_sources(patches, {NEW_SOURCE_ID: NEW_SOURCE_ID + 5})

    assert patches[0]["fields"] == {"src_list": [SOURCE_ID, NEW_SOURCE_ID + 5], "clips": [{"src": NEW_SOURCE_ID + 5}]}
    assert music_bank.patch_source_ids(patches) == {SOURCE_ID, NEW_SOURCE_ID + 5}


def test_a_bank_without_music_has_no_music_objects():
    assert not music_bank.has_music_objects(build_bnk(BANK_ID, hirc_objects=[hirc_object(0x02, 1, b"\x00" * 16)]))
    assert music_bank.has_music_objects(bank())
