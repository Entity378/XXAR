import json
import shutil
import string
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image
from PyQt6.QtCore import pyqtSignal

import src.games.app_config as app_config
from src.games.app_config import APP_VERSION as app_version
from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.gui.bridges.base_worker import BaseWorker
from src.mods import patch_backup
from src.mods.patch_target_resolver import find_patch_pck_sources
from src.settings.config_manager import get_temp_dir
from src.system.localization import localized
from src.wwise.bnk_indexer import BNKIndexer
from src.wwise.pck_indexer import PCKIndexer


class ImportWizardWorker(BaseWorker):
    progress = pyqtSignal(str)
    progressPercent = pyqtSignal(int)
    finished = pyqtSignal(bool, str)

    def __init__(self, data, game_audio_dir, mod_package_manager, persistent_audio_dir=None):
        super().__init__()
        self.data = data
        self.game_audio_dir = game_audio_dir
        self.persistent_audio_dir = persistent_audio_dir
        self.mod_package_manager = mod_package_manager
        self.game_id = detect_game_id_from_path(game_audio_dir, default=DEFAULT_GAME_ID)
        self.game = get_game(self.game_id)

    def _get_pck_priority(self, pck_name: str):
        # SFX SoundBanks outrank language SoundBanks, so a sound shared with a voice bank keeps its SFX target.
        # The title-screen pack ranks last, so a sound it shares with the game's own pcks keeps its in-game target.
        name = pck_name or ""
        if name in self.game.titlescreen_pcks:
            return -2
        if name.startswith(self.game.soundbank_pck_prefix):
            return 2
        if name.startswith(self.game.soundbank_pck_filter_prefix):
            return 1
        if name.startswith(self.game.streamed_pck_filter_prefix):
            return 0
        return 0

    def _priority_label(self, priority):
        if priority == 2:
            return self.game.soundbank_pck_prefix
        if priority == 1:
            return self.game.soundbank_pck_filter_prefix
        if priority == -2:
            return localized("Title screen")
        if priority < 0:
            return "Persistent"
        return self.game.streamed_pck_filter_prefix

    def _priority_suffix(self, priority):
        return f" ({self._priority_label(priority)})"

    def _is_language_specific_candidate(self, relative_pck: Path):
        if len(relative_pck.parts) <= 1:
            return False
        top_dir = relative_pck.parts[0]
        non_language_tabs = set(self.game.non_language_tabs)
        return top_dir not in non_language_tabs

    def _build_scan_sources(self, game_audio_dir, name_filter=None):
        # The sources go in the order the game reads them, and of two of equal priority the first keeps a WEM.
        # So a folder's Hotfix.pck wins over its Patch.pck, and an override over a pck only Persistent holds.
        sources = []

        for pck_path in sorted(game_audio_dir.rglob("*.pck")):
            if name_filter is not None and pck_path.name not in name_filter:
                continue
            try:
                logical_name = str(pck_path.relative_to(game_audio_dir)).replace("\\", "/")
            except ValueError:
                logical_name = pck_path.name
            sources.append((pck_path, logical_name, self._get_pck_priority(pck_path.name)))

        if self.persistent_audio_dir:
            persistent_root = Path(self.persistent_audio_dir)
            if persistent_root.exists():
                for live_path, override_name in find_patch_pck_sources(persistent_root, self.game):
                    if name_filter is not None and override_name not in name_filter:
                        continue
                    scan_path = Path(patch_backup.pristine_path(live_path, persistent_root, self.game))
                    sources.append((scan_path, override_name, -1))
                # A pck only Persistent holds, like a voice language the game downloaded itself, is read there until an Apply moves it.
                for pck_path in sorted(persistent_root.rglob("*.pck")):
                    logical_name = pck_path.relative_to(persistent_root).as_posix()
                    if self.game.is_protected_pck(pck_path.name) or (game_audio_dir / logical_name).exists():
                        continue
                    if name_filter is not None and pck_path.name not in name_filter:
                        continue
                    sources.append((pck_path, logical_name, -1))

        return sources

    def work(self):
        try:
            result = self._convert_mod()
            self.finished.emit(True, result)
        except Exception as e:
            self.finished.emit(False, str(e))

    def _convert_mod(self):
        temp_dir = None

        try:
            temp_dir = Path(tempfile.mkdtemp(prefix="mod_import_", dir=str(get_temp_dir())))

            wem_dir = temp_dir / "wem_files"
            wem_dir.mkdir(parents=True, exist_ok=True)

            replacements = {}
            import_mode = self.data["import_mode"]

            if import_mode in ["pck_file", "pck_folder"]:
                files = self.data["files"]
                self.progress.emit(localized("Extracting audio from PCK files..."))
                self.progressPercent.emit(5)

                # A WEM id can exist as a bank-embedded prefetch and as a loose full copy, so each kind is kept and compared apart.
                extracted_loose_wems = {}
                extracted_embedded_wems = {}
                total_pcks_to_extract = len(files)
                for pck_idx, pck_path in enumerate(files):
                    pck_name = Path(pck_path).name
                    extracted_path = temp_dir / "extracted" / str(pck_idx)

                    indexer = PCKIndexer(str(pck_path))
                    indexer.extract_all(str(extracted_path))

                    loose_wem_files = list(extracted_path.rglob("*.wem"))
                    embedded_wem_files = []

                    for bnk_info in indexer.index_data["bnks"]:
                        bnk_id, lang_id = bnk_info["id"], bnk_info["lang_id"]
                        try:
                            bnk_bytes = indexer.extract_single_file(bnk_id, "bnk", lang_id)
                            bnk_indexer = BNKIndexer(bnk_bytes)
                            bnk_indexer.parse_didx()

                            for wem in bnk_indexer.wem_list:
                                wem_id = str(wem["wem_id"])
                                wem_data = bnk_indexer.extract_wem(wem["wem_id"])
                                if wem_data:
                                    embedded_wem = extracted_path / "bnk_embedded" / f"{bnk_id}_{lang_id}" / f"{wem_id}.wem"
                                    embedded_wem.parent.mkdir(parents=True, exist_ok=True)
                                    embedded_wem.write_bytes(wem_data)
                                    embedded_wem_files.append(embedded_wem)
                                    extracted_embedded_wems[(pck_name, bnk_id, lang_id, wem_id)] = embedded_wem
                        except Exception as e:
                            self.progress.emit(localized("Warning: Could not parse BNK %1: %2", bnk_id, e))

                    audio_file_count = len(loose_wem_files) + len(embedded_wem_files)
                    if audio_file_count == 1:
                        self.progress.emit(localized("Found 1 audio file in %1", pck_name))
                    else:
                        self.progress.emit(localized("Found %1 audio files in %2", audio_file_count, pck_name))
                    pck_progress = int(5 + ((pck_idx + 1) / max(total_pcks_to_extract, 1)) * 25)
                    self.progressPercent.emit(pck_progress)

                    for wem_file in loose_wem_files:
                        extracted_loose_wems[(pck_name, wem_file.stem)] = wem_file

                game_audio_dir = Path(self.game_audio_dir)
                if not game_audio_dir.exists():
                    raise Exception(localized("Game audio directory not set. Please set it in Settings first."))

                input_pck_names = set(Path(pck_path).name for pck_path in files)
                target_wem_ids = set(extracted_loose_wems) | set(extracted_embedded_wems)
                self.progress.emit(localized("Scanning matching game PCKs (%1) to locate %2 extracted WEM file(s)...", ", ".join(input_pck_names), len(target_wem_ids)))
                self.progressPercent.emit(30)

                file_id_to_pck = {}
                modified_loose_wems = {}
                modified_bnk_sounds = set()
                skipped_bnks = 0
                skipped_wems = 0

                scan_sources = self._build_scan_sources(game_audio_dir, name_filter=input_pck_names)
                total_game_pcks = len(scan_sources)

                if total_game_pcks == 0:
                    self.progress.emit(localized("Warning: No matching game PCKs found for %1.", input_pck_names))

                with tempfile.TemporaryDirectory(prefix="mod_bnk_scan_", dir=str(get_temp_dir())) as _tbd:
                    temp_bnk_dir = Path(_tbd)

                    for index, (game_pck_path, game_pck_name, priority) in enumerate(scan_sources):
                        pck_name = Path(game_pck_name).name
                        scan_progress = int(30 + ((index + 1) / max(total_game_pcks, 1)) * 25)
                        self.progressPercent.emit(scan_progress)

                        if index % 5 == 0:
                            self.progress.emit(localized("Scanning %1 (%2/%3)...", Path(game_pck_name).name, index+1, total_game_pcks))

                        try:
                            indexer = PCKIndexer(str(game_pck_path))
                            indexer.build_index()

                            for bnk_info in indexer.index_data["bnks"]:
                                bnk_id = bnk_info["id"]
                                try:
                                    bnk_bytes = indexer.extract_single_file(bnk_id, "bnk", bnk_info["lang_id"])
                                    bnk_indexer = BNKIndexer(bnk_bytes)
                                    bnk_indexer.parse_didx()

                                    for wem in bnk_indexer.wem_list:
                                        file_id = (pck_name, bnk_id, bnk_info["lang_id"], str(wem["wem_id"]))
                                        if file_id in extracted_embedded_wems:
                                            original_wem = bnk_indexer.extract_wem(wem["wem_id"])
                                            modded_wem = extracted_embedded_wems[file_id].read_bytes()
                                            if original_wem == modded_wem:
                                                continue
                                            lang_id = bnk_info["lang_id"]
                                            if file_id not in file_id_to_pck or priority > file_id_to_pck[file_id][3]:
                                                file_id_to_pck[file_id] = (game_pck_name, bnk_id, lang_id, priority)
                                            modified_bnk_sounds.add((Path(game_pck_name).parent, str(wem["wem_id"])))
                                except Exception:
                                    skipped_bnks += 1

                            for wem_info in indexer.index_data["sounds"] + indexer.index_data["externals"]:
                                file_id = (pck_name, str(wem_info["id"]))
                                lang_id = wem_info["lang_id"]
                                if file_id in extracted_loose_wems:
                                    try:
                                        original_wem = indexer.extract_single_file(wem_info["id"], "wem", lang_id)
                                        modded_wem = extracted_loose_wems[file_id].read_bytes()
                                        if original_wem == modded_wem:
                                            continue
                                    except Exception:
                                        skipped_wems += 1
                                    modified_loose_wems[str(wem_info["id"])] = extracted_loose_wems[file_id]
                                    if file_id not in file_id_to_pck or priority > file_id_to_pck[file_id][3]:
                                        file_id_to_pck[file_id] = (game_pck_name, None, lang_id, priority)

                        except Exception as e:
                            self.progress.emit(localized("Warning: Could not scan %1: %2", game_pck_path.name, e))

                identical_count = len(target_wem_ids) - len(file_id_to_pck)
                modified_count = len(file_id_to_pck)
                if modified_count == 1:
                    self.progress.emit(localized("Found 1 modified WEM file (%1 identical, skipped)", identical_count))
                else:
                    self.progress.emit(localized("Found %1 modified WEM files (%2 identical, skipped)", modified_count, identical_count))
                if skipped_bnks == 1 and skipped_wems == 1:
                    self.progress.emit(localized("Warning: 1 BNK and 1 WEM could not be parsed during scan and were skipped — some mod replacements may be missing their game-side target."))
                elif skipped_bnks == 1:
                    self.progress.emit(localized("Warning: 1 BNK and %1 WEMs could not be parsed during scan and were skipped — some mod replacements may be missing their game-side target.", skipped_wems))
                elif skipped_wems == 1:
                    self.progress.emit(localized("Warning: %1 BNKs and 1 WEM could not be parsed during scan and were skipped — some mod replacements may be missing their game-side target.", skipped_bnks))
                elif skipped_bnks or skipped_wems:
                    self.progress.emit(localized("Warning: %1 BNKs and %2 WEMs could not be parsed during scan and were skipped — some mod replacements may be missing their game-side target.", skipped_bnks, skipped_wems))
                self.progressPercent.emit(58)

                for file_id in file_id_to_pck:
                    game_pck_name, bnk_id, lang_id, priority = file_id_to_pck[file_id]
                    wem_id = file_id[-1]
                    # The Apply copies a bank's sound into the Streamed pck of its folder by itself.
                    in_streamed_pck = Path(game_pck_name).name.startswith(self.game.streamed_pck_filter_prefix)
                    if bnk_id is None and in_streamed_pck and (Path(game_pck_name).parent, wem_id) in modified_bnk_sounds:
                        continue

                    if game_pck_name not in replacements:
                        replacements[game_pck_name] = {}
                    pck_number = list(replacements).index(game_pck_name)
                    if bnk_id is not None:
                        sub_dir = wem_dir / str(pck_number) / str(bnk_id)
                        wem_relative = f"wem_files/{pck_number}/{bnk_id}/{wem_id}.wem"
                        bnk_key = f"{bnk_id}.bnk"
                    else:
                        sub_dir = wem_dir / str(pck_number) / "direct"
                        wem_relative = f"wem_files/{pck_number}/direct/{wem_id}.wem"
                        bnk_key = "direct"

                    sub_dir.mkdir(parents=True, exist_ok=True)
                    # The loose copy is the full audio, so it wins over a bank prefetch whenever it changed.
                    if file_id in extracted_loose_wems:
                        modded_wem_path = extracted_loose_wems[file_id]
                    elif wem_id in modified_loose_wems:
                        modded_wem_path = modified_loose_wems[wem_id]
                    else:
                        modded_wem_path = extracted_embedded_wems[file_id]
                    shutil.copyfile(modded_wem_path, sub_dir / f"{wem_id}.wem")

                    if bnk_key not in replacements[game_pck_name]:
                        replacements[game_pck_name][bnk_key] = {}

                    replacements[game_pck_name][bnk_key][wem_id] = {
                        "wem_file": wem_relative,
                        "sound_name": "",
                        "lang_id": lang_id,
                        "file_type": "bnk" if bnk_id is not None else "wem"
                    }

                shutil.rmtree(temp_dir / "extracted", ignore_errors=True)
                modified_pck_names = set(file_id[0] for file_id in file_id_to_pck)
                unused_file_count = len(input_pck_names - modified_pck_names)

                for pck_name, pck_files_map in replacements.items():
                    file_count = sum(len(files) for files in pck_files_map.values())
                    if file_count == 1:
                        self.progress.emit(localized("  %1: 1 file", pck_name))
                    else:
                        self.progress.emit(localized("  %1: %2 files", pck_name, file_count))

            elif import_mode in ["wem_file", "wem_folder"]:
                # Normalize 16-char hex IDs to decimal up front.
                files = {}
                for wem_path in self.data["files"]:
                    file_id = Path(wem_path).stem
                    is_hex = all(letter in string.hexdigits for letter in file_id)
                    if is_hex and len(file_id) == 16:
                        file_id = str(int(file_id, 16))
                    files[wem_path] = file_id

                self.progress.emit(localized("Processing WEM files..."))
                self.progressPercent.emit(5)

                game_audio_dir = Path(self.game_audio_dir)

                if not game_audio_dir.exists():
                    raise Exception(localized("Game audio directory not set. Please set it in Settings first."))

                target_wem_ids = set(files.values())
                target_id_to_key = {}
                for file_id in target_wem_ids:
                    try:
                        int_id = int(file_id)
                        target_id_to_key[int_id] = file_id
                    except (ValueError, TypeError):
                        pass
                target_count = len(target_wem_ids)
                if target_count == 1:
                    self.progress.emit(localized("Looking for 1 WEM file in game PCKs..."))
                else:
                    self.progress.emit(localized("Looking for %1 WEM files in game PCKs...", target_count))

                file_id_to_pck = {}

                scan_sources = self._build_scan_sources(game_audio_dir)
                total_pcks = len(scan_sources)

                temp_bnk_dir = Path(tempfile.mkdtemp(prefix="mod_bnk_scan_", dir=str(get_temp_dir())))

                for index, (pck_path, pck_name, priority) in enumerate(scan_sources):
                    scan_progress = int(5 + ((index + 1) / max(total_pcks, 1)) * 50)
                    self.progressPercent.emit(scan_progress)

                    if index % 5 == 0:
                        self.progress.emit(localized("Scanning %1 (%2/%3)...", Path(pck_name).name, index+1, total_pcks))

                    try:
                        indexer = PCKIndexer(str(pck_path))
                        indexer.build_index()

                        bnk_wems = 0
                        for bnk_info in indexer.index_data["bnks"]:
                            bnk_id = bnk_info["id"]

                            try:
                                bnk_bytes = indexer.extract_single_file(bnk_id, "bnk", bnk_info["lang_id"])
                                bnk_indexer = BNKIndexer(bnk_bytes)
                                bnk_indexer.parse_didx()

                                for wem in bnk_indexer.wem_list:
                                    wem_id = wem["wem_id"]
                                    file_id = target_id_to_key.get(wem_id)

                                    if file_id is not None:
                                        lang_id = bnk_info["lang_id"]

                                        file_id_to_pck.setdefault(file_id, []).append((pck_name, bnk_id, lang_id, priority))
                                        bnk_wems += 1
                            except Exception:
                                pass

                        standalone_wems = 0
                        for wem_info in indexer.index_data["sounds"] + indexer.index_data["externals"]:
                            wem_id = wem_info["id"]
                            file_id = target_id_to_key.get(wem_id)
                            lang_id = wem_info["lang_id"]

                            if file_id is not None:
                                file_id_to_pck.setdefault(file_id, []).append((pck_name, None, lang_id, priority))
                                standalone_wems += 1

                        if standalone_wems > 0 or bnk_wems > 0:
                            priority_label = self._priority_label(priority)
                            self.progress.emit(localized("  %1 (%2): %3 standalone + %4 BNK-embedded", pck_name, priority_label, standalone_wems, bnk_wems))

                    except Exception as e:
                        self.progress.emit(localized("Warning: Could not scan %1: %2", pck_path.name, e))

                if temp_bnk_dir.exists():
                    shutil.rmtree(temp_bnk_dir)

                found_id_count = len(file_id_to_pck)
                if found_id_count == 1 and total_pcks == 1:
                    self.progress.emit(localized("Found 1 file ID in 1 PCK file"))
                elif found_id_count == 1:
                    self.progress.emit(localized("Found 1 file ID in %1 PCK files", total_pcks))
                elif total_pcks == 1:
                    self.progress.emit(localized("Found %1 file IDs in 1 PCK file", found_id_count))
                else:
                    self.progress.emit(localized("Found %1 file IDs in %2 PCK files", found_id_count, total_pcks))
                self.progressPercent.emit(60)

                for wem_path, file_id in files.items():
                    if file_id in file_id_to_pck:
                        # An extracted file can sit under folders named after its pck, language and bank, which tell files of one name apart.
                        places = file_id_to_pck[file_id]
                        ranks = []
                        for pck_name, bnk_id, lang_id, priority in places:
                            place_folders = (Path(pck_name).with_suffix("") / f"{bnk_id}_bnk").parts
                            named_folders = [name for name in place_folders if name in Path(wem_path).parts]
                            ranks.append((len(named_folders), priority))
                        pck_name, bnk_id, lang_id, priority = places[ranks.index(max(ranks))]
                        if bnk_id is None:
                            # The Apply copies a bank's sound into the Streamed pck of its folder, never the other way round, so the bank's copy goes first.
                            for place in places:
                                place_pck_name, _, _, place_priority = place
                                if Path(place_pck_name).parent == Path(pck_name).parent and place_priority > priority:
                                    pck_name, bnk_id, lang_id, priority = place
                        location_str = localized(" in BNK %1", bnk_id) if bnk_id is not None else ""
                        priority_str = self._priority_suffix(priority)
                        self.progress.emit(localized("File %1 -> %2%3%4 (lang %5)", file_id, pck_name, priority_str, location_str, lang_id))
                    else:
                        all_game_pcks = [i.relative_to(game_audio_dir) for i in game_audio_dir.rglob("*.pck")]
                        candidates = [i for i in all_game_pcks if i.stem in str(wem_path)]
                        if len(candidates) > 1:
                            # Prefer language-folder candidates when multiple match.
                            language_candidates = [
                                i for i in candidates if self._is_language_specific_candidate(i)
                            ]
                            if language_candidates:
                                candidates = language_candidates
                        if len(candidates) == 1:
                            pck_name = str(candidates[0])
                        else:
                            self.progress.emit(localized("Warning: File ID %1 not found in any game PCK", file_id))
                            continue
                        bnk_id = None
                        for part in Path(wem_path).parts:
                            if part.endswith("_bnk"):
                                bnk_id = part[:-len("_bnk")]
                                break
                        lang_id = 0
                        self.progress.emit(localized("Warning: File ID %1 not found in any game PCK", file_id))

                    if pck_name not in replacements:
                        replacements[pck_name] = {}
                    pck_number = list(replacements).index(pck_name)
                    if bnk_id is not None:
                        sub_dir = wem_dir / str(pck_number) / str(bnk_id)
                        wem_relative = f"wem_files/{pck_number}/{bnk_id}/{file_id}.wem"
                        bnk_key = f"{bnk_id}.bnk"
                    else:
                        sub_dir = wem_dir / str(pck_number) / "direct"
                        wem_relative = f"wem_files/{pck_number}/direct/{file_id}.wem"
                        bnk_key = "direct"

                    sub_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(wem_path, sub_dir / f"{file_id}.wem")

                    if bnk_key not in replacements[pck_name]:
                        replacements[pck_name][bnk_key] = {}

                    replacements[pck_name][bnk_key][file_id] = {
                        "wem_file": wem_relative,
                        "sound_name": "",
                        "lang_id": lang_id,
                        "file_type": "bnk" if bnk_id is not None else "wem"
                    }

                processed_count = len(files)
                target_pck_count = len(replacements)
                if processed_count == 1 and target_pck_count == 1:
                    self.progress.emit(localized("Processed 1 WEM file into 1 PCK"))
                elif processed_count == 1:
                    self.progress.emit(localized("Processed 1 WEM file into %1 PCKs", target_pck_count))
                elif target_pck_count == 1:
                    self.progress.emit(localized("Processed %1 WEM files into 1 PCK", processed_count))
                else:
                    self.progress.emit(localized("Processed %1 WEM files into %2 PCKs", processed_count, target_pck_count))

                unused_file_count = processed_count
                for pck_name, pck_files in replacements.items():
                    file_count = sum(len(files) for files in pck_files.values())
                    unused_file_count -= file_count
                    if file_count == 1:
                        self.progress.emit(localized("  %1: 1 file", pck_name))
                    else:
                        self.progress.emit(localized("  %1: %2 files", pck_name, file_count))

            if not replacements:
                raise Exception(localized("No sound of the game would change. A PCK file must keep its original name, and a WEM file must be named after its sound ID."))

            self.progress.emit(localized("Creating %1 package...", app_config.MOD_FILE_EXT))
            self.progressPercent.emit(70)

            metadata_content = {
                "format_version": "3.0",
                "name": self.data["metadata"]["name"],
                "author": self.data["metadata"]["author"],
                "version": self.data["metadata"].get("version", "1.0.0"),
                "description": self.data["metadata"].get("description", ""),
                "created_date": datetime.now().isoformat(),
                "replacements": replacements,
                "app_version": app_version
            }

            if self.data.get("thumbnail"):
                try:
                    image = Image.open(self.data["thumbnail"])
                    thumbnail_path = temp_dir / "thumbnail.png"
                    image.save(thumbnail_path, "PNG")
                    metadata_content["thumbnail"] = "thumbnail.png"
                except Exception as e:
                    self.progress.emit(localized("Warning: Could not process thumbnail: %1", e))

            with open(temp_dir / "metadata.json", "w", encoding="utf-8") as f:
                json.dump(metadata_content, f, indent=2)

            save_path = Path(self.data["save_path"])
            with zipfile.ZipFile(save_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
                for file_path in temp_dir.rglob("*"):
                    if file_path.is_file():
                        arcname = file_path.relative_to(temp_dir)
                        zip_file.write(file_path, arcname)

            shutil.rmtree(temp_dir)
            temp_dir = None

            self.progress.emit(localized("Created %1 package: %2", app_config.MOD_FILE_EXT, save_path.name))
            self.progressPercent.emit(85)

            self.progress.emit(localized("Installing mod..."))
            install_result = self.mod_package_manager.install_mod(str(save_path))

            if install_result is None:
                raise Exception(localized("A newer version of '%1' is already installed.", metadata_content["name"]))

            mod_name = install_result["mod_name"]
            version = install_result["version"]
            replaced = install_result["replaced"]

            self.progressPercent.emit(100)

            sound_ids = set()
            for bnks in replacements.values():
                for bnk_files in bnks.values():
                    sound_ids.update(bnk_files)

            if replaced:
                lines = [localized("Updated: %1 v%2", mod_name, version)]
            else:
                lines = [localized("Installed: %1 v%2", mod_name, version)]
            if len(sound_ids) == 1:
                lines.append(localized("The mod replaces 1 sound"))
            else:
                lines.append(localized("The mod replaces %1 sounds", len(sound_ids)))
            if unused_file_count == 1:
                lines.append(localized("1 file changes no sound of the game"))
            elif unused_file_count:
                lines.append(localized("%1 files change no sound of the game", unused_file_count))
            return "\n".join(lines)

        except Exception:
            if temp_dir and temp_dir.exists():
                shutil.rmtree(temp_dir)
            raise
