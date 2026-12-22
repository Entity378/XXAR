import copy
import json
import shutil
import tempfile
import uuid
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from PIL import Image

from src.games.app_config import APP_VERSION as app_version
from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.mods.applied_changes import HIRC_PATCH_KEYS, MOD_MANAGER, has_changes, hirc_patch_groups, page_changes, save_applied_mod_uuids
from src.mods.game_rebuild import apply_page_changes
from src.mods.hirc_conflicts import hirc_conflicts, preference_ranking, settled_patches
from src.mods.legacy_mods import convert_first_editor_mod
from src.mods.mod_relinker import GameAudioIndex, relink_hirc_patches, relink_metadata
from src.mods.persistent_originals import canonical_pck_key
from src.mods.replacement_keys import replacement_key
from src.settings.config_manager import (
    get_temp_dir,
    load_settings,
    resolve_mod_library_dir,
)
from src.system.atomic_files import replaced_when_written
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.hirc_music_bnk import fnv1_hash

logger = get_logger(__name__)


class InvalidModPackageError(Exception):
    pass


_AUDIO_SETTING_KEYS = (
    "loop_point_mode",
    "loop_point_manual_ms",
    "volume_enabled",
    "volume_db",
)

_HIRC_PATCH_METADATA_KEYS = (
    "hirc_patches",
    "hirc_playlist_patches",
    "hirc_object_patches",
    "hirc_node_prop_patches",
    "hirc_switch_edits",
    "hirc_bnk_edits",
)


def _escapes_mod_dir(wem_file):
    # Zip extraction drops ".." from entry names, but apply joins wem_file to the mod dir as written.
    normalized = str(wem_file).replace("\\", "/")
    return normalized.startswith("/") or ":" in normalized or ".." in normalized.split("/")


def _move_state_groups(mod_patches: dict, new_id_by_group_id: dict):
    def new_id(group_id):
        return new_id_by_group_id.get(group_id, group_id)

    for edit in mod_patches["hirc_bnk_edits"]:
        edit["register_state_groups"] = [new_id(group_id) for group_id in edit.get("register_state_groups", [])]
        for action in edit.get("event_actions", []):
            action["group_id"] = new_id(action["group_id"])
    for group in mod_patches["hirc_switch_edits"]:
        for edit in group["objects"]:
            for added in edit.get("add_groups", []):
                added["group_id"] = new_id(added["group_id"])
            for path in edit.get("set_paths", []):
                path["keys"] = [[new_id(group_id), key] for group_id, key in path["keys"]]
            for keys in edit.get("remove_paths", []):
                for pair in keys:
                    pair[0] = new_id(pair[0])
    for group in mod_patches["hirc_node_prop_patches"]:
        for patch in group["objects"]:
            fields = patch.get("fields", {})
            # The group that picks the subtrack of a Switch track.
            if "switch_params.group_id" in fields:
                fields["switch_params.group_id"] = new_id(fields["switch_params.group_id"])


def count_replacements(metadata):
    # Total replacements; handles v1.0 flat and v2.0/v3.0 per-bank layouts.
    # HIRC-only add-mods (no WEM replacements) count their track patches so they don't read as empty.
    replacements = metadata.get("replacements", {}) if isinstance(metadata, dict) else {}
    fmt = metadata.get("format_version", "1.0") if isinstance(metadata, dict) else "1.0"
    if fmt in ("2.0", "3.0"):
        total = sum(
            sum(len(files) for files in bnks.values())
            for bnks in replacements.values()
        )
    else:
        total = sum(len(files) for files in replacements.values())
    if isinstance(metadata, dict):
        total += len(metadata.get("hirc_patches", []) or [])
        total += len(metadata.get("hirc_playlist_patches", []) or [])
        total += sum(len(group.get("objects") or []) for group in metadata.get("hirc_object_patches", []) or [])
        total += sum(len(group.get("objects") or []) for group in metadata.get("hirc_node_prop_patches", []) or [])
        total += sum(len(group.get("objects") or []) for group in metadata.get("hirc_switch_edits", []) or [])
        total += sum(len(edit.get("register_state_groups") or []) + len(edit.get("event_actions") or [])
                     for edit in metadata.get("hirc_bnk_edits", []) or [])
    return total


def is_hirc_mod(metadata):
    # Used to route imports: HIRC mods edit in the HIRC Editor, plain mods edit in the Browser.
    if not isinstance(metadata, dict):
        return False
    if any(metadata.get(key) for key in _HIRC_PATCH_METADATA_KEYS):
        return True
    for pck_entries in (metadata.get("replacements") or {}).values():
        if not isinstance(pck_entries, dict):
            continue
        for value in pck_entries.values():
            if not isinstance(value, dict):
                continue
            if value.get("is_add"):
                return True
            for replacement in value.values():
                if isinstance(replacement, dict) and replacement.get("is_add"):
                    return True
    return False


def _extract_audio_settings(replacement):
    # Only non-default fields, so old mods stay absent from metadata.json.
    result = {}
    if not isinstance(replacement, dict):
        return result

    loop_point_mode = replacement.get("loop_point_mode", "disabled")
    if loop_point_mode != "disabled":
        result["loop_point_mode"] = loop_point_mode

    # The loop point keeps its microseconds; an older XXAR reads it with int() and drops them.
    manual_ms = float(replacement.get("loop_point_manual_ms", 0))
    if manual_ms > 0 and loop_point_mode == "manual":
        result["loop_point_manual_ms"] = manual_ms

    volume_enabled = replacement.get("volume_enabled", False)
    if volume_enabled:
        result["volume_enabled"] = True

    volume_db = round(float(replacement.get("volume_db", 0.0)), 1)
    if volume_db != 0.0 and volume_enabled:
        result["volume_db"] = volume_db

    return result


class ModPackageManager:
    def __init__(self, mod_library_path=None, game_id=None):
        if not game_id:
            game_id = load_settings().get("selected_game", DEFAULT_GAME_ID)
        self.game_id = game_id
        if mod_library_path:
            self.mod_library_path = Path(mod_library_path)
        else:
            self.mod_library_path = resolve_mod_library_dir(self.game_id)
        self.mods_dir = self.mod_library_path / "mods"
        self.config_path = self.mod_library_path / "mod_config.json"
        self.mod_config = {}

        self.mods_dir.mkdir(parents=True, exist_ok=True)

        self.load_config()

    def load_config(self):
        try:
            if self.config_path.exists():
                with open(self.config_path, "r", encoding="utf-8") as f:
                    self.mod_config = json.load(f)
            else:
                self.mod_config = {
                    "installed_mods": {},
                    "load_order": []
                }
        except Exception as e:
            logger.warning(f"Failed to load mod config: {e}")
            self.mod_config = {
                "installed_mods": {},
                "load_order": []
            }

    def save_config(self):
        # A file cut short reads as empty, and the next save would then drop every installed mod from the list.
        try:
            with replaced_when_written(self.config_path) as partial_config:
                partial_config.write_text(json.dumps(self.mod_config, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to save mod config: {e}")

    def _normalize_metadata_replacements(self, metadata):
        # v1.0 is already flat; v2.0+ nests per-bank and gets flattened here.
        format_version = metadata.get("format_version", "1.0")
        replacements = metadata.get("replacements", {})

        if format_version not in ("2.0", "3.0"):
            return replacements

        normalized = {}
        for pck_name, bnk_entries in replacements.items():
            normalized[pck_name] = {}
            for bnk_key, files in bnk_entries.items():
                if bnk_key == "direct":
                    bnk_id = None
                else:
                    try:
                        bnk_id = int(bnk_key.replace(".bnk", ""))
                    except ValueError:
                        bnk_id = None
                for file_id, replacement in files.items():
                    # Compound key needed because the same WEM ID can appear in multiple banks.
                    key = replacement_key(bnk_id, file_id)
                    entry = {
                        "wem_file": replacement.get("wem_file", ""),
                        "sound_name": replacement.get("sound_name", ""),
                        "lang_id": replacement.get("lang_id", 0),
                        "bnk_id": bnk_id,
                        "file_type": replacement.get("file_type", "wem"),
                        "file_id": file_id,
                    }
                    for audio_key in _AUDIO_SETTING_KEYS:
                        if audio_key in replacement:
                            entry[audio_key] = replacement[audio_key]
                    if replacement.get("is_add"):
                        entry["is_add"] = True
                    normalized[pck_name][key] = entry
        return normalized

    def validate_mod_package(self, mod_path):
        mod_path = Path(mod_path)

        if not mod_path.exists():
            raise InvalidModPackageError(localized("File not found: %1", mod_path))

        if not zipfile.is_zipfile(mod_path):
            raise InvalidModPackageError(localized("Not a valid ZIP file: %1", mod_path))

        try:
            with zipfile.ZipFile(mod_path, "r") as zip_file:
                if "metadata.json" not in zip_file.namelist():
                    raise InvalidModPackageError(localized("Missing metadata.json at root of archive"))

                metadata_content = zip_file.read("metadata.json").decode("utf-8")
                metadata = json.loads(metadata_content)

                required_fields = ["name", "author", "version"]
                for field in required_fields:
                    if field not in metadata:
                        raise InvalidModPackageError(localized("Missing required field in metadata: %1", field))

                if "replacements" not in metadata and not any(metadata.get(key) for key in _HIRC_PATCH_METADATA_KEYS):
                    raise InvalidModPackageError(
                        localized("Mod has neither 'replacements' nor 'hirc_patches'")
                    )

                if "format_version" not in metadata:
                    metadata["format_version"] = "1.0"

                file_list = zip_file.namelist()
                format_version = metadata.get("format_version", "1.0")
                replacements = metadata.get("replacements", {}) or {}

                if format_version in ("2.0", "3.0"):
                    for pck_name, bnk_entries in replacements.items():
                        for bnk_key, files in bnk_entries.items():
                            for file_id, replacement in files.items():
                                wem_file = replacement.get("wem_file", "")
                                if wem_file and _escapes_mod_dir(wem_file):
                                    raise InvalidModPackageError(
                                        localized("Referenced WEM file points outside the mod: %1", wem_file)
                                    )
                                if wem_file and wem_file not in file_list:
                                    raise InvalidModPackageError(
                                        localized("Referenced WEM file not found in archive: %1", wem_file)
                                    )
                else:
                    for pck_name, files in replacements.items():
                        for file_id, replacement in files.items():
                            wem_file = replacement.get("wem_file", "")
                            if wem_file and _escapes_mod_dir(wem_file):
                                raise InvalidModPackageError(
                                    localized("Referenced WEM file points outside the mod: %1", wem_file)
                                )
                            if wem_file and wem_file not in file_list:
                                raise InvalidModPackageError(
                                    localized("Referenced WEM file not found in archive: %1", wem_file)
                                )

                return metadata

        except zipfile.BadZipFile:
            raise InvalidModPackageError(localized("Corrupted ZIP file"))
        except json.JSONDecodeError as e:
            raise InvalidModPackageError(localized("Invalid JSON in metadata.json: %1", e))

    def _compare_versions(self, version1, version2):
        try:
            v1_parts = [int(x) for x in str(version1).split(".")]
            v2_parts = [int(x) for x in str(version2).split(".")]

            max_len = max(len(v1_parts), len(v2_parts))
            v1_parts += [0] * (max_len - len(v1_parts))
            v2_parts += [0] * (max_len - len(v2_parts))

            for p1, p2 in zip(v1_parts, v2_parts):
                if p1 > p2:
                    return 1
                elif p1 < p2:
                    return -1

            return 0
        except (ValueError, AttributeError):
            return 0

    def install_mod(self, mod_path, game_audio_dir=None):
        metadata = self.validate_mod_package(mod_path)

        mod_name = metadata.get("name", "")
        new_version = metadata.get("version", "1.0.0")
        existing_uuid = None
        replaced = False

        for uuid_key, mod_info in self.mod_config.get("installed_mods", {}).items():
            existing_metadata = mod_info.get("metadata", {})
            if existing_metadata.get("name", "") == mod_name:
                existing_version = existing_metadata.get("version", "1.0.0")

                version_cmp = self._compare_versions(new_version, existing_version)

                if version_cmp > 0:
                    logger.info(f"Found existing mod '{mod_name}' v{existing_version}, replacing with v{new_version}")
                    existing_uuid = uuid_key
                    replaced = True
                    break
                elif version_cmp == 0:
                    logger.info(f"Found existing mod '{mod_name}' v{existing_version}, replacing with same version")
                    existing_uuid = uuid_key
                    replaced = True
                    break
                else:
                    logger.warning(f"Existing mod '{mod_name}' v{existing_version} is newer than v{new_version}, skipping installation")
                    return None

        if existing_uuid:
            self.remove_mod(existing_uuid)

        mod_uuid = str(uuid.uuid4())

        mod_dir = self.mods_dir / mod_uuid
        mod_dir.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(mod_path, "r") as zip_file:
                zip_file.extractall(mod_dir)
        except Exception as e:
            if mod_dir.exists():
                shutil.rmtree(mod_dir)
            raise InvalidModPackageError(localized("Failed to extract mod package: %1", e))

        self.mod_config["installed_mods"][mod_uuid] = {
            "enabled": False,
            "priority": len(self.mod_config["load_order"]),
            "install_date": datetime.now().isoformat(),
            "metadata": metadata
        }

        self.mod_config["load_order"].append(mod_uuid)

        self.migrate_mod(mod_uuid, metadata, game_audio_dir)
        self.save_config()

        return {
            "uuid": mod_uuid,
            "replaced": replaced,
            "mod_name": mod_name,
            "version": new_version,
        }

    def migrate_mod(self, mod_uuid, metadata, game_audio_dir, game=None, index=None):
        if not game_audio_dir or not Path(game_audio_dir).exists():
            return 0
        game = game or get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        index = index or GameAudioIndex(game_audio_dir, game)
        try:
            relinked = relink_metadata(metadata, game_audio_dir, game, index=index).get("relinked", 0)
            relinked += relink_hirc_patches(hirc_patch_groups(metadata), game_audio_dir, game, index=index)
        except Exception as e:
            logger.error(f"Relink failed for {mod_uuid}: {e}")
            relinked = 0
        converted = convert_first_editor_mod(metadata, game_audio_dir, game)

        if relinked or converted:
            try:
                with open(self.mods_dir / mod_uuid / "metadata.json", "w", encoding="utf-8") as f:
                    json.dump(metadata, f, indent=2)
                if relinked:
                    logger.info(f"Migrated {relinked} target(s) in '{metadata.get('name', mod_uuid)}' to the current game version")
                if converted:
                    logger.info(f"Brought {converted} patch(es) and added WEM(s) of the first music editor in '{metadata.get('name', mod_uuid)}' to today's format")
            except Exception as e:
                logger.error(f"Failed to rewrite metadata.json for {mod_uuid}: {e}")
        return relinked + converted

    def migrate_installed_mods(self, game_audio_dir: Path, game=None):
        # Migrate every installed mod (shared index), saving mod_config once if anything changed.
        if not game_audio_dir or not game_audio_dir.exists():
            return
        installed = self.mod_config.get("installed_mods", {})
        if not installed:
            return
        game = game or get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        index = GameAudioIndex(game_audio_dir, game)
        migrated = 0
        for mod_uuid, mod_info in installed.items():
            metadata = mod_info.get("metadata")
            if metadata:
                migrated += self.migrate_mod(mod_uuid, metadata, game_audio_dir, game, index)
        if migrated:
            self.save_config()

    def get_installed_mods(self):
        mods = []

        for index, mod_uuid in enumerate(self.mod_config.get("load_order", [])):
            if mod_uuid not in self.mod_config["installed_mods"]:
                continue

            mod_info = self.mod_config["installed_mods"][mod_uuid]
            mod_dir = self.mods_dir / mod_uuid

            if not mod_dir.exists():
                continue

            thumbnail_path = None
            if "thumbnail" in mod_info["metadata"]:
                thumb_file = mod_dir / mod_info["metadata"]["thumbnail"]
                if thumb_file.exists():
                    thumbnail_path = thumb_file

            mods.append({
                "uuid": mod_uuid,
                "enabled": mod_info.get("enabled", False),
                "priority": index,
                "metadata": mod_info["metadata"],
                "install_date": mod_info.get("install_date", ""),
                "thumbnail_path": thumbnail_path
            })

        return mods

    def set_mod_enabled(self, mod_uuid, enabled):
        if mod_uuid in self.mod_config["installed_mods"]:
            self.mod_config["installed_mods"][mod_uuid]["enabled"] = enabled
            self.save_config()

    def set_all_mods_enabled(self, enabled):
        for mod_uuid in self.mod_config.get("installed_mods", {}):
            self.mod_config["installed_mods"][mod_uuid]["enabled"] = enabled
        self.save_config()

    def remove_mod(self, mod_uuid):
        if mod_uuid in self.mod_config["installed_mods"]:
            del self.mod_config["installed_mods"][mod_uuid]

        if mod_uuid in self.mod_config["load_order"]:
            self.mod_config["load_order"].remove(mod_uuid)

        mod_dir = self.mods_dir / mod_uuid
        if mod_dir.exists():
            shutil.rmtree(mod_dir)

        self.save_config()

    def update_load_order(self, ordered_uuids):
        for mod_uuid in ordered_uuids:
            if mod_uuid not in self.mod_config["installed_mods"]:
                raise ValueError(f"Unknown mod UUID: {mod_uuid}")

        self.mod_config["load_order"] = ordered_uuids

        for index, mod_uuid in enumerate(ordered_uuids):
            self.mod_config["installed_mods"][mod_uuid]["priority"] = index

        self.save_config()

    def resolve_conflicts(self, game_audio_dir, preferences=None):
        preferences = preferences or {}
        resolved = {}
        bucket_by_canonical_key = {}
        canonical_keys = {}
        conflicts_tracker = defaultdict(lambda: defaultdict(list))

        def canonical_key(pck_name, entries=None):
            # Mods spell one pck in several ways (relative to Full/ before 1.1.5, by its file alone), so each spelling goes to the file it names, as in the rebuild.
            # A spelling resolves once, so a preference finds the bucket its mods went to.
            if pck_name not in canonical_keys:
                canonical_keys[pck_name] = canonical_pck_key(Path(game_audio_dir), pck_name, entries)
            return canonical_keys[pck_name]

        all_replacements = defaultdict(lambda: defaultdict(dict))

        orphaned = [uuid for uuid in list(self.mod_config.get("load_order", []))
                    if uuid in self.mod_config["installed_mods"]
                    and not (self.mods_dir / uuid).exists()]
        for mod_uuid in orphaned:
            mod_name = self.mod_config["installed_mods"][mod_uuid].get("metadata", {}).get("name", mod_uuid)
            logger.warning(f"Mod directory missing for '{mod_name}' ({mod_uuid}), removing from config...")
            del self.mod_config["installed_mods"][mod_uuid]
            if mod_uuid in self.mod_config["load_order"]:
                self.mod_config["load_order"].remove(mod_uuid)
        if orphaned:
            self.save_config()

        for mod_uuid in self.mod_config.get("load_order", []):
            if mod_uuid not in self.mod_config["installed_mods"]:
                continue

            mod_info = self.mod_config["installed_mods"][mod_uuid]

            if not mod_info.get("enabled", False):
                continue

            metadata = mod_info["metadata"]
            mod_name = metadata.get("name", "Unknown")

            mod_dir = self.mods_dir / mod_uuid

            normalized_replacements = self._normalize_metadata_replacements(metadata)
            for raw_pck_name, files in normalized_replacements.items():
                # The first spelling seen names the bucket, so mods sharing one key format keep it as written.
                pck_name = bucket_by_canonical_key.setdefault(canonical_key(raw_pck_name, files), raw_pck_name)
                if pck_name not in resolved:
                    resolved[pck_name] = {}

                for file_id, replacement in files.items():
                    wem_file = replacement.get("wem_file", "")
                    if wem_file and _escapes_mod_dir(wem_file):
                        logger.warning(f"Skipping {wem_file} in '{mod_name}': it points outside the mod folder")
                        continue
                    wem_path = mod_dir / wem_file if wem_file else None

                    bnk_id = replacement.get("bnk_id")
                    actual_wem_id = replacement.get("file_id") or file_id
                    # Compound key so v1.0 and v2.0 mods targeting the same sound collide correctly.
                    conflict_key = replacement_key(bnk_id, actual_wem_id)

                    entry = {
                        "wem_path": str(wem_path) if wem_path else "",
                        "mod_uuid": mod_uuid,
                        "mod_name": mod_name,
                        "lang_id": replacement.get("lang_id", 0),
                        "bnk_id": bnk_id,
                        "file_type": replacement.get("file_type", "wem"),
                        "sound_name": replacement.get("sound_name", ""),
                        "file_id": actual_wem_id,
                        "conflicts_with": []
                    }
                    for key in _AUDIO_SETTING_KEYS:
                        if key in replacement:
                            entry[key] = replacement[key]
                    if replacement.get("is_add"):
                        entry["is_add"] = True

                    all_replacements[pck_name][conflict_key][mod_name] = entry

                    if conflict_key in resolved[pck_name]:
                        prev_uuid = resolved[pck_name][conflict_key]["mod_uuid"]
                        if prev_uuid != mod_uuid:
                            conflicts_tracker[pck_name][conflict_key].append(prev_uuid)

                    resolved[pck_name][conflict_key] = entry

        for pref_key, preference in preferences.items():
            pck_name, _, file_id = pref_key.partition(":")
            pck_name = bucket_by_canonical_key.get(canonical_key(pck_name), pck_name)
            replacement_by_mod = all_replacements.get(pck_name, {}).get(file_id, {})
            for mod_name in preference_ranking(preference):
                # The first mod of the saved order that still replaces the file wins it.
                if mod_name in replacement_by_mod:
                    resolved[pck_name][file_id] = replacement_by_mod[mod_name]
                    logger.info(f"Applied preference: {pref_key} -> {mod_name}")
                    break

        for pck_name, files in conflicts_tracker.items():
            for file_id, conflicting_uuids in files.items():
                if file_id in resolved.get(pck_name, {}):
                    resolved[pck_name][file_id]["conflicts_with"] = conflicting_uuids

        return resolved

    def get_conflicts_summary(self, game_audio_dir, persistent_audio_dir):
        resolved = self.resolve_conflicts(game_audio_dir)

        total_replacements = sum(len(files) for files in resolved.values())
        affected_pcks = list(resolved.keys())
        conflicts = []

        for pck_name, files in resolved.items():
            for file_id, replacement in files.items():
                if replacement.get("conflicts_with"):
                    loser_names = []
                    for loser_uuid in replacement["conflicts_with"]:
                        if loser_uuid in self.mod_config["installed_mods"]:
                            loser_name = self.mod_config["installed_mods"][loser_uuid]["metadata"].get("name", "Unknown")
                            loser_names.append(loser_name)

                    # The last loaded comes first, as the Apply picks without a saved choice.
                    conflicts.append({
                        "kind": "file",
                        "pcks": [pck_name],
                        "file_id": file_id,
                        "sound_name": replacement.get("sound_name", f"File {file_id}"),
                        "reasons": [],
                        "ranking": [replacement["mod_name"], *reversed(loser_names)],
                        "preference_key": f"{pck_name}:{file_id}",
                    })

        mods_patches = self._mods_hirc_patches()
        conflicts += hirc_conflicts(mods_patches, game_audio_dir, persistent_audio_dir)

        return {
            "total_replacements": total_replacements,
            "affected_pcks": affected_pcks,
            "conflicts": conflicts
        }

    def get_mod_conflicts_summary(self, game_audio_dir, persistent_audio_dir):
        # A card per set of mods in conflict, so three mods that change one file, switch, playlist or trigger are put in order together.
        summary = self.get_conflicts_summary(game_audio_dir, persistent_audio_dir)
        if not summary["conflicts"]:
            return summary

        card_by_mods = {}
        for conflict in summary["conflicts"]:
            mod_names = sorted(conflict["ranking"])
            card_key = tuple(mod_names)
            if card_key not in card_by_mods:
                card_by_mods[card_key] = {"mods": mod_names, "ranking": conflict["ranking"], "counts": {}, "preference_keys": []}
            card = card_by_mods[card_key]
            kind = conflict["kind"]
            card["counts"][kind] = card["counts"].get(kind, 0) + 1
            card["preference_keys"].append(conflict["preference_key"])
        return dict(summary, mod_conflicts=list(card_by_mods.values()))

    def _mods_hirc_patches(self) -> list:
        # The name and the HIRC patches of each enabled mod, in load order.
        mods_patches = []
        registered_group_ids = set()
        for mod_uuid in self.mod_config.get("load_order", []):
            mod_info = self.mod_config.get("installed_mods", {}).get(mod_uuid)
            if not mod_info or not mod_info.get("enabled", False):
                continue
            metadata = mod_info.get("metadata", {})
            mod_name = metadata.get("name", "Unknown")
            mod_patches = {key: copy.deepcopy(metadata.get(key) or []) for key in HIRC_PATCH_KEYS}
            own_group_ids = set()
            for edit in mod_patches["hirc_bnk_edits"]:
                own_group_ids.update(edit.get("register_state_groups", []))
            # A state group an earlier mod registers too takes an id of its own here, or each of the two would move the other's music.
            # The id comes from the group and the mod, so every Apply gives the same one.
            new_id_by_group_id = {}
            for group_id in own_group_ids & registered_group_ids:
                new_id_by_group_id[group_id] = fnv1_hash(f"XXAR_StateGroup_{group_id}_{mod_uuid}")
            if new_id_by_group_id:
                logger.info(f"'{mod_name}' registers state groups an earlier mod has, moved to ids of its own: {new_id_by_group_id}")
                _move_state_groups(mod_patches, new_id_by_group_id)
            registered_group_ids |= own_group_ids
            mods_patches.append((mod_name, mod_patches))
        return mods_patches

    def apply_mods(self, game_audio_dir, persistent_audio_dir, progress_callback=None, conflict_preferences=None):
        game_audio_dir = Path(game_audio_dir)
        game = get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        # Installed mods move to the current game version first, so an update that moved sounds to other pcks does not break them.
        self.migrate_installed_mods(game_audio_dir, game)
        if progress_callback:
            progress_callback(localized("Resolving mod conflicts..."), 0, 1)
        replacements = self.resolve_conflicts(game_audio_dir, preferences=conflict_preferences)
        mods_patches = self._mods_hirc_patches()
        hirc_patches = settled_patches(mods_patches, game_audio_dir, persistent_audio_dir, conflict_preferences or {})
        mod_changes = page_changes(replacements=replacements, **hirc_patches)
        if not has_changes(mod_changes) and progress_callback:
            progress_callback(localized("No mods enabled - cleaning up..."), 0, 1)
        summary = apply_page_changes(game.id, MOD_MANAGER, mod_changes, game_audio_dir, persistent_audio_dir, progress_callback)
        enabled_uuids = [mod["uuid"] for mod in self.get_installed_mods() if mod["enabled"]]
        # Saved only once the rebuild is done, so after a failed Apply the page still asks for one.
        save_applied_mod_uuids(game.id, enabled_uuids)
        return summary

    def create_mod_package(self, output_path, metadata, current_replacements, thumbnail_path=None, hirc_patches=None, hirc_playlist_patches=None,
                           hirc_object_patches=None, hirc_node_prop_patches=None, hirc_switch_edits=None, hirc_bnk_edits=None, hirc_editor_draft=None):
        output_path = Path(output_path)

        temp_dir = Path(tempfile.mkdtemp(prefix="mod_export_", dir=str(get_temp_dir())))

        try:
            wem_dir = temp_dir / "wem_files"
            wem_dir.mkdir(parents=True, exist_ok=True)

            replacements_data = {}

            for pck_name, files in current_replacements.items():
                replacements_data[pck_name] = {}

                for key, replacement in files.items():
                    wem_path = Path(replacement["wem_path"])

                    if not wem_path.exists():
                        logger.warning(f"WEM file not found: {wem_path}, skipping...")
                        continue

                    # The key may be "bnk_id|wem_id" or plain "wem_id".
                    actual_file_id = str(key).split("|")[1] if "|" in str(key) else str(key)

                    bnk_id = replacement.get("bnk_id")
                    if bnk_id is not None:
                        bnk_key = f"{bnk_id}.bnk"
                        sub_dir = wem_dir / str(bnk_id)
                        wem_relative = f"wem_files/{bnk_id}/{actual_file_id}.wem"
                    else:
                        bnk_key = "direct"
                        sub_dir = wem_dir / "direct"
                        wem_relative = f"wem_files/direct/{actual_file_id}.wem"

                    sub_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(wem_path, sub_dir / f"{actual_file_id}.wem")

                    if bnk_key not in replacements_data[pck_name]:
                        replacements_data[pck_name][bnk_key] = {}

                    entry = {
                        "wem_file": wem_relative,
                        "sound_name": replacement.get("sound_name", ""),
                        "lang_id": replacement.get("lang_id", 0),
                        "file_type": replacement.get("file_type", "wem")
                    }
                    entry.update(_extract_audio_settings(replacement))
                    if replacement.get("is_add"):
                        entry["is_add"] = True
                    replacements_data[pck_name][bnk_key][actual_file_id] = entry

            thumbnail_filename = None
            if thumbnail_path and Path(thumbnail_path).exists():
                try:
                    img = Image.open(thumbnail_path)
                    thumbnail_filename = "thumbnail.png"
                    img.save(temp_dir / thumbnail_filename, "PNG")
                except Exception as e:
                    logger.warning(f"Failed to process thumbnail: {e}")

            metadata_content = {
                "format_version": "3.0",
                "name": metadata["name"],
                "author": metadata["author"],
                "version": metadata.get("version", "1.0.0"),
                "description": metadata.get("description", ""),
                "created_date": datetime.now().isoformat(),
                "replacements": replacements_data,
                "app_version": app_version
            }

            # These keys are additive, so older builds ignore them.
            if hirc_patches:
                metadata_content["hirc_patches"] = hirc_patches
            if hirc_playlist_patches:
                metadata_content["hirc_playlist_patches"] = hirc_playlist_patches
            if hirc_object_patches:
                metadata_content["hirc_object_patches"] = hirc_object_patches
            if hirc_node_prop_patches:
                metadata_content["hirc_node_prop_patches"] = hirc_node_prop_patches
            if hirc_switch_edits:
                metadata_content["hirc_switch_edits"] = hirc_switch_edits
            if hirc_bnk_edits:
                metadata_content["hirc_bnk_edits"] = hirc_bnk_edits
            # The music editor's own draft, which its Import for Editing reads back as it was; the apply never uses it.
            if hirc_editor_draft:
                metadata_content["hirc_editor_draft"] = hirc_editor_draft

            if thumbnail_filename:
                metadata_content["thumbnail"] = thumbnail_filename

            with open(temp_dir / "metadata.json", "w", encoding="utf-8") as f:
                json.dump(metadata_content, f, indent=2)

            with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
                for file_path in temp_dir.rglob("*"):
                    if file_path.is_file():
                        arcname = file_path.relative_to(temp_dir)
                        zip_file.write(file_path, arcname)

            return output_path

        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
