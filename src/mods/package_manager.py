import copy
import json
import os
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image

from src.games.app_config import APP_VERSION as app_version
from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.mods.applied_changes import MOD_MANAGER, has_changes, page_changes, save_applied_mod_uuids
from src.mods.game_rebuild import apply_page_changes
from src.mods.hirc_conflicts import hirc_conflicts, move_state_groups, own_state_group_ids, ranked_by_preference, settled_patches
from src.mods.legacy_mods import convert_first_editor_mod, legacy_mod_metadata, upgrade_installed_mods
from src.mods.mod_metadata import read_mod_metadata, split_replacement_key, write_mod_metadata
from src.mods.mod_relinker import GameAudioIndex, relink_hirc_patches, relink_replacements
from src.mods.patch_target_resolver import build_duplicate_index, sound_key, streamed_wem_pcks
from src.mods.persistent_originals import canonical_pck_key
from src.settings.config_manager import (
    get_temp_dir,
    load_settings,
    resolve_mod_library_dir,
)
from src.system.atomic_files import replaced_when_written, when_free
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.hirc_music_bnk import fnv1_hash

logger = get_logger(__name__)


class InvalidModPackageError(Exception):
    pass


def _escapes_mod_dir(wem_file):
    # Zip extraction drops ".." from entry names, but apply joins wem_file to the mod dir as written.
    normalized = str(wem_file).replace("\\", "/")
    return normalized.startswith("/") or ":" in normalized or ".." in normalized.split("/")


def count_replacements(metadata):
    # A mod of music alone counts its patches, so it doesn't read as empty.
    return sum(len(files) for files in metadata["replacements"].values()) + len(metadata["hirc"])


def is_hirc_mod(metadata):
    # Used to route imports: HIRC mods edit in the HIRC Editor, plain mods edit in the Browser.
    if metadata["hirc"]:
        return True
    for files in metadata["replacements"].values():
        if any(replacement.get("new") for replacement in files.values()):
            return True
    return False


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

        self.load_config()

    def load_config(self):
        try:
            self.mods_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            logger.error(f"The mods directory cannot be reached: {e}")
        self.library_found = os.path.isdir(self.mods_dir)

        try:
            if os.path.isfile(self.config_path):
                self.mod_config = json.loads(when_free(self.config_path.read_text, encoding="utf-8"))
            else:
                self.mod_config = {
                    "installed_mods": {},
                    "load_order": []
                }
        except ValueError as e:
            logger.warning(f"Failed to load mod config: {e}")
            self.mod_config = {
                "installed_mods": {},
                "load_order": []
            }
        if upgrade_installed_mods(self.mod_config):
            self.save_config()

    def save_config(self):
        # A file cut short reads as empty, and the next save would then drop every installed mod from the list.
        try:
            with replaced_when_written(self.config_path) as partial_config:
                partial_config.write_text(json.dumps(self.mod_config, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to save mod config: {e}")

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

                metadata = json.loads(zip_file.read("metadata.json").decode("utf-8"))

                required_fields = ["name", "author", "version"]
                for field in required_fields:
                    if field not in metadata:
                        raise InvalidModPackageError(localized("Missing required field in metadata: %1", field))

                if "changes" in metadata:
                    metadata = read_mod_metadata(metadata)
                else:
                    metadata = legacy_mod_metadata(metadata)
                if metadata is None:
                    raise InvalidModPackageError(
                        localized("Mod has neither 'replacements' nor 'hirc_patches'")
                    )

                file_list = zip_file.namelist()
                for files in metadata["replacements"].values():
                    for replacement in files.values():
                        wem_file = replacement.get("file", "")
                        if _escapes_mod_dir(wem_file):
                            raise InvalidModPackageError(
                                localized("Referenced WEM file points outside the mod: %1", wem_file)
                            )
                        if wem_file not in file_list:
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
        author = metadata.get("author", "")
        name_with_author = f"{mod_name} ({author})"
        for mod_info in self.mod_config.get("installed_mods", {}).values():
            existing_metadata = mod_info.get("metadata", {})
            existing_name = existing_metadata.get("name", "")
            taken_by_another_author = existing_name == mod_name and existing_metadata.get("author", "") != author
            if taken_by_another_author or existing_name == name_with_author:
                mod_name = name_with_author
                break
        metadata["name"] = mod_name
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

        self.migrate_mod(mod_uuid, metadata, game_audio_dir)

        if existing_uuid:
            self.remove_mod(existing_uuid)

        self.mod_config["installed_mods"][mod_uuid] = {
            "enabled": False,
            "priority": len(self.mod_config["load_order"]),
            "install_date": datetime.now().isoformat(),
            "metadata": metadata
        }

        self.mod_config["load_order"].append(mod_uuid)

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
            relinked = relink_replacements(metadata["replacements"], game_audio_dir, game, index=index)["relinked"]
            relinked += relink_hirc_patches(metadata["hirc"], game_audio_dir, game, index=index)
        except Exception as e:
            logger.error(f"Relink failed for {mod_uuid}: {e}")
            relinked = 0
        converted = convert_first_editor_mod(metadata, game_audio_dir, game)

        if relinked:
            logger.info(f"Migrated {relinked} target(s) in '{metadata.get('name', mod_uuid)}' to the current game version")
        if converted:
            logger.info(f"Brought {converted} patch(es) and added WEM(s) of the first music editor in '{metadata.get('name', mod_uuid)}' to today's format")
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
            if mod_info["metadata"].get("thumbnail"):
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

        self.save_config()

        mod_dir = self.mods_dir / mod_uuid
        shutil.rmtree(mod_dir, ignore_errors=True)
        if mod_dir.exists():
            logger.warning(f"Files of the removed mod are in use and stay in {mod_dir}")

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
        copies_by_sound = {}
        game = get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        streamed_index = streamed_wem_pcks(Path(game_audio_dir), game)
        duplicate_index = build_duplicate_index(Path(game_audio_dir), game)

        def canonical_key(pck_name, entries=None):
            # Mods spell one pck in several ways (relative to Full/ before 1.1.5, by its file alone), so each spelling goes to the file it names, as in the rebuild.
            if pck_name not in canonical_keys:
                canonical_keys[pck_name] = canonical_pck_key(Path(game_audio_dir), pck_name, entries)
            return canonical_keys[pck_name]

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

            for raw_pck_name, files in metadata["replacements"].items():
                canonical_name = canonical_key(raw_pck_name, files)
                # The first spelling seen names the bucket, so mods sharing one key format keep it as written.
                pck_name = bucket_by_canonical_key.setdefault(canonical_name, raw_pck_name)
                if pck_name not in resolved:
                    resolved[pck_name] = {}

                for key, replacement in files.items():
                    wem_file = replacement["file"]
                    if _escapes_mod_dir(wem_file):
                        logger.warning(f"Skipping {wem_file} in '{mod_name}': it points outside the mod folder")
                        continue
                    entry = dict(replacement, file=str(mod_dir / wem_file), mod_uuid=mod_uuid)
                    sound = sound_key(canonical_name, key, streamed_index, duplicate_index)
                    copies_by_mod = copies_by_sound.setdefault(sound, {})
                    copies_by_mod.setdefault(mod_name, []).append((pck_name, key, entry))

        conflicts = []
        for copies_by_mod in copies_by_sound.values():
            # The last loaded comes first, as the Apply picks without a saved choice.
            mod_names = list(reversed(copies_by_mod))
            first_pck_name, first_key, first_entry = copies_by_mod[mod_names[0]][0]
            preference_key = f"{first_pck_name}:{first_key}"
            ranking = ranked_by_preference(mod_names, preferences.get(preference_key))
            for pck_name, conflict_key, entry in copies_by_mod[ranking[0]]:
                resolved[pck_name][conflict_key] = entry
            if len(ranking) > 1:
                conflicts.append({
                    "kind": "file",
                    "pcks": [first_pck_name],
                    "file_id": first_key,
                    "sound_name": first_entry.get("name", ""),
                    "reasons": [],
                    "ranking": ranking,
                    "preference_key": preference_key,
                })

        return resolved, conflicts

    def get_conflicts_summary(self, game_audio_dir, persistent_audio_dir):
        resolved, conflicts = self.resolve_conflicts(game_audio_dir)

        total_replacements = sum(len(files) for files in resolved.values())
        affected_pcks = list(resolved.keys())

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
            mod_patches = copy.deepcopy(metadata["hirc"])
            for patch in mod_patches:
                patch["mod_uuid"] = mod_uuid
            own_group_ids = own_state_group_ids(mod_patches)
            # A state group an earlier mod registers too takes an id of its own here, or each of the two would move the other's music.
            # The id comes from the group and the mod, so every Apply gives the same one.
            new_id_by_group_id = {}
            for group_id in own_group_ids & registered_group_ids:
                new_id_by_group_id[group_id] = fnv1_hash(f"XXAR_StateGroup_{group_id}_{mod_uuid}")
            if new_id_by_group_id:
                logger.info(f"'{mod_name}' registers state groups an earlier mod has, moved to ids of its own: {new_id_by_group_id}")
                move_state_groups(mod_patches, new_id_by_group_id)
            registered_group_ids |= own_group_ids
            mods_patches.append((mod_name, mod_patches))
        return mods_patches

    def apply_mods(self, game_audio_dir, persistent_audio_dir, progress_callback=None, conflict_preferences=None):
        game_audio_dir = Path(game_audio_dir)
        game = get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        if progress_callback:
            progress_callback(localized("Resolving mod conflicts..."), 0)
        replacements, _ = self.resolve_conflicts(game_audio_dir, preferences=conflict_preferences)
        mods_patches = self._mods_hirc_patches()
        hirc_patches = settled_patches(mods_patches, game_audio_dir, persistent_audio_dir, conflict_preferences or {})
        mod_changes = page_changes(replacements, hirc_patches)
        if not has_changes(mod_changes) and progress_callback:
            progress_callback(localized("No mods enabled - cleaning up..."), 0)
        summary = apply_page_changes(game.id, MOD_MANAGER, mod_changes, game_audio_dir, persistent_audio_dir, progress_callback)
        enabled_uuids = [mod["uuid"] for mod in self.get_installed_mods() if mod["enabled"]]
        # Saved only once the rebuild is done, so after a failed Apply the page still asks for one.
        save_applied_mod_uuids(game.id, enabled_uuids)
        return summary

    def create_mod_package(self, output_path, metadata, thumbnail_path=None):
        output_path = Path(output_path)

        temp_dir = Path(tempfile.mkdtemp(prefix="mod_export_", dir=str(get_temp_dir())))

        try:
            packaged_replacements = {}

            for pck_name, files in metadata["replacements"].items():
                for key, replacement in files.items():
                    wem_path = Path(replacement["file"])

                    if not wem_path.exists():
                        logger.warning(f"WEM file not found: {wem_path}, skipping...")
                        continue

                    bnk_id, wem_id = split_replacement_key(key)
                    wem_folder = pck_name.replace("\\", "/").removesuffix(".pck")
                    if bnk_id is not None:
                        wem_folder = f"{wem_folder}/{bnk_id}"
                    wem_file = f"wem_files/{wem_folder}/{wem_id}.wem"
                    packaged_wem = temp_dir / wem_file
                    packaged_wem.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(wem_path, packaged_wem)

                    packaged_replacement = dict(replacement, file=wem_file)
                    packaged_replacement.pop("date_modified", None)
                    packaged_replacements.setdefault(pck_name, {})[key] = packaged_replacement

            packaged_metadata = {
                "name": metadata["name"],
                "author": metadata["author"],
                "version": metadata.get("version", "1.0.0"),
                "description": metadata.get("description", ""),
                "created_date": datetime.now().isoformat(timespec="seconds"),
                "app_version": app_version,
                "replacements": packaged_replacements,
                "hirc": metadata["hirc"],
                "names": metadata["names"],
            }

            if thumbnail_path and Path(thumbnail_path).exists():
                try:
                    img = Image.open(thumbnail_path)
                    img.save(temp_dir / "thumbnail.png", "PNG")
                    packaged_metadata["thumbnail"] = "thumbnail.png"
                except Exception as e:
                    logger.warning(f"Failed to process thumbnail: {e}")

            write_mod_metadata(temp_dir / "metadata.json", packaged_metadata, self.game_id)

            with replaced_when_written(output_path) as partial_package, zipfile.ZipFile(partial_package, "w", zipfile.ZIP_DEFLATED) as zip_file:
                for file_path in temp_dir.rglob("*"):
                    if file_path.is_file():
                        arcname = file_path.relative_to(temp_dir)
                        zip_file.write(file_path, arcname)

            return output_path

        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
