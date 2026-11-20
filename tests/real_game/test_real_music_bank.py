import copy

import pytest

from hirc_builders import object_bodies_by_id
from real_game.real_game_helpers import FULL_RUN, GAME_IDS, audio_pcks, by_size, game_pck_index, installed_game, iter_banks, label
from src.wwise import music_bank

pytestmark = pytest.mark.real_game

SAMPLED_BANKS_PER_GAME = 25


def real_music_banks(game_dirs, limit=SAMPLED_BANKS_PER_GAME):
    # Smallest pcks first, every music bank on a full run or without a limit.
    found = 0
    for pck in by_size(pck for pck in audio_pcks(game_dirs.streaming_root) if game_pck_index(pck)["banks"]):
        for bank, bnk_bytes in iter_banks(pck):
            if not music_bank.has_music_objects(bnk_bytes):
                continue
            yield f"{label(pck, game_dirs)} bank {bank['id']}", bnk_bytes
            found += 1
            if limit and found >= limit and not FULL_RUN:
                return


@pytest.mark.parametrize("game_id", GAME_IDS)
def test_real_music_banks_read_completely_and_write_back_byte_for_byte(real_game_audio_dirs, game_id):
    # Every music object the editor can rewrite comes back identical, so an edit changes only what it edits.
    checked = 0
    for where, bnk_bytes in real_music_banks(installed_game(real_game_audio_dirs, game_id)):
        model, layouts = music_bank.parse_music_bank(bnk_bytes)
        assert model["unreadable"] == [], where
        assert music_bank.write_music_bank(bnk_bytes, model, layouts, set(layouts)) == bnk_bytes, where
        checked += 1
    if not checked:
        pytest.skip(f"no music bank in {game_id}")


@pytest.mark.parametrize("game_id", GAME_IDS)
def test_real_playlist_and_track_patches_change_only_their_objects(real_game_audio_dirs, game_id):
    for where, bnk_bytes in real_music_banks(installed_game(real_game_audio_dirs, game_id), limit=None):
        model, _ = music_bank.parse_music_bank(bnk_bytes)
        playlist = next((playlist for playlist in model["playlists"].values() if music_bank.tree_leaves(playlist["tree"])), None)
        track = next((track for track in model["tracks"].values() if track["clips"]), None)
        if playlist is None or track is None:
            continue
        tree = copy.deepcopy(playlist["tree"])
        music_bank.tree_leaves(tree)[0]["loop"] = 3
        patches = [{"kind": "playlist", "id": playlist["id"], "fields": {"tree": tree}},
                   {"kind": "track", "id": track["id"], "fields": {"vol": -7.5}}]

        new_bytes, count = music_bank.apply_object_patches(bnk_bytes, patches)

        edited, _ = music_bank.parse_music_bank(new_bytes)
        assert count == 2, where
        assert edited["playlists"][playlist["id"]]["tree"] == tree, where
        assert edited["tracks"][track["id"]]["vol"] == -7.5, where
        before, after = object_bodies_by_id(bnk_bytes), object_bodies_by_id(new_bytes)
        assert {obj_id for obj_id in before if before[obj_id] != after[obj_id]} <= {playlist["id"], track["id"]}, where
        return
    pytest.skip(f"no music bank with a playlist and a track in {game_id}")
