import json

import numpy as np
import pytest

import hirc_builders
from bridge_helpers import game_lock_free, holding_game_lock, make_zzz_install, read_pck_wem, sandbox_app_environment, write_mod_package
from helpers import build_bnk, build_pck, configure_game_in_settings, make_game_install, make_wem, record_signal, wait_until
from mod_builders import bank_bytes

PLAYLIST_BANK_ID = 502
PLAYLIST_ID = 9100
GROUP_ITEM_ID = 9101
INTRO_ITEM_ID = 9102
LOOP_ITEM_ID = 9103
INTRO_SEGMENT_ID = 9110
LOOP_SEGMENT_ID = 9111
INTRO_TRACK_ID = 9120
LOOP_TRACK_ID = 9121
TRACK_SOURCE_ID = 7001
NEW_WEM_ID = 123456
DECODED_MS = 2000.0
RANDOM_PICK_EDITS = [
    {"item_id": GROUP_ITEM_ID, "rs_type": 3, "loop_count": 1},
    {"item_id": INTRO_ITEM_ID, "loop_count": 0},
    {"item_id": LOOP_ITEM_ID, "loop_count": 0},
]


@pytest.fixture
def sandbox(monkeypatch):
    return sandbox_app_environment(monkeypatch)


@pytest.fixture
def decoded_wems(monkeypatch):
    # vgmstream is not needed to stage a WEM: every one decodes to two seconds of silence.
    from src.gui.bridges.hirc_audio_media import MEDIA, DecodedAudio

    monkeypatch.setattr(MEDIA, "decode_wem_file", lambda wem_path: DecodedAudio(np.zeros((int(DECODED_MS * 48), 2), dtype=np.int16), 48000))


def activate(game_id):
    import src.games.app_config as app_config

    app_config.switch_active_game(game_id)


@pytest.fixture
def install(tmp_path):
    # An intro segment played once before a loop segment, both on the same source.
    playlist_bank = build_bnk(PLAYLIST_BANK_ID, hirc_objects=[
        hirc_builders.music_track(INTRO_TRACK_ID, [hirc_builders.clip(TRACK_SOURCE_ID)], parent_id=INTRO_SEGMENT_ID),
        hirc_builders.music_segment(INTRO_SEGMENT_ID, [INTRO_TRACK_ID], 1000.0),
        hirc_builders.music_track(LOOP_TRACK_ID, [hirc_builders.clip(TRACK_SOURCE_ID)], parent_id=LOOP_SEGMENT_ID),
        hirc_builders.music_segment(LOOP_SEGMENT_ID, [LOOP_TRACK_ID], 1000.0),
        hirc_builders.music_ranseq(PLAYLIST_ID, [INTRO_SEGMENT_ID, LOOP_SEGMENT_ID], [
            hirc_builders.playlist_item(0, GROUP_ITEM_ID, 2, 0, rs_type=0),
            hirc_builders.playlist_item(INTRO_SEGMENT_ID, INTRO_ITEM_ID, 0, 1),
            hirc_builders.playlist_item(LOOP_SEGMENT_ID, LOOP_ITEM_ID, 0, 0),
        ]),
    ])
    game_install = make_game_install(tmp_path / "games", "genshin", {
        "Banks0.pck": build_pck(banks=[(PLAYLIST_BANK_ID, 0, playlist_bank), (501, 0, build_bnk(501, {31: make_wem(31)}))]),
        "Music0.pck": build_pck(sounds=[(TRACK_SOURCE_ID, 0, make_wem(TRACK_SOURCE_ID, 128))]),
        "Streamed0.pck": build_pck(sounds=[(32, 0, make_wem(32, 128))]),
    })
    configure_game_in_settings(game_install)
    activate("genshin")
    return game_install


@pytest.fixture
def editor(qapp, sandbox):
    from src.gui.bridges.hirc_editor_bridge import HircEditorBridge

    bridge = HircEditorBridge()
    yield bridge
    bridge.stopPlayback()
    bridge._workers.shutdown()
    assert wait_until(game_lock_free)


def scan(editor):
    # Like the app after a game switch, the scan starts from a fresh session of the active game.
    editor.unloadAll()
    editor.refresh()
    assert wait_until(lambda: not editor.scanning and not editor._workers.is_running("scan"))


def idle(editor):
    return game_lock_free() and not editor._workers.is_running("convert")


def tree_rows(editor):
    return {row["id"]: row for row in editor.playlist["tree_rows"]}


def overlay_model(game_install):
    from src.wwise.music_bank import parse_music_bank

    return parse_music_bank(bank_bytes(game_install.persistent_root / "Banks0.pck", PLAYLIST_BANK_ID))[0]


def wem_file(tmp_path, wem_id=NEW_WEM_ID):
    path = tmp_path / "audio" / f"{wem_id}.wem"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_wem(wem_id, 96))
    return path


def make_random_pick(editor):
    editor.setPlayType(GROUP_ITEM_ID, 3)
    editor.stepLoop(INTRO_ITEM_ID, 1)


def test_a_scan_without_a_configured_game_finds_no_music(editor):
    scan(editor)

    assert (editor.scanStatus, editor.statusText) == ("", "Loaded 0 playlists in 0 banks.")
    assert editor.playlist == {}


def test_a_scan_lists_the_banks_with_playlists_and_the_music_pcks(editor, install):
    scan(editor)

    rows = editor.musicRows.rows
    assert [(row["kind"], row["label"]) for row in rows if row["kind"] == "bank"] == [("bank", f"Banks0.pck › bnk {PLAYLIST_BANK_ID}")]
    assert editor.playlist["id"] == PLAYLIST_ID
    assert [pck["name"] for pck in editor.musicPcks] == ["Music0.pck"]


def test_zzz_music_pcks_come_with_their_folder(editor, tmp_path):
    configure_game_in_settings(make_zzz_install(tmp_path / "games"))
    activate("zzz")

    scan(editor)

    assert [pck["name"] for pck in editor.musicPcks] == ["Full/Streamed_SFX_1.pck"]


def test_edits_are_saved_as_the_draft_and_come_back_with_the_next_scan(editor, install, qapp, sandbox):
    from src.settings.config_manager import get_game_hirc_draft_file
    from src.gui.bridges.hirc_editor_bridge import HircEditorBridge

    scan(editor)
    make_random_pick(editor)

    saved = json.loads(get_game_hirc_draft_file("genshin").read_text(encoding="utf-8"))
    assert [(entry["pck"], entry["bnk"], [patch["kind"] for patch in entry["patches"]]) for entry in saved["banks"]] == [
        ("Banks0.pck", PLAYLIST_BANK_ID, ["playlist"])
    ]
    reopened = HircEditorBridge()
    try:
        scan(reopened)
        assert reopened.changesCount == 1
        assert (tree_rows(reopened)[GROUP_ITEM_ID]["rs"], tree_rows(reopened)[INTRO_ITEM_ID]["loop"]) == (3, 2)
    finally:
        reopened._workers.shutdown()


def test_the_draft_is_kept_per_game(editor, install):
    scan(editor)
    make_random_pick(editor)

    activate("hsr")
    scan(editor)
    assert editor.changesCount == 0

    activate("genshin")
    scan(editor)
    assert editor.changesCount == 1


def test_a_draft_of_the_first_editor_opens_as_edits(editor, install):
    from src.settings.config_manager import get_game_hirc_draft_file

    draft_file = get_game_hirc_draft_file("genshin")
    draft_file.parent.mkdir(parents=True, exist_ok=True)
    draft_file.write_text(json.dumps({"media_adds": [], "track_patches": [], "playlist_patches": [
        {"pck_name": "Banks0.pck", "bnk_id": PLAYLIST_BANK_ID, "playlist_obj_id": PLAYLIST_ID, "item_edits": RANDOM_PICK_EDITS}
    ]}), encoding="utf-8")

    scan(editor)

    assert editor.changesCount == 1
    assert [(tree_rows(editor)[item_id]["rs"], tree_rows(editor)[item_id]["loop"]) for item_id in (GROUP_ITEM_ID, INTRO_ITEM_ID, LOOP_ITEM_ID)] == [
        (3, 1), (-1, 0), (-1, 0)
    ]


def test_a_draft_wem_is_found_by_its_id_when_the_profile_moved(editor, install):
    # Roaming can bring the draft to a machine where its folder sits at another path, and a WEM no remap plays yet still counts.
    from src.settings.config_manager import get_game_hirc_draft_file, get_game_hirc_draft_wem_dir

    wem_dir = get_game_hirc_draft_wem_dir("genshin")
    wem_dir.mkdir(parents=True, exist_ok=True)
    (wem_dir / f"{NEW_WEM_ID}.wem").write_bytes(make_wem(NEW_WEM_ID, 96))
    get_game_hirc_draft_file("genshin").write_text(json.dumps({"track_patches": [], "playlist_patches": [], "media_adds": [
        {"pck_name": "Music0.pck", "wem_id": NEW_WEM_ID, "wem_path": f"D:/Another profile/hirc_draft_wems/{NEW_WEM_ID}.wem", "lang_id": 0,
         "source_name": "song.wav"},
    ]}), encoding="utf-8")

    scan(editor)

    assert (wem_dir / f"{NEW_WEM_ID}.wem").exists()
    assert [row["kind"] for row in editor.changeRows()] == ["ADD"]


def test_apply_with_an_empty_draft_reports_nothing_staged(editor, install):
    toasts = record_signal(editor.toastRequested)
    scan(editor)

    editor.applyChanges()

    assert toasts == [("Nothing staged to apply.",)]
    assert list(install.persistent_root.rglob("*.pck")) == []


def test_apply_rewrites_the_playlist_in_the_persistent_overlay(editor, install):
    from src.mods.persistent_originals import load_written_overlays

    scan(editor)
    make_random_pick(editor)

    editor.applyChanges()

    assert wait_until(lambda: idle(editor) and (install.persistent_root / "Banks0.pck").exists())
    tree = overlay_model(install)["playlists"][PLAYLIST_ID]["tree"]
    assert (tree["rs"], [leaf["loop"] for leaf in tree["kids"]]) == (3, [2, 0])
    assert (install.persistent_root / "Banks0.pck").stat().st_size == (install.streaming_root / "Banks0.pck").stat().st_size
    assert "Banks0.pck" in load_written_overlays("genshin")


def test_an_added_wem_lands_in_its_media_pck_and_plays_in_its_clip(editor, install, tmp_path, decoded_wems):
    from src.settings.config_manager import get_game_hirc_draft_wem_dir

    scan(editor)
    editor.addWem(str(wem_file(tmp_path)), str(NEW_WEM_ID), "Music0.pck", {"tid": INTRO_TRACK_ID, "ci": 0, "new_sub": False})
    assert wait_until(lambda: idle(editor) and editor.changesCount == 2)
    assert (get_game_hirc_draft_wem_dir("genshin") / f"{NEW_WEM_ID}.wem").read_bytes() == make_wem(NEW_WEM_ID, 96)

    editor.applyChanges()

    assert wait_until(lambda: idle(editor) and (install.persistent_root / "Banks0.pck").exists())
    assert read_pck_wem(install.persistent_root / "Music0.pck", NEW_WEM_ID) == make_wem(NEW_WEM_ID, 96)
    track = overlay_model(install)["tracks"][INTRO_TRACK_ID]
    assert (track["src_list"], track["clips"][0]["src"], track["clips"][0]["src_dur"]) == ([NEW_WEM_ID], NEW_WEM_ID, DECODED_MS)


def test_replace_audio_retimes_the_segment_to_the_new_wem(editor, install, tmp_path, sandbox, decoded_wems):
    scan(editor)
    sandbox.dialog_answers["open_file"] = str(wem_file(tmp_path))

    editor.replaceAudio(LOOP_TRACK_ID)

    assert wait_until(lambda: idle(editor) and editor.changesCount == 3)
    bank = editor._session.bank()
    replaced_clip = bank.track(LOOP_TRACK_ID)["clips"][0]
    assert bank.cur["sources"][replaced_clip["src"]]["added"]
    assert (replaced_clip["src_dur"], bank.segment(LOOP_SEGMENT_ID)["exit"]) == (DECODED_MS, DECODED_MS)


def test_an_id_the_game_already_uses_is_never_converted(editor, install, tmp_path):
    scan(editor)

    editor.addWem(str(wem_file(tmp_path, TRACK_SOURCE_ID)), str(TRACK_SOURCE_ID), "Music0.pck", None)

    assert not editor._workers.is_running("convert")
    assert editor.changesCount == 0


def test_the_draft_exports_as_a_mod_and_imports_back_for_editing(editor, install, tmp_path, sandbox, decoded_wems):
    from src.mods.package_manager import ModPackageManager, is_hirc_mod

    scan(editor)
    make_random_pick(editor)
    editor.addWem(str(wem_file(tmp_path)), str(NEW_WEM_ID), "Music0.pck", {"tid": INTRO_TRACK_ID, "ci": 0, "new_sub": False})
    assert wait_until(lambda: idle(editor) and editor.changesCount == 3)
    sandbox.dialog_answers["save_file"] = str(tmp_path / "export" / "Hirc Mod")
    (tmp_path / "export").mkdir()

    editor.exportMod("Hirc Mod", "Tester", "", "desc", "")

    package = tmp_path / "export" / "Hirc Mod.giar"
    assert wait_until(lambda: idle(editor) and package.exists())
    metadata = ModPackageManager(game_id="genshin").validate_mod_package(package)
    assert is_hirc_mod(metadata)
    assert metadata["version"] == "1.0.0"
    assert [(group["bnk_id"], sorted(patch["kind"] for patch in group["objects"])) for group in metadata["hirc_object_patches"]] == [
        (PLAYLIST_BANK_ID, ["playlist", "track"])
    ]
    assert metadata["replacements"]["Music0.pck"]["direct"][str(NEW_WEM_ID)]["is_add"] is True

    editor.resetAll()
    assert editor.changesCount == 0
    sandbox.dialog_answers["open_file"] = str(package)
    editor.importModForEditing()

    assert wait_until(lambda: idle(editor) and editor.changesCount == 3)
    assert editor._session.bank().track(INTRO_TRACK_ID)["clips"][0]["src"] == NEW_WEM_ID


def test_a_mod_of_the_first_editor_imports_as_edits(editor, install, tmp_path, sandbox):
    from src.mods.package_manager import ModPackageManager

    package = tmp_path / "Old Hirc Mod.giar"
    ModPackageManager(game_id="genshin").create_mod_package(package, {"name": "Old Hirc Mod", "author": "Tester", "version": "1.0.0"}, {},
                                                            hirc_playlist_patches=[{"pck_name": "Banks0.pck", "bnk_id": PLAYLIST_BANK_ID,
                                                                                    "playlist_obj_id": PLAYLIST_ID, "item_edits": RANDOM_PICK_EDITS}])
    scan(editor)
    sandbox.dialog_answers["open_file"] = str(package)

    editor.importModForEditing()

    assert wait_until(lambda: idle(editor) and editor.changesCount == 1)
    assert tree_rows(editor)[GROUP_ITEM_ID]["rs"] == 3


def test_importing_a_plain_replacement_mod_is_refused(editor, install, tmp_path, sandbox):
    sandbox.dialog_answers["open_file"] = str(write_mod_package(tmp_path / "Plain.giar", "Plain", {"Music0.pck": {TRACK_SOURCE_ID: make_wem(1)}}))
    toasts = record_signal(editor.toastRequested)
    scan(editor)

    editor.importModForEditing()

    assert toasts == [("This is an audio-replacement mod, not a HIRC edit: import it from the Browser.",)]
    assert game_lock_free()


WRITE_SLOTS = {
    "applyChanges": lambda editor, audio: editor.applyChanges(),
    "exportMod": lambda editor, audio: editor.exportMod("Mod", "Tester", "1.0.0", "", ""),
    "importModForEditing": lambda editor, audio: editor.importModForEditing(),
    "addWem": lambda editor, audio: editor.addWem(str(audio), str(NEW_WEM_ID), "Music0.pck", None),
    "replaceAudio": lambda editor, audio: editor.replaceAudio(LOOP_TRACK_ID),
}


@pytest.mark.parametrize("slot_name", sorted(WRITE_SLOTS))
def test_writes_refuse_while_another_write_holds_the_game_lock(editor, install, tmp_path, sandbox, slot_name):
    from src.settings.config_manager import get_game_hirc_draft_file

    scan(editor)
    make_random_pick(editor)
    draft_before = get_game_hirc_draft_file("genshin").read_text(encoding="utf-8")
    audio_path = wem_file(tmp_path)
    sandbox.dialog_answers["open_file"] = str(audio_path)
    sandbox.dialog_answers["save_file"] = str(tmp_path / "export" / "Mod")
    toasts = record_signal(editor.toastRequested)

    with holding_game_lock():
        WRITE_SLOTS[slot_name](editor, audio_path)
        assert [toast[0] for toast in toasts] == ["XXAR is still writing game files."]

    assert get_game_hirc_draft_file("genshin").read_text(encoding="utf-8") == draft_before
    assert list(install.persistent_root.rglob("*.pck")) == []
    assert not (tmp_path / "export").exists()
