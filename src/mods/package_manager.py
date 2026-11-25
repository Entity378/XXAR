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
from src.mods.applied_changes import MOD_MANAGER, has_changes, page_changes
from src.mods.game_rebuild import apply_page_changes
from src.mods.mod_relinker import GameAudioIndex, relink_metadata
from src.settings.config_manager import (
    get_settings_file,
    normalize_game_id,
    resolve_mod_library_dir,
)
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.paths import get_temp_dir

logger = get_logger(__name__)


def _get_active_game_id():
    try:
        settings_file = get_settings_file()
        if settings_file.exists():
            with open(settings_file, 'r') as f:
                settings = json.load(f)
                return normalize_game_id(settings.get('selected_game', DEFAULT_GAME_ID))
    except Exception:
        pass
    return DEFAULT_GAME_ID


class InvalidModPackageError(Exception):

    pass


_AUDIO_SETTING_KEYS = (
    'loop_point_mode',
    'loop_point_manual_ms',
    'volume_enabled',
    'volume_db',
)


def _escapes_mod_dir(wem_file):
    # Zip extraction drops ".." from entry names, but apply joins wem_file to the mod dir as written.
    normalized = str(wem_file).replace('\\', '/')
    return normalized.startswith('/') or ':' in normalized or '..' in normalized.split('/')


def count_replacements(metadata):
    # Total replacements; handles v1.0 flat and v2.0/v3.0 per-bnk layouts.
    # HIRC-only add-mods (no WEM replacements) count their track patches so they don't read as empty.
    replacements = metadata.get('replacements', {}) if isinstance(metadata, dict) else {}
    fmt = metadata.get('format_version', '1.0') if isinstance(metadata, dict) else '1.0'
    if fmt in ('2.0', '3.0'):
        total = sum(
            sum(len(files) for files in bnks.values())
            for bnks in replacements.values()
        )
    else:
        total = sum(len(files) for files in replacements.values())
    if isinstance(metadata, dict):
        total += len(metadata.get('hirc_patches', []) or [])
        total += len(metadata.get('hirc_playlist_patches', []) or [])
        total += sum(len(group.get('objects') or []) for group in metadata.get('hirc_object_patches', []) or [])
    return total


def is_hirc_mod(metadata):
    # A HIRC-editor mod carries track, playlist or object patches or new-WEM adds; a plain replacement mod has none.
    # Used to route imports: HIRC mods edit in the HIRC Editor, plain mods edit in the Browser.
    if not isinstance(metadata, dict):
        return False
    if metadata.get('hirc_patches') or metadata.get('hirc_playlist_patches') or metadata.get('hirc_object_patches'):
        return True
    for pck_entries in (metadata.get('replacements') or {}).values():
        if not isinstance(pck_entries, dict):
            continue
        for value in pck_entries.values():
            if not isinstance(value, dict):
                continue
            if value.get('is_add'):
                return True
            for info in value.values():
                if isinstance(info, dict) and info.get('is_add'):
                    return True
    return False


def _extract_audio_settings(file_info):
    # Only non-default fields, so old mods stay absent from metadata.json.
    result = {}
    if not isinstance(file_info, dict):
        return result

    loop_point_mode = file_info.get('loop_point_mode', 'disabled')
    if loop_point_mode != 'disabled':
        result['loop_point_mode'] = loop_point_mode

    manual_ms = int(file_info.get('loop_point_manual_ms', 0))
    if manual_ms > 0 and loop_point_mode == 'manual':
        result['loop_point_manual_ms'] = manual_ms

    volume_enabled = file_info.get('volume_enabled', False)
    if volume_enabled:
        result['volume_enabled'] = True

    volume_db = round(float(file_info.get('volume_db', 0.0)), 1)
    if volume_db != 0.0 and volume_enabled:
        result['volume_db'] = volume_db

    return result


class ModPackageManager:

    def __init__(self, mod_library_path=None, game_id=None):

        self.game_id = normalize_game_id(game_id) if game_id else _get_active_game_id()
        if mod_library_path:
            self.mod_library_path = Path(mod_library_path)
        else:
            self.mod_library_path = resolve_mod_library_dir(self.game_id)
        self.mods_dir = self.mod_library_path / 'mods'
        self.config_path = self.mod_library_path / 'mod_config.json'
        self.mod_config = {}

        self.mods_dir.mkdir(parents=True, exist_ok=True)

        self.load_config()

    def load_config(self):

        try:
            if self.config_path.exists():
                with open(self.config_path, 'r') as f:
                    self.mod_config = json.load(f)
            else:
                self.mod_config = {
                    'installed_mods': {},
                    'load_order': []
                }
        except Exception as e:
            logger.error(f"Warning: Failed to load mod config: {e}")
            self.mod_config = {
                'installed_mods': {},
                'load_order': []
            }

    def save_config(self):

        try:
            with open(self.config_path, 'w') as f:
                json.dump(self.mod_config, f, indent=2)
        except Exception as e:
            logger.error(f"Warning: Failed to save mod config: {e}")

    def _normalize_metadata_replacements(self, metadata):
        # v1.0 is already flat; v2.0+ nests per-bnk and gets flattened here.
        format_version = metadata.get('format_version', '1.0')
        replacements = metadata.get('replacements', {})

        if format_version not in ('2.0', '3.0'):
            return replacements

        normalized = {}
        for pck_name, bnk_entries in replacements.items():
            normalized[pck_name] = {}
            for bnk_key, files in bnk_entries.items():
                if bnk_key == 'direct':
                    bnk_id = None
                else:
                    try:
                        bnk_id = int(bnk_key.replace('.bnk', ''))
                    except ValueError:
                        bnk_id = None
                for file_id, file_info in files.items():
                    # Compound key needed because the same WEM ID can appear in multiple BNKs.
                    internal_key = f"{bnk_id}|{file_id}" if bnk_id is not None else file_id
                    entry = {
                        'wem_file': file_info.get('wem_file', ''),
                        'sound_name': file_info.get('sound_name', ''),
                        'lang_id': file_info.get('lang_id', 0),
                        'bnk_id': bnk_id,
                        'file_type': file_info.get('file_type', 'wem'),
                        'file_id': file_id,
                    }
                    for key in _AUDIO_SETTING_KEYS:
                        if key in file_info:
                            entry[key] = file_info[key]
                    if file_info.get('is_add'):
                        entry['is_add'] = True
                    normalized[pck_name][internal_key] = entry
        return normalized

    def validate_mod_package(self, mod_path):

        mod_path = Path(mod_path)

        if not mod_path.exists():
            raise InvalidModPackageError(localized("File not found: %1", mod_path))

        if not zipfile.is_zipfile(mod_path):
            raise InvalidModPackageError(localized("Not a valid ZIP file: %1", mod_path))

        try:
            with zipfile.ZipFile(mod_path, 'r') as zf:

                if 'metadata.json' not in zf.namelist():
                    raise InvalidModPackageError(localized("Missing metadata.json at root of archive"))

                metadata_content = zf.read('metadata.json').decode('utf-8')
                metadata = json.loads(metadata_content)

                required_fields = ['name', 'author', 'version']
                for field in required_fields:
                    if field not in metadata:
                        raise InvalidModPackageError(localized("Missing required field in metadata: %1", field))

                # An add-mod may carry only HIRC patches (no WEM replacements).
                if ('replacements' not in metadata and not metadata.get('hirc_patches') and not metadata.get('hirc_playlist_patches')
                        and not metadata.get('hirc_object_patches')):
                    raise InvalidModPackageError(
                        localized("Mod has neither 'replacements' nor 'hirc_patches'")
                    )

                if 'format_version' not in metadata:
                    metadata['format_version'] = '1.0'

                file_list = zf.namelist()
                format_version = metadata.get('format_version', '1.0')
                replacements = metadata.get('replacements', {}) or {}

                if format_version in ('2.0', '3.0'):
                    for pck_name, bnk_entries in replacements.items():
                        for bnk_key, files in bnk_entries.items():
                            for file_id, file_info in files.items():
                                wem_file = file_info.get('wem_file', '')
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
                        for file_id, file_info in files.items():
                            wem_file = file_info.get('wem_file', '')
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

            v1_parts = [int(x) for x in str(version1).split('.')]
            v2_parts = [int(x) for x in str(version2).split('.')]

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

        mod_name = metadata.get('name', '')
        new_version = metadata.get('version', '1.0.0')
        existing_uuid = None
        replaced = False

        for uuid_key, mod_info in self.mod_config.get('installed_mods', {}).items():
            existing_metadata = mod_info.get('metadata', {})
            if existing_metadata.get('name', '') == mod_name:
                existing_version = existing_metadata.get('version', '1.0.0')

                version_cmp = self._compare_versions(new_version, existing_version)

                if version_cmp > 0:

                    logger.info(f"[Mod Manager] Found existing mod '{mod_name}' v{existing_version}, replacing with v{new_version}")
                    existing_uuid = uuid_key
                    replaced = True
                    break
                elif version_cmp == 0:

                    logger.info(f"[Mod Manager] Found existing mod '{mod_name}' v{existing_version}, replacing with same version")
                    existing_uuid = uuid_key
                    replaced = True
                    break
                else:

                    logger.warning(f"[Mod Manager] Warning: Existing mod '{mod_name}' v{existing_version} is newer than v{new_version}, skipping installation")
                    return None

        if existing_uuid:
            self.remove_mod(existing_uuid)

        mod_uuid = str(uuid.uuid4())

        mod_dir = self.mods_dir / mod_uuid
        mod_dir.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(mod_path, 'r') as zf:
                zf.extractall(mod_dir)
        except Exception as e:

            if mod_dir.exists():
                shutil.rmtree(mod_dir)
            raise InvalidModPackageError(localized("Failed to extract mod package: %1", e))

        self.mod_config['installed_mods'][mod_uuid] = {
            'enabled': False,
            'priority': len(self.mod_config['load_order']),
            'install_date': datetime.now().isoformat(),
            'metadata': metadata
        }

        self.mod_config['load_order'].append(mod_uuid)

        self.migrate_mod(mod_uuid, metadata, game_audio_dir)
        self.save_config()

        return {
            'uuid': mod_uuid,
            'replaced': replaced,
            'mod_name': mod_name,
            'version': new_version,
        }

    def migrate_mod(self, mod_uuid, metadata, game_audio_dir, game=None, index=None):
        # Relink one installed mod to the current game version and rewrite its on-disk
        # metadata.json, so import and apply leave the same fixed JSON. Caller saves mod_config.
        if not game_audio_dir or not Path(game_audio_dir).exists():
            return 0
        try:
            game = game or get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
            relinked = relink_metadata(metadata, game_audio_dir, game, index=index).get('relinked', 0)
        except Exception as e:
            logger.error(f"[Mod Manager] Relink failed for {mod_uuid}: {e}")
            return 0

        if relinked:
            try:
                with open(self.mods_dir / mod_uuid / 'metadata.json', 'w') as f:
                    json.dump(metadata, f, indent=2)
                logger.info(f"[Mod Manager] Migrated {relinked} target(s) in '{metadata.get('name', mod_uuid)}' to the current game version")
            except Exception as e:
                logger.error(f"[Mod Manager] Failed to rewrite metadata.json for {mod_uuid}: {e}")
        return relinked

    def migrate_installed_mods(self, game_audio_dir: Path, game=None):
        # Migrate every installed mod (shared index), saving mod_config once if anything changed.
        if not game_audio_dir or not game_audio_dir.exists():
            return
        installed = self.mod_config.get('installed_mods', {})
        if not installed:
            return
        game = game or get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        index = GameAudioIndex(game_audio_dir, game)
        migrated = 0
        for mod_uuid, mod_info in installed.items():
            metadata = mod_info.get('metadata')
            if metadata:
                migrated += self.migrate_mod(mod_uuid, metadata, game_audio_dir, game, index)
        if migrated:
            self.save_config()

    def get_installed_mods(self):

        mods = []

        for idx, mod_uuid in enumerate(self.mod_config.get('load_order', [])):
            if mod_uuid not in self.mod_config['installed_mods']:
                continue

            mod_info = self.mod_config['installed_mods'][mod_uuid]
            mod_dir = self.mods_dir / mod_uuid

            if not mod_dir.exists():
                continue

            thumbnail_path = None
            if 'thumbnail' in mod_info['metadata']:
                thumb_file = mod_dir / mod_info['metadata']['thumbnail']
                if thumb_file.exists():
                    thumbnail_path = thumb_file

            mods.append({
                'uuid': mod_uuid,
                'enabled': mod_info.get('enabled', False),
                'priority': idx,
                'metadata': mod_info['metadata'],
                'install_date': mod_info.get('install_date', ''),
                'thumbnail_path': thumbnail_path
            })

        return mods

    def set_mod_enabled(self, mod_uuid, enabled):

        if mod_uuid in self.mod_config['installed_mods']:
            self.mod_config['installed_mods'][mod_uuid]['enabled'] = enabled
            self.save_config()

    def set_all_mods_enabled(self, enabled):

        for mod_uuid in self.mod_config.get('installed_mods', {}):
            self.mod_config['installed_mods'][mod_uuid]['enabled'] = enabled
        self.save_config()

    def remove_mod(self, mod_uuid):

        if mod_uuid in self.mod_config['installed_mods']:
            del self.mod_config['installed_mods'][mod_uuid]

        if mod_uuid in self.mod_config['load_order']:
            self.mod_config['load_order'].remove(mod_uuid)

        mod_dir = self.mods_dir / mod_uuid
        if mod_dir.exists():
            shutil.rmtree(mod_dir)

        self.save_config()

    def update_load_order(self, ordered_uuids):

        for mod_uuid in ordered_uuids:
            if mod_uuid not in self.mod_config['installed_mods']:
                raise ValueError(f"Unknown mod UUID: {mod_uuid}")

        self.mod_config['load_order'] = ordered_uuids

        for idx, mod_uuid in enumerate(ordered_uuids):
            self.mod_config['installed_mods'][mod_uuid]['priority'] = idx

        self.save_config()

    def _conflict_pck_key(self, pck_name):
        # Mods made before 1.1.5 key ZZZ pcks relative to Full/ and newer ones include it, so both must land in one bucket.
        main_dir = "/".join(get_game(self.game_id).main_audio_subpath)
        key = pck_name.replace("\\", "/")
        if main_dir and key.startswith(f"{main_dir}/"):
            return key[len(main_dir) + 1:]
        return key

    def resolve_conflicts(self, preferences=None):

        preferences = preferences or {}
        resolved = {}
        pck_bucket_by_normalized_name = {}
        conflicts_tracker = defaultdict(lambda: defaultdict(list))

        all_replacements = defaultdict(lambda: defaultdict(dict))

        orphaned = [uuid for uuid in list(self.mod_config.get('load_order', []))
                    if uuid in self.mod_config['installed_mods']
                    and not (self.mods_dir / uuid).exists()]
        for mod_uuid in orphaned:
            mod_name = self.mod_config['installed_mods'][mod_uuid].get('metadata', {}).get('name', mod_uuid)
            logger.warning(f"[Mod Manager] Mod directory missing for '{mod_name}' ({mod_uuid}), removing from config...")
            del self.mod_config['installed_mods'][mod_uuid]
            if mod_uuid in self.mod_config['load_order']:
                self.mod_config['load_order'].remove(mod_uuid)
        if orphaned:
            self.save_config()

        for mod_uuid in self.mod_config.get('load_order', []):
            if mod_uuid not in self.mod_config['installed_mods']:
                continue

            mod_info = self.mod_config['installed_mods'][mod_uuid]

            if not mod_info.get('enabled', False):
                continue

            metadata = mod_info['metadata']
            mod_name = metadata.get('name', 'Unknown')

            mod_dir = self.mods_dir / mod_uuid

            normalized_replacements = self._normalize_metadata_replacements(metadata)
            for raw_pck_name, files in normalized_replacements.items():
                # The first spelling seen names the bucket, so mods sharing one key format keep it as written.
                pck_name = pck_bucket_by_normalized_name.setdefault(self._conflict_pck_key(raw_pck_name), raw_pck_name)
                if pck_name not in resolved:
                    resolved[pck_name] = {}

                for file_id, file_info in files.items():

                    wem_file = file_info.get('wem_file', '')
                    if wem_file and _escapes_mod_dir(wem_file):
                        logger.warning(f"[Mod Manager] Skipping {wem_file} in '{mod_name}': it points outside the mod folder")
                        continue
                    wem_path = mod_dir / wem_file if wem_file else None

                    bnk_id = file_info.get('bnk_id')
                    actual_wem_id = file_info.get('file_id') or file_id
                    # Compound key so v1.0 and v2.0 mods targeting the same sound collide correctly.
                    conflict_key = f"{bnk_id}|{actual_wem_id}" if bnk_id is not None else str(actual_wem_id)

                    replacement_info = {
                        'wem_path': str(wem_path) if wem_path else '',
                        'mod_uuid': mod_uuid,
                        'mod_name': mod_name,
                        'lang_id': file_info.get('lang_id', 0),
                        'bnk_id': bnk_id,
                        'file_type': file_info.get('file_type', 'wem'),
                        'sound_name': file_info.get('sound_name', ''),
                        'file_id': actual_wem_id,
                        'conflicts_with': []
                    }
                    for key in _AUDIO_SETTING_KEYS:
                        if key in file_info:
                            replacement_info[key] = file_info[key]
                    if file_info.get('is_add'):
                        replacement_info['is_add'] = True

                    all_replacements[pck_name][conflict_key][mod_name] = replacement_info

                    if conflict_key in resolved[pck_name]:

                        prev_uuid = resolved[pck_name][conflict_key]['mod_uuid']
                        if prev_uuid != mod_uuid:
                            conflicts_tracker[pck_name][conflict_key].append(prev_uuid)

                    resolved[pck_name][conflict_key] = replacement_info

        for pref_key, preferred_mod in preferences.items():
            try:
                pck_name, file_id = pref_key.split(':', 1)
                pck_name = pck_bucket_by_normalized_name.get(self._conflict_pck_key(pck_name), pck_name)
                if pck_name in all_replacements and file_id in all_replacements[pck_name]:
                    if preferred_mod in all_replacements[pck_name][file_id]:

                        resolved[pck_name][file_id] = all_replacements[pck_name][file_id][preferred_mod]
                        logger.info(f"[Conflict Resolution] Applied preference: {pref_key} -> {preferred_mod}")
            except ValueError:
                logger.info(f"[Conflict Resolution] Invalid preference key: {pref_key}")

        for pck_name, files in conflicts_tracker.items():
            for file_id, conflicting_uuids in files.items():
                if file_id in resolved.get(pck_name, {}):
                    resolved[pck_name][file_id]['conflicts_with'] = conflicting_uuids

        return resolved

    def get_conflicts_summary(self):

        resolved = self.resolve_conflicts()

        total_replacements = sum(len(files) for files in resolved.values())
        affected_pcks = list(resolved.keys())
        conflicts = []

        for pck_name, files in resolved.items():
            for file_id, file_info in files.items():
                if file_info.get('conflicts_with'):

                    loser_names = []
                    for loser_uuid in file_info['conflicts_with']:
                        if loser_uuid in self.mod_config['installed_mods']:
                            loser_name = self.mod_config['installed_mods'][loser_uuid]['metadata'].get('name', 'Unknown')
                            loser_names.append(loser_name)

                    conflicts.append({
                        'pck': pck_name,
                        'file_id': file_id,
                        'sound_name': file_info.get('sound_name', f'File {file_id}'),
                        'winner_mod': file_info['mod_name'],
                        'loser_mods': loser_names
                    })

        return {
            'total_replacements': total_replacements,
            'affected_pcks': affected_pcks,
            'conflicts': conflicts
        }

    def get_mod_conflicts_summary(self):

        summary = self.get_conflicts_summary()
        if not summary['conflicts']:
            return summary

        mod_pairs = {}
        for conflict in summary['conflicts']:
            winner = conflict['winner_mod']
            for loser in conflict['loser_mods']:
                pair_key = tuple(sorted([winner, loser]))
                if pair_key not in mod_pairs:
                    mod_pairs[pair_key] = {
                        'mods': list(pair_key),
                        'winner_mod': winner,
                        'conflict_count': 0,
                        'files': []
                    }
                mod_pairs[pair_key]['conflict_count'] += 1
                mod_pairs[pair_key]['files'].append({
                    'pck': conflict['pck'],
                    'file_id': conflict['file_id'],
                })

        mod_conflicts = list(mod_pairs.values())

        return {
            'total_replacements': summary['total_replacements'],
            'affected_pcks': summary['affected_pcks'],
            'conflicts': summary['conflicts'],
            'mod_conflicts': mod_conflicts,
        }

    def _collect_hirc_patches(self):
        # Merge hirc_patches across enabled mods in load order.
        # Later mods win per (pck, bnk, track); remaps union by slot+index, loop/volume last wins.
        merged = {}
        for mod_uuid in self.mod_config.get('load_order', []):
            mod_info = self.mod_config.get('installed_mods', {}).get(mod_uuid)
            if not mod_info or not mod_info.get('enabled', False):
                continue
            patches = mod_info.get('metadata', {}).get('hirc_patches', []) or []
            for p in patches:
                pck = p.get('pck_name')
                try:
                    bnk = int(p.get('bnk_id'))
                    tid = int(p.get('track_obj_id'))
                except (TypeError, ValueError):
                    continue
                if not pck:
                    continue
                key = (pck, bnk, tid)
                entry = merged.get(key)
                if entry is None:
                    entry = {
                        'pck_name': pck, 'bnk_id': bnk, 'track_obj_id': tid,
                        'source_remaps': [], 'loop_ms': None, 'volume_db': None,
                    }
                    merged[key] = entry

                remap_by_slot = {
                    (r.get('slot'), int(r.get('index', 0))): r
                    for r in entry['source_remaps']
                }
                for r in (p.get('source_remaps') or []):
                    try:
                        slot_key = (str(r.get('slot', 'src')), int(r.get('index', 0)))
                    except (TypeError, ValueError):
                        continue
                    remap_by_slot[slot_key] = r
                entry['source_remaps'] = list(remap_by_slot.values())

                if p.get('loop_ms') is not None:
                    entry['loop_ms'] = p.get('loop_ms')
                if p.get('volume_db') is not None:
                    entry['volume_db'] = p.get('volume_db')

        result = list(merged.values())
        if result:
            logger.info(f"[Mod Manager] Collected {len(result)} HIRC track patch group(s)")
        return result

    def _collect_hirc_playlist_patches(self):
        # Merge hirc_playlist_patches across enabled mods in load order.
        # Later mods win per (bnk, playlist, item) and field.
        merged = {}
        for mod_uuid in self.mod_config.get('load_order', []):
            mod_info = self.mod_config.get('installed_mods', {}).get(mod_uuid)
            if not mod_info or not mod_info.get('enabled', False):
                continue
            patches = mod_info.get('metadata', {}).get('hirc_playlist_patches', []) or []
            for p in patches:
                try:
                    bnk = int(p.get('bnk_id'))
                    playlist_id = int(p.get('playlist_obj_id'))
                except (TypeError, ValueError):
                    continue
                entry = merged.get((bnk, playlist_id))
                if entry is None:
                    entry = {'pck_name': p.get('pck_name'), 'bnk_id': bnk, 'playlist_obj_id': playlist_id, 'item_edits': {}}
                    merged[(bnk, playlist_id)] = entry
                entry['pck_name'] = p.get('pck_name') or entry['pck_name']
                for edit in (p.get('item_edits') or []):
                    try:
                        item_id = int(edit.get('item_id'))
                    except (TypeError, ValueError):
                        continue
                    merged_edit = entry['item_edits'].setdefault(item_id, {'item_id': item_id})
                    for field_name in ('rs_type', 'loop_count'):
                        if edit.get(field_name) is not None:
                            merged_edit[field_name] = edit[field_name]

        result = [dict(entry, item_edits=list(entry['item_edits'].values())) for entry in merged.values()]
        if result:
            logger.info(f"[Mod Manager] Collected {len(result)} HIRC playlist patch group(s)")
        return result

    def _collect_hirc_object_patches(self):
        # Merge hirc_object_patches across enabled mods in load order.
        # Later mods win per (bnk, object) and field.
        groups = {}
        for mod_uuid in self.mod_config.get('load_order', []):
            mod_info = self.mod_config.get('installed_mods', {}).get(mod_uuid)
            if not mod_info or not mod_info.get('enabled', False):
                continue
            for group in mod_info.get('metadata', {}).get('hirc_object_patches', []) or []:
                try:
                    bnk_id = int(group.get('bnk_id'))
                except (TypeError, ValueError):
                    continue
                merged_group = groups.setdefault(bnk_id, {'pck_name': group.get('pck_name'), 'bnk_id': bnk_id, 'objects': {}})
                merged_group['pck_name'] = group.get('pck_name') or merged_group['pck_name']
                for patch in group.get('objects') or []:
                    merged_patch = merged_group['objects'].setdefault((patch.get('kind'), patch.get('id')),
                                                                      {'kind': patch.get('kind'), 'id': patch.get('id'), 'fields': {}})
                    merged_patch['fields'].update(copy.deepcopy(patch.get('fields') or {}))

        result = [dict(group, objects=list(group['objects'].values())) for group in groups.values()]
        if result:
            logger.info(f"[Mod Manager] Collected {sum(len(group['objects']) for group in result)} HIRC object patch(es)")
        return result

    def apply_mods(self, game_audio_dir, persistent_audio_dir, progress_callback=None, conflict_preferences=None):
        # Put the enabled mods in the game in place of the ones applied before, keeping what the Browser and the HIRC editor put in.
        game_audio_dir = Path(game_audio_dir)
        game = get_game(detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID))
        # Installed mods move to the current game version first, so an update that moved sounds to other pcks does not break them.
        self.migrate_installed_mods(game_audio_dir, game)
        if progress_callback:
            progress_callback(localized("Resolving mod conflicts..."), 0, 1)
        mod_changes = page_changes(
            replacements=self.resolve_conflicts(preferences=conflict_preferences),
            hirc_track_patches=self._collect_hirc_patches(),
            hirc_playlist_patches=self._collect_hirc_playlist_patches(),
            hirc_object_patches=self._collect_hirc_object_patches(),
        )
        if not has_changes(mod_changes) and progress_callback:
            progress_callback(localized("No mods enabled - cleaning up..."), 0, 1)
        return apply_page_changes(game.id, MOD_MANAGER, mod_changes, game_audio_dir, persistent_audio_dir, progress_callback)

    def create_mod_package(self, output_path, metadata, current_replacements, thumbnail_path=None, hirc_patches=None, hirc_playlist_patches=None,
                           hirc_object_patches=None):

        output_path = Path(output_path)

        temp_dir = Path(tempfile.mkdtemp(prefix='mod_export_', dir=str(get_temp_dir())))

        try:
            wem_dir = temp_dir / 'wem_files'
            wem_dir.mkdir(parents=True, exist_ok=True)

            replacements_data = {}

            for pck_name, files in current_replacements.items():
                replacements_data[pck_name] = {}

                for tracker_key, file_info in files.items():
                    wem_path = Path(file_info['wem_path'])

                    if not wem_path.exists():
                        logger.warning(f"Warning: WEM file not found: {wem_path}, skipping...")
                        continue

                    # tracker_key may be "bnk_id|wem_id" or plain "wem_id"
                    actual_file_id = str(tracker_key).split('|')[1] if '|' in str(tracker_key) else str(tracker_key)

                    bnk_id = file_info.get('bnk_id')
                    if bnk_id is not None:
                        bnk_key = f"{bnk_id}.bnk"
                        sub_dir = wem_dir / str(bnk_id)
                        wem_relative = f'wem_files/{bnk_id}/{actual_file_id}.wem'
                    else:
                        bnk_key = 'direct'
                        sub_dir = wem_dir / 'direct'
                        wem_relative = f'wem_files/direct/{actual_file_id}.wem'

                    sub_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(wem_path, sub_dir / f"{actual_file_id}.wem")

                    if bnk_key not in replacements_data[pck_name]:
                        replacements_data[pck_name][bnk_key] = {}

                    entry = {
                        'wem_file': wem_relative,
                        'sound_name': file_info.get('sound_name', ''),
                        'lang_id': file_info.get('lang_id', 0),
                        'file_type': file_info.get('file_type', 'wem')
                    }
                    entry.update(_extract_audio_settings(file_info))
                    if file_info.get('is_add'):
                        entry['is_add'] = True
                    replacements_data[pck_name][bnk_key][actual_file_id] = entry

            thumbnail_filename = None
            if thumbnail_path and Path(thumbnail_path).exists():
                try:

                    img = Image.open(thumbnail_path)
                    thumbnail_filename = 'thumbnail.png'
                    img.save(temp_dir / thumbnail_filename, 'PNG')
                except Exception as e:
                    logger.error(f"Warning: Failed to process thumbnail: {e}")

            metadata_content = {
                'format_version': '3.0',
                'name': metadata['name'],
                'author': metadata['author'],
                'version': metadata.get('version', '1.0.0'),
                'description': metadata.get('description', ''),
                'created_date': datetime.now().isoformat(),
                'replacements': replacements_data,
                'app_version': app_version
            }

            # Add-based mods carry offset-free HIRC patches alongside the media adds.
            # These keys are additive, so older builds ignore them.
            if hirc_patches:
                metadata_content['hirc_patches'] = hirc_patches
            if hirc_playlist_patches:
                metadata_content['hirc_playlist_patches'] = hirc_playlist_patches
            if hirc_object_patches:
                metadata_content['hirc_object_patches'] = hirc_object_patches

            if thumbnail_filename:
                metadata_content['thumbnail'] = thumbnail_filename

            with open(temp_dir / 'metadata.json', 'w') as f:
                json.dump(metadata_content, f, indent=2)

            with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for file_path in temp_dir.rglob('*'):
                    if file_path.is_file():
                        arcname = file_path.relative_to(temp_dir)
                        zf.write(file_path, arcname)

            return output_path

        finally:

            if temp_dir.exists():
                shutil.rmtree(temp_dir)
