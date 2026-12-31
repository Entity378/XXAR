# Drafts of older versions become today's in the scan's worker, so the editor only ever reads that layout.

import json
from pathlib import Path

from src.games.game_registry import get_game
from src.gui.bridges.hirc_editor_model import draft_state_of
from src.mods.legacy_mods import current_switch_edit, first_editor_object_patches
from src.settings.config_manager import get_game_audio_dirs, get_game_hirc_draft_file
from src.system.atomic_files import replaced_when_written
from src.system.logger import get_logger

logger = get_logger(__name__)


def upgrade_legacy_draft(game_id: str, summary_by_key: dict):
    draft_file = get_game_hirc_draft_file(game_id)
    streaming_root, _ = get_game_audio_dirs(game_id)
    if not draft_file.exists() or streaming_root is None or not streaming_root.exists():
        return
    try:
        state = json.loads(draft_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not state:
        return
    if "bnks" in state:
        # Up to 1.2.4 a switch edit had its fields under a name of its own.
        old_patches = []
        for bnk in state["bnks"]:
            old_patches += [patch for patch in bnk.get("patches") or [] if "edits" in patch]
        if not old_patches:
            return
        for patch in old_patches:
            patch["fields"] = current_switch_edit(patch.pop("edits"))
    else:
        # The first editor kept its patches per track and playlist and its added WEMs instead of banks, so a scan has to know the banks.
        replacements = {}
        for media_add in state.get("media_adds") or []:
            name = Path(media_add.get("source_name") or str(media_add["wem_id"])).stem
            added_wems = replacements.setdefault(media_add.get("pck_name", ""), {})
            added_wems[str(media_add["wem_id"])] = {"new": True, "name": name}
        track_patches = state.get("track_patches") or []
        playlist_patches = state.get("playlist_patches") or []
        patches, _ = first_editor_object_patches(track_patches, playlist_patches, streaming_root, get_game(game_id))
        state = draft_state_of({"replacements": replacements, "hirc": patches, "names": {}}, summary_by_key)
    with replaced_when_written(draft_file) as partial_file:
        partial_file.write_text(json.dumps(state, indent=1), encoding="utf-8")
    logger.info(f"Saved the draft an older XXAR left of {game_id} in today's layout")
