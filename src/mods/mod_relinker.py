# Heals mod targets after a game update relocates a sound's WEM id to a different PCK.
# A target that names Patch.pck or Hotfix.pck moves to the pck of StreamingAssets that holds what it changes, once one does.

from pathlib import Path

from src.mods import patch_backup
from src.mods.patch_target_resolver import find_patch_pck_sources
from src.mods.replacement_keys import replacement_key, replacement_wem_id
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile
from src.wwise.bnk_indexer import BNKIndexer, read_didx_wem_ids
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)


def _is_broken(index, pck, file_type, bnk_id, wem_id):
    # A verification error means we can't be sure, so we leave the entry untouched.
    try:
        return not index.entry_is_valid(pck, file_type, bnk_id, wem_id)
    except Exception as e:
        logger.warning(f"Could not verify {wem_id} in {pck}: {e}")
        return False


class GameAudioIndex:
    # Lazily-built view of where every sound id currently lives in the live game audio.

    def __init__(self, game_audio_dir, game, persistent_audio_dir=None):
        self.game_audio_dir = Path(game_audio_dir)
        # The live Patch.pck lives under Persistent (StreamingAssets holds only a stub); derive it when not given.
        if persistent_audio_dir:
            self.persistent_audio_dir = Path(persistent_audio_dir)
        elif "StreamingAssets" in str(self.game_audio_dir):
            self.persistent_audio_dir = Path(str(self.game_audio_dir).replace("StreamingAssets", "Persistent"))
        else:
            self.persistent_audio_dir = None
        self.game = game
        self._pck_cache = {}        # path -> PCKIndexer (index built)
        self._bnk_wems = {}         # (path, bnk_id, lang_id) -> set(wem_id)
        self._direct_index = None   # wem_id -> [pck path relative to game_audio_dir]
        self._bnk_pcks = None      # bnk_id -> [pck path relative to game_audio_dir]
        self._embedded_index = None  # wem_id -> [(pck relative path, bnk_id)]
        self._patch_index = None    # wem_id -> [(override_name, bnk_id, override folder relative to the persistent root)] of each override bank embedding it
        self._patch_streamed_ids = set()  # wem_id of every streamed WEM and voice line of the overrides

    def _indexer(self, path):
        path = str(path)
        if path not in self._pck_cache:
            indexer = PCKIndexer(path)
            indexer.build_index()
            self._pck_cache[path] = indexer
        return self._pck_cache[path]

    def _bnk_wem_ids(self, pck_path, bnk_id, lang_id):
        # A pck of several languages holds the bank once per language with other WEMs.
        cache_key = (str(pck_path), bnk_id, lang_id)
        if cache_key not in self._bnk_wems:
            bnk_bytes = self._indexer(pck_path).extract_single_file(bnk_id, "bnk", lang_id)
            self._bnk_wems[cache_key] = set(BNKFile(bnk_bytes=bnk_bytes).list_wems())
        return self._bnk_wems[cache_key]

    def find_live_pck(self, pck_name):
        # Mirror locate_pck_paths: prefer the audio root, then the shallowest match below it.
        # Keys can name a folder (En/10100.pck) and languages share basenames, so ties break by path.
        direct = self.game_audio_dir / pck_name
        if direct.exists():
            return direct
        if Path(pck_name).is_absolute():
            # A stale full-path key has nothing to search for relatively.
            return None
        candidates = sorted(self.game_audio_dir.rglob(pck_name), key=lambda pck: (len(pck.parts), pck))
        return candidates[0] if candidates else None

    def _build_patch_index(self):
        # wem_id -> every (override_name, bnk_id, folder) of a Patch.pck/Hotfix.pck bank embedding it, and the ids of their streamed WEMs.
        # Reads only each bank's leading bytes: DIDX sits near the start, so we skip its (large) DATA payload.
        if self._patch_index is not None:
            return
        self._patch_index = {}
        if not self.persistent_audio_dir:
            return
        for live_path, override_name in find_patch_pck_sources(self.persistent_audio_dir, self.game):
            read_path = patch_backup.pristine_path(live_path, self.persistent_audio_dir, self.game)
            folder = Path(live_path).parent.relative_to(self.persistent_audio_dir).as_posix()
            try:
                index_data = self._indexer(read_path).index_data
                self._patch_streamed_ids |= {entry["id"] for entry in index_data["sounds"] + index_data["externals"]}
                with open(read_path, "rb") as f:
                    for bnk in index_data["bnks"]:
                        f.seek(bnk["offset"])
                        didx = BNKIndexer(f.read(min(bnk["size"], 131072)))
                        didx.parse_didx()
                        for wem_id in didx.get_wem_ids():
                            self._patch_index.setdefault(wem_id, []).append((override_name, bnk["id"], folder))
            except Exception as e:
                logger.warning(f"Could not scan {Path(read_path).name}: {e}")

    def patch_homes(self, wem_id: int) -> list:
        # A sound often sits in several banks, so each override bank embedding the wem is a home, in the order the game reads them.
        self._build_patch_index()
        return self._patch_index.get(wem_id, [])

    def patch_home(self, wem_id: int):
        # (override_name, bnk_id, folder) of the first override bank embedding the wem, else None.
        homes = self.patch_homes(wem_id)
        return homes[0] if homes else None

    def streaming_bnk_pck(self, bnk_id, wem_id=None, folder=None):
        # The pck of StreamingAssets that holds the bank, in that folder when one is given and with the WEM in its copy when one is given.
        self._build_pck_tables()
        for pck_name in self._bnk_pcks.get(bnk_id, []):
            if folder is not None and Path(pck_name).parent.as_posix() != folder:
                continue
            if wem_id is None:
                return pck_name
            live = self.game_audio_dir / pck_name
            for bnk in self._indexer(live).index_data["bnks"]:
                if bnk["id"] == bnk_id and wem_id in self._bnk_wem_ids(live, bnk_id, bnk["lang_id"]):
                    return pck_name
        return None

    def entry_is_valid(self, pck_name, file_type, bnk_id, wem_id):
        # A WEM override banks hold stays on the bank an entry names when that bank holds it, so a prefetch and its streamed copy stay replaced together.
        # An override's bank counts in the pck of its folder that holds the bank too, else in the override, whose bank the apply hosts.
        homes = self.patch_homes(wem_id)
        if homes and (file_type != "bnk" or bnk_id is None):
            return False
        for override_name, patch_bnk_id, folder in homes:
            if int(bnk_id) != patch_bnk_id:
                continue
            streaming_pck = self.streaming_bnk_pck(patch_bnk_id, folder=folder)
            if streaming_pck is None:
                if Path(pck_name).name == override_name:
                    return True
            elif self.find_live_pck(pck_name) == self.game_audio_dir / streaming_pck:
                return True
        # An entry that names an override keeps it only for a streamed WEM no pck of StreamingAssets has.
        if self.game.is_protected_pck(Path(pck_name).name):
            self._build_pck_tables()
            return file_type != "bnk" and wem_id in self._patch_streamed_ids and wem_id not in self._direct_index

        live = self.find_live_pck(pck_name)
        if not live:
            return False
        data = self._indexer(live).index_data

        if file_type == "bnk" and bnk_id is not None:
            for bnk in data["bnks"]:
                if bnk["id"] == bnk_id and wem_id in self._bnk_wem_ids(live, bnk_id, bnk["lang_id"]):
                    return True
            return False

        sound_ids = {e["id"] for e in data["sounds"] + data["externals"]}
        return wem_id in sound_ids

    def _build_pck_tables(self):
        # The streamed WEMs and the banks of every pck of StreamingAssets, from the pck tables alone.
        if self._direct_index is not None:
            return
        self._direct_index, self._bnk_pcks = {}, {}
        for pck in sorted(self.game_audio_dir.rglob("*.pck")):
            if self.game.is_protected_pck(pck.name):
                continue
            try:
                data = self._indexer(pck).index_data
            except Exception as e:
                logger.warning(f"Could not index {pck.name}: {e}")
                continue
            pck_name = pck.relative_to(self.game_audio_dir).as_posix()
            for entry in data["sounds"] + data["externals"]:
                self._direct_index.setdefault(entry["id"], []).append(pck_name)
            for bnk in data["bnks"]:
                self._bnk_pcks.setdefault(bnk["id"], []).append(pck_name)

    def _build_embedded_index(self, status_callback=None):
        if self._embedded_index is not None:
            return
        self._embedded_index = {}
        soundbank_pcks = sorted(self.game_audio_dir.rglob(f"{self.game.soundbank_pck_filter_prefix}*.pck"))
        for index, pck in enumerate(soundbank_pcks):
            if self.game.is_protected_pck(pck.name):
                continue
            if status_callback:
                status_callback(localized("Scanning %1 for relocated sounds...", pck.name))
            try:
                indexer = self._indexer(pck)
                with open(pck, "rb") as pck_file:
                    for bnk in indexer.index_data["bnks"]:
                        wem_ids = read_didx_wem_ids(pck_file, bnk["offset"], bnk["size"])
                        self._bnk_wems[(str(pck), bnk["id"], bnk["lang_id"])] = wem_ids
                        for wem_id in wem_ids:
                            self._embedded_index.setdefault(wem_id, []).append((pck.relative_to(self.game_audio_dir).as_posix(), bnk["id"]))
            except Exception as e:
                logger.warning(f"Could not scan banks in {pck.name}: {e}")

    def _folder_name(self, pck_name):
        # Folder name of the pck a broken entry pointed at, so a relink stays in that language (or in the SFX folder).
        live_pck = self.find_live_pck(pck_name)
        if live_pck is not None:
            return live_pck.parent.name if live_pck.parent != self.game_audio_dir else ""
        return Path(str(pck_name).replace("\\", "/")).parent.name

    def _prefer_pck(self, names, near_pck=None):
        # Same folder as the broken entry first, then an SFX SoundBank, a language SoundBank, a Streamed pck, then anything.
        if near_pck:
            near_folder = self._folder_name(near_pck)
            same_folder = [n for n in names if Path(n).parent.name == near_folder]
            if same_folder:
                names = same_folder
        prefixes = (
            self.game.soundbank_pck_prefix,
            self.game.soundbank_pck_filter_prefix,
            self.game.streamed_pck_prefix,
            self.game.streamed_pck_filter_prefix,
        )
        for prefix in prefixes:
            if prefix:
                match = next((n for n in names if Path(n).name.startswith(prefix)), None)
                if match:
                    return match
        return names[0]

    def locate(self, wem_id, status_callback=None, near_pck=None, bnk_id=None):
        # A WEM override banks hold goes to the one the entry names, else to the first: in the pck of its folder that holds the bank too, else in the override, whose bank the apply hosts.
        home = self.patch_home(wem_id)
        for override_name, patch_bnk_id, folder in self.patch_homes(wem_id):
            if bnk_id is not None and patch_bnk_id == int(bnk_id):
                home = (override_name, patch_bnk_id, folder)
                break
        if home is not None:
            override_name, patch_bnk_id, folder = home
            streaming_pck = self.streaming_bnk_pck(patch_bnk_id, folder=folder)
            return {"pck_name": streaming_pck or override_name, "file_type": "bnk", "bnk_id": patch_bnk_id}
        # The bank the entry names comes first while it still holds the WEM, so a prefetch and its streamed copy both stay replaced.
        if bnk_id is not None:
            streaming_pck = self.streaming_bnk_pck(int(bnk_id), wem_id)
            if streaming_pck:
                return {"pck_name": streaming_pck, "file_type": "bnk", "bnk_id": int(bnk_id)}

        self._build_pck_tables()
        direct = self._direct_index.get(wem_id)
        if direct:
            return {"pck_name": self._prefer_pck(direct, near_pck), "file_type": "wem", "bnk_id": None}

        self._build_embedded_index(status_callback)
        embedded = self._embedded_index.get(wem_id)
        if embedded:
            pck_name = self._prefer_pck([p for p, _ in embedded], near_pck)
            bnk_id = next(b for p, b in embedded if p == pck_name)
            return {"pck_name": pck_name, "file_type": "bnk", "bnk_id": bnk_id}

        return None


def relink_replacements(replacements, game_audio_dir, game, status_callback=None, index=None):
    # Relink a flat {pck: {key: replacement}} dict in place (Browser draft / export-staging shape).
    # Each replacement keeps its wem_path, so the physical audio follows the moved reference.
    index = index or GameAudioIndex(game_audio_dir, game)
    broken = []

    for pck_name, entries in list(replacements.items()):
        for key, replacement in list(entries.items()):
            if replacement.get("is_add"):
                continue
            wem_id = replacement_wem_id(key, replacement)
            if wem_id is None:
                continue
            file_type = str(replacement.get("file_type", "wem")).lower()
            bnk_id = replacement.get("bnk_id")
            if _is_broken(index, pck_name, file_type, bnk_id, wem_id):
                broken.append((pck_name, key, wem_id, file_type, bnk_id))

    if not broken:
        return {"relinked": 0, "unresolved": []}

    broken_count = len(broken)
    if status_callback and broken_count == 1:
        status_callback(localized("Repairing 1 mod target for the current game version..."))
    elif status_callback:
        status_callback(localized("Repairing %1 mod targets for the current game version...", broken_count))

    relinked = 0
    unresolved = []

    for old_pck, key, wem_id, file_type, old_bnk_id in broken:
        location = index.locate(wem_id, status_callback, near_pck=old_pck, bnk_id=old_bnk_id)
        if not location:
            unresolved.append((old_pck, wem_id))
            logger.debug(f"WEM {wem_id} not found in any PCK, leaving unchanged")
            continue

        replacement = replacements[old_pck].pop(key)
        if not replacements[old_pck]:
            del replacements[old_pck]
        replacement["file_type"] = location["file_type"]
        replacement["bnk_id"] = location["bnk_id"]
        new_key = replacement_key(location["bnk_id"], wem_id)
        replacements.setdefault(location["pck_name"], {})[new_key] = replacement
        relinked += 1
        logger.info(
            f"WEM {wem_id}: {old_pck} ({file_type}/{old_bnk_id}) -> "
            f"{location['pck_name']} ({location['file_type']}/{location['bnk_id']})"
        )

    if unresolved:
        sample = ", ".join(str(w) for _, w in unresolved[:5])
        logger.warning(f"{len(unresolved)} WEM(s) not found in any PCK, left unchanged (e.g. {sample})")
    return {"relinked": relinked, "unresolved": unresolved}


def relink_hirc_patches(patch_groups, game_audio_dir, game, index=None) -> int:
    # A HIRC patch group that names Patch.pck or Hotfix.pck names the pck of the same folder that holds its bank once StreamingAssets has it.
    # Mutates the groups in place; the caller saves them, so the move happens once.
    index = index or GameAudioIndex(game_audio_dir, game)
    relinked = 0
    for group in patch_groups:
        pck_name = group.get("pck_name") or ""
        if group.get("bnk_id") is None or not index.game.is_protected_pck(Path(pck_name).name):
            continue
        folder = Path(pck_name).parent.as_posix()
        streaming_pck = index.streaming_bnk_pck(int(group["bnk_id"]), folder=folder)
        if streaming_pck:
            logger.info(f"HIRC patches of bank {group['bnk_id']}: {pck_name} -> {streaming_pck}")
            group["pck_name"] = streaming_pck
            relinked += 1
    return relinked


def relink_browser_draft(draft, game_audio_dir, game, status_callback=None):
    # Repair staged replacements after a game update so a re-export carries the fix.
    result = relink_replacements(
        draft.get_all_replacements(), game_audio_dir, game, status_callback,
    )
    if result["relinked"]:
        draft.save()
    return result


def _bnk_key_id(bnk_key):
    try:
        return int(str(bnk_key).replace(".bnk", ""))
    except (TypeError, ValueError):
        return None


def _metadata_entries(metadata):
    # (pck, bnk_id, key, replacement) for each one, regardless of format version.
    replacements = metadata.get("replacements", {})
    nested = metadata.get("format_version", "1.0") in ("2.0", "3.0")
    entries = []
    for pck, bucket in replacements.items():
        if nested:
            for bnk_key, files in bucket.items():
                bnk_id = None if bnk_key == "direct" else _bnk_key_id(bnk_key)
                for key, replacement in files.items():
                    entries.append((pck, bnk_id, key, replacement))
        else:
            for key, replacement in bucket.items():
                entries.append((pck, replacement.get("bnk_id"), key, replacement))
    return entries


def _relocate_metadata_entry(metadata, old_pck, old_bnk_id, key, new_pck, new_bnk_id, new_file_type):
    replacements = metadata["replacements"]
    nested = metadata.get("format_version", "1.0") in ("2.0", "3.0")

    if nested:
        old_bnk_key = "direct" if old_bnk_id is None else f"{old_bnk_id}.bnk"
        bucket = replacements.get(old_pck, {}).get(old_bnk_key, {})
        if key not in bucket:
            return
        replacement = bucket.pop(key)
        replacement["file_type"] = new_file_type
        new_bnk_key = "direct" if new_bnk_id is None else f"{new_bnk_id}.bnk"
        replacements.setdefault(new_pck, {}).setdefault(new_bnk_key, {})[key] = replacement
        if not bucket:
            replacements[old_pck].pop(old_bnk_key, None)
        if not replacements.get(old_pck):
            replacements.pop(old_pck, None)
        return

    bucket = replacements.get(old_pck, {})
    if key not in bucket:
        return
    replacement = bucket.pop(key)
    replacement["file_type"] = new_file_type
    replacement["bnk_id"] = new_bnk_id
    replacements.setdefault(new_pck, {})[key] = replacement
    if not bucket:
        replacements.pop(old_pck, None)


def relink_metadata(metadata, game_audio_dir, game, status_callback=None, index=None):
    # Repair one installed mod's stored references against the current game version.
    # Mutates metadata["replacements"] in place; caller persists it.
    index = index or GameAudioIndex(game_audio_dir, game)
    broken = []

    for pck, bnk_id, key, replacement in _metadata_entries(metadata):
        if replacement.get("is_add"):
            continue
        wem_id = replacement_wem_id(key, replacement)
        if wem_id is None:
            continue
        file_type = str(replacement.get("file_type", "wem")).lower()
        if _is_broken(index, pck, file_type, bnk_id, wem_id):
            broken.append((pck, bnk_id, key, wem_id, file_type))

    if not broken:
        return {"relinked": 0, "unresolved": []}

    broken_count = len(broken)
    if status_callback and broken_count == 1:
        status_callback(localized("Repairing 1 mod target for the current game version..."))
    elif status_callback:
        status_callback(localized("Repairing %1 mod targets for the current game version...", broken_count))

    relinked = 0
    unresolved = []

    for old_pck, old_bnk_id, key, wem_id, file_type in broken:
        location = index.locate(wem_id, status_callback, near_pck=old_pck, bnk_id=old_bnk_id)
        if not location:
            unresolved.append((old_pck, wem_id))
            logger.debug(f"WEM {wem_id} not found in any PCK, leaving unchanged")
            continue

        _relocate_metadata_entry(
            metadata, old_pck, old_bnk_id, key,
            location["pck_name"], location["bnk_id"], location["file_type"],
        )
        relinked += 1
        logger.info(
            f"WEM {wem_id}: {old_pck} ({file_type}/{old_bnk_id}) -> "
            f"{location['pck_name']} ({location['file_type']}/{location['bnk_id']})"
        )

    if unresolved:
        sample = ", ".join(str(w) for _, w in unresolved[:5])
        logger.warning(f"{len(unresolved)} WEM(s) not found in any PCK, left unchanged (e.g. {sample})")
    return {"relinked": relinked, "unresolved": unresolved}
