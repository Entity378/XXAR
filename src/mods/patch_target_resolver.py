# Remaps mod entries that target a protected override pck (Patch.pck, Hotfix.pck) to the matching SoundBank or Streamed pck in StreamingAssets.
# It also extracts the pristine bank content the rebuild carries over.

from pathlib import Path

from src.mods import patch_backup
from src.mods.hirc_music_index import read_hirc_chunk
from src.mods.persistent_originals import canonical_pck_key
from src.mods.replacement_keys import replacement_wem_id
from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile
from src.wwise.bnk_indexer import BNKIndexer
from src.wwise.hirc_replacement_patcher import music_track_source_ids
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)


def _soundbank_scan_glob(game):
    # Filter prefix covers every language bank (SoundBank_En_* etc.), not only the SFX-only soundbank_pck_glob.
    return f"{game.soundbank_pck_filter_prefix}*.pck"


def _streamed_scan_glob(game):
    # Same broadening so Streamed_En_* (voices) are scanned, not only Streamed_SFX_*.
    return f"{game.streamed_pck_filter_prefix}*.pck"


def find_patch_pck_sources(persistent_root: Path, game):
    # Live locations of the protected overrides (Patch.pck/Hotfix.pck) under Persistent.
    # Read pre-mod bytes through patch_backup.pristine_path at the read site, not here.
    if not persistent_root or not persistent_root.exists():
        return []

    overrides = [path for path in persistent_root.rglob("*.pck") if game.is_protected_pck(path.name)]
    # A folder's Hotfix.pck comes before its Patch.pck, as the game reads them, since the hotfix holds the newer copy of what both have.
    overrides.sort(key=lambda path: (path.parent, path.name != "Hotfix.pck"))
    return [(str(path), path.name) for path in overrides]


def override_bnk_locations(persistent_root: Path, game):
    # Where each bank of a Patch.pck or Hotfix.pck keeps its pristine bytes, by the override's folder and the bnk id.
    # The pristine copy is read, since an Apply nulls the live entries.
    locations = {}
    for live_path, _ in find_patch_pck_sources(persistent_root, game):
        read_path = patch_backup.pristine_path(live_path, persistent_root, game)
        folder = Path(live_path).relative_to(persistent_root).parent.as_posix()
        try:
            index = PCKIndexer(read_path).build_index()
        except Exception as e:
            logger.warning(f"Could not index {Path(read_path).name}: {e}")
            continue
        for bnk in index.get("bnks") or []:
            location_key = (folder, bnk["id"])
            # The game plays the copy of the first override of the folder that holds the bank.
            if location_key not in locations:
                locations[location_key] = {"override": live_path, "path": read_path, "offset": bnk["offset"], "size": bnk["size"], "lang_id": bnk["lang_id"]}
    return locations


def whole_override_bnks(bnk_keys, persistent_root: Path, game):
    # The pristine bank an override of the same folder holds for each (pck name, bnk id), so the rebuild patches that pck's copy with it.
    # It also gives the bnk ids to null in each override, so the game loads the copy in that pck.
    if not bnk_keys:
        return {}, {}
    locations = override_bnk_locations(persistent_root, game)
    patch_bnk_content, bnk_ids_by_override = {}, {}
    for pck_name, bnk_id in sorted(bnk_keys):
        folder = Path(pck_name).parent.as_posix()
        location = locations.get((folder, bnk_id))
        if location is None:
            continue
        with open(location["path"], "rb") as handle:
            handle.seek(location["offset"])
            bnk_bytes = handle.read(location["size"])
        override_pck = Path(location["override"])
        source = f"{override_pck.parent.name}/{override_pck.name}"
        entry = {"source": source, "wems": {}, "full_bnk_bytes": bnk_bytes, "host_lang_id": location["lang_id"]}
        patch_bnk_content.setdefault(pck_name, {})[bnk_id] = entry
        bnk_ids_by_override.setdefault(location["override"], set()).add(bnk_id)
    return patch_bnk_content, bnk_ids_by_override


def soundbank_host(streaming_root: Path, game, folder: str):
    # The smallest SoundBank pck of a folder takes in a bank only an override holds, as resolve_and_extract places a whole bank with no counterpart.
    soundbank_pcks = list((streaming_root / folder).glob(_soundbank_scan_glob(game)))
    smallest = min(soundbank_pcks, key=lambda pck_path: pck_path.stat().st_size, default=None)
    if smallest is None:
        return None
    return smallest.relative_to(streaming_root).as_posix()


def override_music_wem_ids_by_bnk(persistent_root: Path, game) -> dict:
    # The WEMs the music tracks of each override bank play, by the override's folder and the bnk id, in the copy the game plays.
    locations_by_path = {}
    for location_key, location in override_bnk_locations(persistent_root, game).items():
        locations_by_path.setdefault(location["path"], []).append((location_key, location))
    music_wem_ids_by_bnk = {}
    for read_path, path_locations in sorted(locations_by_path.items()):
        with open(read_path, "rb") as handle:
            for location_key, location in path_locations:
                hirc_chunk = read_hirc_chunk(handle, location["offset"], location["size"])
                music_wem_ids = music_track_source_ids(hirc_chunk)
                if music_wem_ids:
                    music_wem_ids_by_bnk[location_key] = music_wem_ids
    return music_wem_ids_by_bnk


def override_music_track_bnks(wem_ids, persistent_root: Path, game, audio_index) -> set:
    # The (pck name, bnk id) of each bank an override holds whose music tracks play one of these WEMs, so the loop and volume step patches the copy the game plays.
    # A bank no pck of its folder holds goes to its soundbank_host.
    if not wem_ids:
        return set()
    bnks = set()
    music_wem_ids_by_bnk = override_music_wem_ids_by_bnk(persistent_root, game)
    for (folder, bnk_id), music_wem_ids in sorted(music_wem_ids_by_bnk.items()):
        if not music_wem_ids & wem_ids:
            continue
        pck_name = audio_index.streaming_bnk_pck(bnk_id, folder=folder)
        if pck_name is None:
            pck_name = soundbank_host(audio_index.game_audio_dir, game, folder)
        if pck_name is None:
            logger.warning(f"Bank {bnk_id} of {folder} has music tracks to patch, but its folder has no SoundBank pck to take it")
            continue
        bnks.add((pck_name, bnk_id))
    return bnks


def host_override_patch_groups(patch_groups, streaming_root: Path, persistent_root: Path, game) -> int:
    # A HIRC patch group on a bank an override holds alone goes, for this rebuild, to the soundbank_host of the override's folder.
    # The rebuild then puts the whole bank there and nulls it in the override, as it does for the WEMs of such a bank.
    locations = None
    hosted = 0
    for group in patch_groups:
        pck_name = group.get("pck_name") or ""
        if group.get("bnk_id") is None or not game.is_protected_pck(Path(pck_name).name):
            continue
        if locations is None:
            locations = override_bnk_locations(persistent_root, game)
        folder = Path(pck_name).parent.as_posix()
        if (folder, int(group["bnk_id"])) not in locations:
            continue
        host = soundbank_host(streaming_root, game, folder)
        if host:
            group["pck_name"] = host
            hosted += 1
    return hosted


def canonicalize_pck_keys(resolved, streaming_root: Path, game):
    # Rekeys every non-protected bucket to the pck locate_pck_paths rebuilds, so aliases of one pck merge instead of clobbering each other.
    if not streaming_root or not streaming_root.exists():
        return 0
    merged_buckets = 0
    for pck_name in list(resolved.keys()):
        if game.is_protected_pck(pck_name):
            continue
        try:
            canonical = canonical_pck_key(streaming_root, pck_name, entries=resolved[pck_name])
        except OSError:
            continue
        if canonical == pck_name:
            continue
        alias_entries = resolved.pop(pck_name)
        dest = resolved.setdefault(canonical, {})
        for key, replacement in alias_entries.items():
            if key in dest:
                logger.info(f"Duplicate key {key} while merging {pck_name} into {canonical}, keeping existing (load order precedence)")
                continue
            dest[key] = replacement
        merged_buckets += 1
        logger.info(f"Merged pck bucket {pck_name} into canonical {canonical}")
    return merged_buckets


def soundbank_bnk_ids_by_folder(streaming_root: Path, game):
    # Folder under the StreamingAssets root -> the bnk ids its SoundBank pcks hold, the counterparts a bank of an override of that folder can have.
    bnk_ids_by_folder = {}
    if not streaming_root or not streaming_root.exists():
        return bnk_ids_by_folder
    for pck_file in streaming_root.rglob(_soundbank_scan_glob(game)):
        try:
            index = PCKIndexer(str(pck_file)).build_index()
        except Exception as e:
            logger.warning(f"Could not index {pck_file.name}: {e}")
            continue
        folder = pck_file.parent.relative_to(streaming_root).as_posix()
        bnk_ids_by_folder.setdefault(folder, set()).update(bnk["id"] for bnk in index.get("bnks", []))
    return bnk_ids_by_folder


def streamed_wem_pcks(streaming_root: Path, game):
    # wem_id -> [(pck_name, lang_id)] of the Streamed_*.pck of StreamingAssets that stream it, in name order.
    streamed_copies_by_wem_id = {}
    if not streaming_root or not streaming_root.exists():
        return streamed_copies_by_wem_id
    for pck_file in sorted(streaming_root.rglob(_streamed_scan_glob(game))):
        try:
            index = PCKIndexer(str(pck_file)).build_index()
        except Exception as e:
            logger.warning(f"Could not index {pck_file.name}: {e}")
            continue
        pck_name = pck_file.relative_to(streaming_root).as_posix()
        for streamed_wem in index.get("sounds", []) + index.get("externals", []):
            streamed_copies_by_wem_id.setdefault(streamed_wem["id"], []).append((pck_name, streamed_wem.get("lang_id", 0)))
    return streamed_copies_by_wem_id


def streamed_copies_for_pck(streamed_copies, pck_name):
    # The streamed copies in the folder of the pck that names the WEM, as the languages keep apart lines with one id.
    # Else every copy, since a voice bank may prefetch a sound Full streams.
    pck_folder = Path(pck_name).parent
    copies_in_folder = [(streamed_pck, lang_id) for streamed_pck, lang_id in streamed_copies if Path(streamed_pck).parent == pck_folder]
    return copies_in_folder or streamed_copies


def build_duplicate_index(streaming_root: Path, game):
    first_pcks, duplicate_index = {}, {}
    for pck_file in sorted(streaming_root.rglob("*.pck")):
        if game.is_protected_pck(pck_file.name):
            continue
        try:
            index = PCKIndexer(str(pck_file)).build_index()
        except Exception as e:
            logger.warning(f"Could not index {pck_file.name}: {e}")
            continue
        pck_name = pck_file.relative_to(streaming_root).as_posix()
        folder = Path(pck_name).parent.as_posix()
        copies = [(folder, "bnk", bnk["id"]) for bnk in index["bnks"]]
        copies += [(folder, "wem", wem["id"]) for wem in index["sounds"] + index["externals"]]
        for wem_or_bnk in copies:
            first_pck = first_pcks.setdefault(wem_or_bnk, pck_name)
            if first_pck != pck_name:
                duplicate_index.setdefault(wem_or_bnk, [first_pck]).append(pck_name)
    return duplicate_index


def pcks_with_copy(duplicate_index, pck_name, bnk_id, wem_id):
    folder = Path(pck_name).parent.as_posix()
    wem_or_bnk = (folder, "wem", wem_id) if bnk_id is None else (folder, "bnk", bnk_id)
    return duplicate_index.get(wem_or_bnk, [pck_name])


def sound_key(pck_name, key, replacement, streamed_index, duplicate_index):
    # A bank can hold the start of a sound a Streamed pck holds whole, and then both copies go by the streamed one.
    bnk_id = replacement.get("bnk_id")
    wem_id = replacement_wem_id(key, replacement)
    streamed_copies = streamed_index.get(wem_id)
    if bnk_id is not None and streamed_copies:
        pck_name, _ = streamed_copies_for_pck(streamed_copies, pck_name)[0]
        bnk_id, key = None, str(wem_id)
    first_pck = pcks_with_copy(duplicate_index, pck_name, bnk_id, wem_id)[0]
    return first_pck, key


def add_streamed_duplicates(resolved, streaming_root, game, streamed_index=None):
    # Mirror each bank-embedded replacement into the Streamed_*.pck holding the same WEM id, patching both copies.
    # Mutates `resolved` in place and returns the mirror count; a caller-provided index avoids re-indexing.
    if streamed_index is None:
        streamed_index = streamed_wem_pcks(streaming_root, game)
    if not streamed_index:
        return 0
    mirrored = 0
    for pck_name in list(resolved.keys()):
        for key, replacement in list(resolved[pck_name].items()):
            if str(replacement.get("file_type", "wem")).lower() != "bnk":
                continue
            wem_id = replacement_wem_id(key, replacement)
            streamed_copies = streamed_index.get(wem_id)
            if not streamed_copies:
                continue
            for streamed_pck, lang_id in streamed_copies_for_pck(streamed_copies, pck_name):
                streamed_key = str(wem_id)
                if Path(streamed_pck).name == Path(pck_name).name or streamed_key in resolved.get(streamed_pck, {}):
                    continue
                # A plain streamed copy of the same mod WEM: keep wem_path, drop the bank binding.
                streamed_replacement = dict(replacement)
                streamed_replacement["file_type"] = "wem"
                streamed_replacement["bnk_id"] = None
                streamed_replacement["file_id"] = wem_id
                streamed_replacement["lang_id"] = lang_id
                resolved.setdefault(streamed_pck, {})[streamed_key] = streamed_replacement
                mirrored += 1
                logger.info(f"WEM {wem_id}: mirrored {pck_name} bank patch into streamed {streamed_pck}")
    return mirrored


def install_whole_patch_bnks(packer, bnk_ids, patch_bnk_content, bnk_lang_ids):
    # Bring whole pristine Patch banks into a pck so a later merge has a target.
    # Replace the counterpart's old copy when it exists, or add it when this pck is the orphan host.
    for bnk_id in list(bnk_ids):
        content = patch_bnk_content.get(bnk_id)
        if not content or not content.get("full_bnk_bytes"):
            continue
        fallback_lang = content.get("host_lang_id") or bnk_lang_ids.get(bnk_id, 0)
        packer.add_or_replace_bnk_raw(bnk_id, content["full_bnk_bytes"], fallback_lang)


def resolve_and_extract(resolved, streaming_root: Path, persistent_root: Path, game, streamed_index=None):
    # Mutates resolved in place: the protected pck keys go and their entries move under the pck they resolve to.
    # Pristine content comes per target pck from the language whose override holds the modded WEM, in the copy the game reads first there.

    has_protected_targets = any(game.is_protected_pck(pck) for pck in resolved.keys())
    persistent_overrides = [Path(live_path) for live_path, _ in find_patch_pck_sources(persistent_root, game)]

    if not has_protected_targets and not persistent_overrides:
        return {"remapped": 0, "orphan_added": 0, "dropped": 0, "patch_bnk_content": {}}

    # Lazily-built streaming indexes.
    soundbank_bnk_index = None  # {bnk_id: [(pck_path, indexer), ...]} across languages
    streamed_wem_index = streamed_index  # {wem_id: [(pck_name, lang_id)]}; reuse the caller's when provided
    soundbank_bnk_wems = {}     # (pck_path, bnk_id) -> set(wem_id)
    host_by_folder = {}         # language folder -> SoundBank pck that hosts an orphan Patch bank of that language
    whole_bnk_targets = set()   # (target_pck, bnk_id) brought in whole (no counterpart, or counterpart lacks the WEM)

    override_index_cache = {}    # override_path -> (read_path, index_dict)
    winning_override_cache = {}  # (bnk_id, wem_id) -> (override_path, bank_meta, bnk_bytes) | None
    streamed_ids_by_folder = {}  # folder -> [(pck_path, {table: set(wem_id)})] for the streamed WEMs of its pcks

    def _override_index():
        if not override_index_cache:
            for override_pck in persistent_overrides:
                read_path = patch_backup.pristine_path(override_pck, persistent_root, game)
                try:
                    override_index_cache[override_pck] = (read_path, PCKIndexer(read_path).build_index())
                except Exception as e:
                    logger.warning(f"Failed to index {Path(read_path).name}: {e}")
        return override_index_cache

    def _winning_override(bnk_id, wem_id, override_folder=None):
        # The override whose copy of this bank holds the modded WEM tells its language, and of that folder the game plays the copy it reads first.
        # Without such a copy the first override holding the bank wins, among the overrides of the folder when one is given.
        cache_key = (bnk_id, wem_id, override_folder)
        if cache_key in winning_override_cache:
            return winning_override_cache[cache_key]
        bnk_copies, owner_folder = [], None
        for override_pck, (read_path, index) in _override_index().items():
            if override_folder is not None and override_pck.parent.relative_to(persistent_root).as_posix() != override_folder:
                continue
            bnk = next((entry for entry in index.get("bnks", []) if entry["id"] == bnk_id), None)
            if bnk is None:
                continue
            try:
                with open(read_path, "rb") as handle:
                    handle.seek(bnk["offset"])
                    bnk_bytes = handle.read(bnk["size"])
                embedded_wems = set(BNKFile(bnk_bytes=bnk_bytes).list_wems())
            except Exception as e:
                logger.warning(f"Failed to read bank {bnk_id} from {Path(read_path).name}: {e}")
                continue
            bnk_copies.append((override_pck, bnk, bnk_bytes))
            if wem_id in embedded_wems:
                owner_folder = override_pck.parent
                break
        winner = None
        for override_pck, bnk, bnk_bytes in bnk_copies:
            if owner_folder is None or override_pck.parent == owner_folder:
                winner = (override_pck, bnk, bnk_bytes)
                break
        winning_override_cache[cache_key] = winner
        return winner

    def _streamed_home(wem_id):
        # A WEM an override streams goes to the pck of its folder that streams it too, else to the smallest one streaming from the same table.
        # The languages keep their voice lines as external sources, so a new line goes among externals and a sound among sounds.
        matches = []
        for override_pck, (_, index) in _override_index().items():
            for table in ("sounds", "externals"):
                entry = next((entry for entry in index.get(table) or [] if entry["id"] == wem_id), None)
                if entry is not None:
                    matches.append((override_pck.parent.relative_to(persistent_root).as_posix(), table, entry["lang_id"]))
        if not matches:
            return None
        folder, table, lang_id = matches[0]
        if folder not in streamed_ids_by_folder:
            streamed_ids_by_folder[folder] = []
            for pck_path in sorted((streaming_root / folder).glob("*.pck")):
                if game.is_protected_pck(pck_path.name):
                    continue
                try:
                    pck_index = PCKIndexer(str(pck_path)).build_index()
                except Exception as e:
                    logger.warning(f"Failed to index {pck_path.name}: {e}")
                    continue
                sound_ids = {item["id"] for item in pck_index.get("sounds") or []}
                external_ids = {item["id"] for item in pck_index.get("externals") or []}
                streamed_ids_by_folder[folder].append((pck_path, {"sounds": sound_ids, "externals": external_ids}))
        pck_tables = streamed_ids_by_folder[folder]
        home_pck = next((pck_path for pck_path, ids in pck_tables if wem_id in ids["sounds"] or wem_id in ids["externals"]), None)
        if home_pck is None:
            same_table_pcks = [pck_path for pck_path, ids in pck_tables if ids[table]]
            home_pck = min(same_table_pcks, key=lambda pck_path: pck_path.stat().st_size, default=None)
        if home_pck is None:
            return None
        return home_pck.relative_to(streaming_root).as_posix(), lang_id

    def _soundbank_meta():
        # One {name, size, folder} per SoundBank pck; folder is the language subdir or the root name.
        # Scans pcks directly (not the bank index, which dedups by bnk_id and would drop one language's pck).
        soundbank_pcks = []
        if not streaming_root or not streaming_root.exists():
            return soundbank_pcks
        for pck_file in sorted(streaming_root.rglob(_soundbank_scan_glob(game))):
            try:
                soundbank_pcks.append({
                    "name": pck_file.name,
                    "rel": pck_file.relative_to(streaming_root).as_posix(),
                    "size": pck_file.stat().st_size,
                    "folder": pck_file.parent.name,
                })
            except OSError:
                continue
        return soundbank_pcks

    def _pick_host_soundbank(folder):
        # Smallest SoundBank pck in the orphan's language folder (En orphan -> En bank, SFX -> SFX bank).
        # Falls back to the globally smallest pck.
        if folder in host_by_folder:
            return host_by_folder[folder]
        soundbank_pcks = _soundbank_meta()
        in_folder = [pck for pck in soundbank_pcks if pck["folder"] == folder]
        candidates = in_folder or soundbank_pcks
        smallest = min(candidates, key=lambda pck: pck["size"], default=None)
        host_by_folder[folder] = smallest["rel"] if smallest else ""
        return host_by_folder[folder]

    def _build_bnk_index():
        result = {}
        if not streaming_root or not streaming_root.exists():
            return result
        for pck_file in sorted(streaming_root.rglob(_soundbank_scan_glob(game))):
            try:
                indexer = PCKIndexer(str(pck_file))
                indexer.build_index()
            except Exception as e:
                logger.warning(f"Failed to index {pck_file.name}: {e}")
                continue
            for bnk in indexer.index_data.get("bnks", []):
                # En and Jp SoundBanks share every bnk_id, so a single pck per bnk_id would hide a language.
                # The right counterpart is the one whose copy holds the WEM.
                result.setdefault(bnk["id"], []).append((pck_file, indexer))
        return result

    def _counterpart_has_wem(counterpart, bnk_id, wem_id):
        # Does the SoundBank copy of this bank already contain the WEM (so a plain merge suffices)?
        # Reuses the indexer built in _build_bnk_index so the pck isn't parsed twice.
        pck_file, indexer = counterpart
        cache_key = (str(pck_file), bnk_id)
        if cache_key not in soundbank_bnk_wems:
            try:
                bnk = next(b for b in indexer.index_data["bnks"] if b["id"] == bnk_id)
                didx = BNKIndexer(indexer.extract_single_file(bnk_id, "bnk", bnk["lang_id"]))
                didx.parse_didx()
                soundbank_bnk_wems[cache_key] = set(didx.get_wem_ids())
            except Exception:
                soundbank_bnk_wems[cache_key] = set()
        return wem_id in soundbank_bnk_wems[cache_key]

    remapped = 0
    orphan_added = 0
    dropped = 0

    for pck_name in [n for n in list(resolved.keys()) if game.is_protected_pck(n)]:
        entries = resolved.pop(pck_name)
        for key, replacement in entries.items():
            file_type = str(replacement.get("file_type", "wem")).lower()
            target_pck = None
            is_whole = False

            if file_type == "bnk":
                bnk_id = replacement.get("bnk_id")
                if bnk_id is None:
                    logger.info(f"Entry {key} in {pck_name} has no bnk_id, dropping")
                    dropped += 1
                    continue
                bnk_id = int(bnk_id)
                wem_id = replacement_wem_id(key, replacement)

                if soundbank_bnk_index is None:
                    soundbank_bnk_index = _build_bnk_index()
                counterparts = soundbank_bnk_index.get(bnk_id, [])

                # The right counterpart is the SoundBank copy (of any language) that already holds this WEM.
                chosen_counterpart = next(
                    (counterpart for counterpart in counterparts
                     if wem_id is not None and _counterpart_has_wem(counterpart, bnk_id, wem_id)),
                    None,
                )
                if chosen_counterpart is not None:
                    # The SoundBank copy already holds the WEM: a plain merge there suffices.
                    target_pck = chosen_counterpart[0].relative_to(streaming_root).as_posix()
                else:
                    # No SoundBank copy holds the WEM, so bring the whole Patch bank in.
                    # Target a counterpart in the WEM's language, else a fresh host in that folder.
                    winner = _winning_override(bnk_id, wem_id)
                    folder = winner[0].parent.name if winner else ""
                    counterpart_in_folder = next(
                        (counterpart for counterpart in counterparts if counterpart[0].parent.name == folder),
                        None,
                    )
                    if counterpart_in_folder:
                        target_pck = counterpart_in_folder[0].relative_to(streaming_root).as_posix()
                    else:
                        target_pck = _pick_host_soundbank(folder)
                    if not target_pck:
                        logger.info(f"Bank {bnk_id} has no host SoundBank, dropping entry {key}")
                        dropped += 1
                        continue
                    whole_bnk_targets.add((target_pck, bnk_id))
                    is_whole = True
            else:
                wem_id = replacement_wem_id(key, replacement)
                if wem_id is None:
                    logger.info(f"Cannot parse WEM id for {key}, dropping")
                    dropped += 1
                    continue
                if streamed_wem_index is None:
                    streamed_wem_index = streamed_wem_pcks(streaming_root, game)
                streamed_copies = streamed_wem_index.get(wem_id)
                if streamed_copies:
                    copies_for_pck = streamed_copies_for_pck(streamed_copies, pck_name)
                    target_pck, _ = copies_for_pck[0]
                else:
                    # Patch.pck stays as it is, so a line only it streams is hosted in a pck of its folder, and the override's entry is nulled.
                    home = _streamed_home(wem_id)
                    if home is None:
                        logger.info(f"WEM {wem_id} is in no pck of StreamingAssets nor of an override, dropping entry {key}")
                        dropped += 1
                        continue
                    target_pck, lang_id = home
                    replacement = dict(replacement)
                    replacement["lang_id"] = lang_id

            dest = resolved.setdefault(target_pck, {})
            if key in dest:
                logger.info(f"Conflict on key {key}: entry already exists in {target_pck}, keeping existing (load order precedence)")
                continue
            dest[key] = replacement
            if is_whole:
                orphan_added += 1
                logger.info(f"Bank {replacement.get('bnk_id')} -> whole bank into {target_pck}")
            else:
                remapped += 1

    patch_bnk_content = {}
    if not persistent_overrides:
        return {"remapped": remapped, "orphan_added": orphan_added, "dropped": dropped, "patch_bnk_content": patch_bnk_content}

    # A WEM a bank only prefetches and only an override of its folder streams is hosted beside it as a streamed WEM, as a streamed entry of it would be.
    # Then the override's streamed entry is nulled too, and the game streams the mod instead of the original.
    if streamed_wem_index is None:
        streamed_wem_index = streamed_wem_pcks(streaming_root, game)
    for pck_name in [resolved_pck for resolved_pck in resolved if not game.is_protected_pck(resolved_pck)]:
        for key, replacement in list(resolved[pck_name].items()):
            if replacement.get("bnk_id") is None or replacement.get("is_add"):
                continue
            wem_id = replacement_wem_id(key, replacement)
            if wem_id is None or wem_id in streamed_wem_index:
                continue
            home = _streamed_home(wem_id)
            if home is None:
                continue
            home_pck, lang_id = home
            if Path(home_pck).parent != Path(pck_name).parent:
                continue
            streamed_replacement = dict(replacement)
            streamed_replacement["file_type"] = "wem"
            streamed_replacement["bnk_id"] = None
            streamed_replacement["file_id"] = wem_id
            streamed_replacement["lang_id"] = lang_id
            resolved.setdefault(home_pck, {}).setdefault(str(wem_id), streamed_replacement)
            logger.info(f"WEM {wem_id}: the streamed copy only an override held goes to {home_pck} beside the {pck_name} bank")

    # Take pristine WEMs per (target pck, bnk_id) from the language that owns the WEM.
    # So an En SoundBank never gets Jp audio under the same colliding bnk_id, and En+Jp mods feed each rebuild.
    for pck_name, entries in resolved.items():
        for key, replacement in entries.items():
            bnk_id = replacement.get("bnk_id")
            if bnk_id is None:
                continue
            try:
                bnk_id = int(bnk_id)
            except (TypeError, ValueError):
                continue
            if bnk_id in patch_bnk_content.get(pck_name, {}):
                continue
            # A bank the pck already holds takes the copy of an override of its own folder, so another language's WEMs never come over.
            # A whole bank hosted from an override may have come from another folder.
            pck_folder = None
            if (pck_name, bnk_id) not in whole_bnk_targets:
                pck_folder = Path(pck_name).parent.as_posix()
            modded_wem_id = replacement_wem_id(key, replacement)
            winner = _winning_override(bnk_id, modded_wem_id, pck_folder)
            if winner is None:
                continue
            override_pck, bnk, bnk_bytes = winner
            try:
                bnk_file = BNKFile(bnk_bytes=bnk_bytes)
                wem_map = {wem_id: bnk_file.extract_wem(wem_id) for wem_id in bnk_file.list_wems()}
            except Exception as e:
                logger.warning(f"Failed to parse bank {bnk_id} from {override_pck.name}: {e}")
                continue
            entry = {"source": f"{override_pck.parent.name}/{override_pck.name}", "wems": wem_map}
            # The game plays the override's copy of a bank its folder holds, HIRC included, so that copy comes whole to patch the pck's and the mods go on top.
            same_folder = override_pck.relative_to(persistent_root).parent.as_posix() == Path(pck_name).parent.as_posix()
            if (pck_name, bnk_id) in whole_bnk_targets or same_folder:
                entry["full_bnk_bytes"] = bnk_bytes
                entry["host_lang_id"] = bnk["lang_id"]
            patch_bnk_content.setdefault(pck_name, {})[bnk_id] = entry

    return {
        "remapped": remapped,
        "orphan_added": orphan_added,
        "dropped": dropped,
        "patch_bnk_content": patch_bnk_content,
    }
