import hashlib
import json
import threading
from datetime import datetime

from src.settings.config_manager import get_fingerprint_database_file
from src.system.logger import get_logger

logger = get_logger(__name__)


class FingerprintDatabase:

    FINGERPRINT_VERSION = "2.0"

    def __init__(self, path=None):

        if path is None:
            self.path = get_fingerprint_database_file()
        else:
            self.path = path

        self.database = {}
        self.lock = threading.Lock()
        self._pending_saves = 0
        self._loaded = False

    def ensure_loaded(self):
        # JSON can be MB-scale, so we defer the read to first access.
        if self._loaded:
            return
        with self.lock:
            if self._loaded:
                return
            self.load()
            self._loaded = True

    def calculate_hash(self, file_bytes):

        return hashlib.sha256(file_bytes).hexdigest()

    def add_fingerprint(self, file_bytes, fingerprint):
        self.ensure_loaded()
        sound_hash = self.calculate_hash(file_bytes)
        with self.lock:
            self.database[sound_hash] = {
                'fingerprint': fingerprint,
                'version': self.FINGERPRINT_VERSION,
                'generated': datetime.now().isoformat()
            }
            self._pending_saves += 1

            if self._pending_saves >= 100:
                self._save_unlocked()
                self._pending_saves = 0

    def get_fingerprint(self, file_bytes):
        self.ensure_loaded()
        sound_hash = self.calculate_hash(file_bytes)

        with self.lock:
            entry = self.database.get(sound_hash)
        if entry and 'fingerprint' in entry:

            if entry.get('version') == self.FINGERPRINT_VERSION:
                return entry['fingerprint']
        return None

    def load(self):

        try:
            if self.path.exists():
                with open(self.path, 'r') as f:
                    self.database = json.load(f)
        except Exception as e:
            logger.error(f"[FingerprintDB] Failed to load: {e}")
            self.database = {}

    def _save_unlocked(self):

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)

            database_snapshot = dict(self.database)
            with open(self.path, 'w') as f:
                json.dump(database_snapshot, f, indent=2)
        except Exception as e:
            logger.error(f"[FingerprintDB] Failed to save: {e}")

    def save(self):

        with self.lock:
            self._save_unlocked()
            self._pending_saves = 0
