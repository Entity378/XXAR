import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from src.games.game_registry import DEFAULT_GAME_ID
from src.mods.mod_metadata import replacement_key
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

    def add_replacement(self, pck_key, bnk_id, wem_id, lang_id, **replacement):
        if lang_id:
            replacement["lang_id"] = lang_id
        replacement["date_modified"] = datetime.now().isoformat()
        key = replacement_key(bnk_id, wem_id)
        self.replacements.setdefault(pck_key, {})[key] = replacement
        self.save()

    def remove_replacement(self, pck_key, key):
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
        for pck_key, files in replacements.items():
            for key, replacement in files.items():
                if replacement.get("new"):
                    continue
                wem_path = Path(package_dir) / replacement["file"]
                if not wem_path.exists():
                    logger.warning(f"WEM file not found: {replacement['file']}")
                    continue
                draft_wem = self.new_wem_path(wem_path.stem)
                shutil.copyfile(wem_path, draft_wem)
                draft_replacement = dict(replacement, file=str(draft_wem), date_modified=datetime.now().isoformat())
                self.replacements.setdefault(pck_key, {})[key] = draft_replacement
        self.save()

    def get_all_replacements(self):
        return self.replacements

    def clear_all_replacements(self):
        self.replacements = {}
        self.save()
        shutil.rmtree(self.wem_dir, ignore_errors=True)
