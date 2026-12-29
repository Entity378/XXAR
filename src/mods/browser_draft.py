import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from src.games.game_registry import DEFAULT_GAME_ID
from src.mods.replacement_keys import replacement_key, replacement_wem_id
from src.settings.config_manager import get_game_browser_changes_file
from src.system.atomic_files import replaced_when_written
from src.system.logger import get_logger

logger = get_logger(__name__)


# The Browser's staged replacements, one file per game, which its Apply puts in the game.
class BrowserDraft:
    def __init__(self, path=None, game_id=None, on_save_error=None):
        self.on_save_error = on_save_error
        if path:
            self.path = path
        else:
            self.path = get_game_browser_changes_file(game_id or DEFAULT_GAME_ID)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.wem_dir = self.path.parent / "browser_draft_wems"
        self.replacements = {}
        self.loaded = False

        self.load()

    def new_wem_path(self, name) -> Path:
        self.wem_dir.mkdir(exist_ok=True)
        return Path(tempfile.mkdtemp(dir=self.wem_dir)) / f"{name}.wem"

    def add_replacement(self, pck_key, file_id, wem_path: str, file_type="wem", lang_id=0, bnk_id=None, loop_point_mode="auto", loop_point_manual_ms=0, volume_enabled=True, volume_db=0.0):
        if pck_key not in self.replacements:
            self.replacements[pck_key] = {}

        key = replacement_key(bnk_id, file_id)
        self.replacements[pck_key][key] = {
            "wem_path": wem_path,
            "file_type": file_type,
            "lang_id": lang_id,
            "bnk_id": bnk_id,
            "loop_point_mode": loop_point_mode,
            "loop_point_manual_ms": loop_point_manual_ms,
            "volume_enabled": volume_enabled,
            "volume_db": volume_db,
            "date_modified": datetime.now().isoformat()
        }

        self.save()

    def remove_replacement(self, pck_key, file_id: str, bnk_id=None):
        key = replacement_key(bnk_id, file_id)

        if pck_key in self.replacements:
            if key in self.replacements[pck_key]:
                del self.replacements[pck_key][key]

                if not self.replacements[pck_key]:
                    del self.replacements[pck_key]

                self.save()
                return True
        return False

    def update_replacement_fields(self, pck_key, key, **fields):
        if not fields:
            return False
        if pck_key not in self.replacements:
            return False
        if key not in self.replacements[pck_key]:
            return False

        replacement = self.replacements[pck_key][key]
        replacement.update(fields)
        replacement["date_modified"] = datetime.now().isoformat()
        self.save()
        return True

    def load(self):
        try:
            if self.path.exists():
                with open(self.path, "r", encoding="utf-8") as f:
                    self.replacements = json.load(f)
                self.loaded = True
        except Exception as e:
            logger.warning(f"Failed to load the Browser draft: {e}")
            self.replacements = {}

    def save(self):
        # A file cut short reads as empty, and the next save would then drop every staged change.
        try:
            with replaced_when_written(self.path) as partial_draft:
                partial_draft.write_text(json.dumps(self.replacements, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Failed to save the Browser draft: {e}")
            if self.on_save_error:
                self.on_save_error(e)

    def load_mod(self, replacements, package_dir):
        # The sounds a mod replaces take the place of the draft; the WEMs it adds are the HIRC editor's.
        self.clear_all_replacements()
        for pck_name, files in replacements.items():
            for key, replacement in files.items():
                if replacement.get("is_add"):
                    continue
                wem_path = Path(package_dir) / replacement["wem_file"]
                if not wem_path.exists():
                    logger.warning(f"WEM file not found: {replacement['wem_file']}")
                    continue
                draft_wem = self.new_wem_path(wem_path.stem)
                shutil.copyfile(wem_path, draft_wem)
                self.add_replacement(
                    pck_name,
                    replacement_wem_id(key, replacement),
                    str(draft_wem),
                    replacement.get("file_type", "wem"),
                    replacement.get("lang_id", 0),
                    replacement.get("bnk_id"),
                    replacement.get("loop_point_mode", "disabled"),
                    replacement.get("loop_point_manual_ms", 0),
                    replacement.get("volume_enabled", False),
                    replacement.get("volume_db", 0.0),
                )

    def get_all_replacements(self):
        return self.replacements

    def clear_all_replacements(self):
        self.replacements = {}
        self.save()
        shutil.rmtree(self.wem_dir, ignore_errors=True)
