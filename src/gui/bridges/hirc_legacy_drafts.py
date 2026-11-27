# The first editor kept patches per track and playlist, which become object patches the way an installed mod's do.

import json

from src.games.game_registry import get_game
from src.gui.bridges.hirc_editor_model import added_source
from src.mods.legacy_mods import first_editor_object_patches
from src.settings.config_manager import get_game_audio_dirs, get_game_hirc_draft_file
from src.system.atomic_files import replaced_when_written
from src.system.logger import get_logger
from src.wwise.music_bank import patch_source_ids

logger = get_logger(__name__)


def mod_draft_state(metadata: dict, summary_by_key: dict, added_sources: dict, streaming_root, game) -> dict:
    # A mod from this editor carries its draft as it was; an older one has only the patches the apply takes.
    if metadata.get("hirc_editor_draft"):
        return metadata["hirc_editor_draft"]
    first_editor_groups, _, _ = first_editor_object_patches(metadata.get("hirc_patches") or [], metadata.get("hirc_playlist_patches") or [], streaming_root, game)
    return imported_draft_state(summary_by_key, (metadata.get("hirc_object_patches") or []) + first_editor_groups, added_sources)


def upgrade_first_editor_draft(game_id: str, summary_by_key: dict):
    # A draft file of the first editor holds its patches and added WEMs instead of banks.
    # Once a scan knows the banks it is saved in today's layout, so the editor only ever reads that one.
    draft_file = get_game_hirc_draft_file(game_id)
    streaming_root, _ = get_game_audio_dirs(game_id)
    if not draft_file.exists() or streaming_root is None or not streaming_root.exists():
        return
    try:
        state = json.loads(draft_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not state or "banks" in state:
        return
    added = {int(media_add["wem_id"]): added_source(media_add.get("source_name") or f"{media_add['wem_id']}.wem", 0.0, media_add.get("pck_name", ""))
             for media_add in state.get("media_adds") or []}
    groups, _, _ = first_editor_object_patches(state.get("track_patches") or [], state.get("playlist_patches") or [], streaming_root, get_game(game_id))
    with replaced_when_written(draft_file) as partial_file:
        partial_file.write_text(json.dumps(imported_draft_state(summary_by_key, groups, added), indent=1), encoding="utf-8")
    logger.info(f"[HIRC Editor] Saved the first editor's draft of {game_id} in today's layout")


def imported_draft_state(summary_by_key: dict, object_patch_groups: list, added_sources: dict) -> dict:
    banks = [{"pck": group.get("pck_name") or "", "bnk": int(group["bnk_id"]), "patches": group.get("objects") or [], "added": []}
             for group in object_patch_groups]
    first_summary = next(iter(summary_by_key.values()), None)
    if not banks and added_sources and first_summary is not None:
        banks.append({"pck": first_summary["pck"], "bnk": first_summary["bnk"], "patches": [], "added": []})
    for wem_id, source in added_sources.items():
        home = next((bank for bank in banks if wem_id in patch_source_ids(bank["patches"])), banks[0] if banks else None)
        if home is not None:
            home["added"].append(dict(source, id=wem_id))
    return {"banks": banks}
