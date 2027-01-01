import json
import queue
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import FIRST_COMPLETED, Future, wait
from pathlib import Path

import py7zr
import rarfile
from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal, pyqtSlot

from src.gui.bridges.base_worker import BaseWorker, WorkerRegistry, game_lock_holder, game_write_state

import src.games.app_config as app_config
from src.games.app_config import APP_NAME, APP_VERSION
from src.games.game_registry import (
    DEFAULT_GAME_ID,
    get_game,
)
from src.gui.file_dialogs import FileDialogs
from src.mods.package_manager import ModPackageManager
from src.settings.config_manager import ConfigManager, get_temp_dir, load_settings
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.network import open_url
from src.system.subprocess_utils import IS_WINDOWS
from src.system.bundle_paths import get_bundled_resource

logger = get_logger(__name__)


def _find_bundled_unrar():
    if not IS_WINDOWS:
        return None
    path = get_bundled_resource("windows", "unrar.exe")
    return str(path) if path else None


IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg")
VIDEO_EXTENSIONS = (".mp4", ".webm")
AUDIO_EXTENSIONS = (".mp3", ".ogg", ".wav", ".flac", ".aac", ".m4a")


def _cache_path():
    try:
        return get_temp_dir() / "gamebanana_cache.json"
    except Exception:
        return Path(__file__).parent / "gamebanana_cache.json"


def _thumb_dir():
    try:
        thumbs_dir = ConfigManager().data_dir / "gamebanana_thumbs"
    except Exception:
        thumbs_dir = Path(__file__).parent / "gamebanana_thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    return thumbs_dir


_cache: dict = {}
_cache_dirty = False

# Sections whose GameBanana values can change (XXAR-support flags, thumbnails); expired on read so they re-fetch.
# Structural sections (file archive trees, url->id) are immutable facts and kept forever.
_VOLATILE_SECTIONS = ("mod_support", "mod_support_misc", "mod_thumbnail", "thumbnails")
_CACHE_TTL_SECONDS = 24 * 3600


def _load_cache():
    global _cache
    try:
        cache_path = _cache_path()
        if cache_path.exists():
            _cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        _cache = {}


def _save_cache():
    global _cache_dirty
    if not _cache_dirty:
        return
    try:
        _cache_path().write_text(json.dumps(_cache), encoding="utf-8")
        _cache_dirty = False
    except Exception:
        pass


def _cache_get(section: str, mod_id: int):
    entry = _cache.get(section, {}).get(str(mod_id))
    if section not in _VOLATILE_SECTIONS:
        return entry
    # Volatile entries are wrapped {"v", "ts"}; legacy flat and expired ones read as absent so they re-fetch.
    if not isinstance(entry, dict) or "ts" not in entry:
        return None
    if time.time() - entry["ts"] > _CACHE_TTL_SECONDS:
        return None
    return entry["v"]


def _cache_set(section: str, mod_id: int, value):
    global _cache_dirty
    if section in _VOLATILE_SECTIONS:
        value = {"v": value, "ts": time.time()}
    _cache.setdefault(section, {})[str(mod_id)] = value
    _cache_dirty = True


def _cache_clear_volatile():
    # Drop the changeable sections so the next fetch re-evaluates support flags and thumbnails.
    global _cache_dirty
    for section in _VOLATILE_SECTIONS:
        if _cache.pop(section, None) is not None:
            _cache_dirty = True
    _save_cache()


_load_cache()


def extract_media_from_html(html_text):
    if not html_text:
        return "", [], []

    images = []
    videos = []

    for url in re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', html_text, re.IGNORECASE):
        lower = url.lower().split("?")[0]
        if lower.endswith(IMAGE_EXTENSIONS):
            images.append(url)
        elif lower.endswith(VIDEO_EXTENSIONS):
            videos.append(url)

    for url in re.findall(r'<a[^>]+href=["\']([^"\']+)["\']', html_text, re.IGNORECASE):
        lower = url.lower().split("?")[0]
        if lower.endswith(IMAGE_EXTENSIONS) and url not in images:
            images.append(url)
        elif lower.endswith(VIDEO_EXTENSIONS) and url not in videos:
            videos.append(url)

    for url in re.findall(r'<(?:video|source)[^>]+src=["\']([^"\']+)["\']', html_text, re.IGNORECASE):
        lower = url.lower().split("?")[0]
        if lower.endswith(VIDEO_EXTENSIONS) and url not in videos:
            videos.append(url)

    for yt_id in re.findall(
        r'<iframe[^>]+src=["\']https?://(?:www\.)?youtube\.com/embed/([^"\'?/]+)',
        html_text, re.IGNORECASE
    ):
        yt_thumb = f"https://img.youtube.com/vi/{yt_id}/hqdefault.jpg"
        if yt_thumb not in images:
            images.append(yt_thumb)

    clean = re.sub(r"<img[^>]*/?>", "", html_text)
    clean = re.sub(r"<video[^>]*>.*?</video>", "", clean, flags=re.IGNORECASE | re.DOTALL)
    clean = re.sub(r"<video[^>]*/?>", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"<iframe[^>]*>.*?</iframe>", "", clean, flags=re.IGNORECASE | re.DOTALL)
    clean = re.sub(r"<iframe[^>]*/?>", "", clean, flags=re.IGNORECASE)

    return clean, images, videos


def is_visual_media(url):
    if not url:
        return False
    lower = url.lower().split("?")[0]
    return lower.endswith(IMAGE_EXTENSIONS + VIDEO_EXTENSIONS)


def is_audio_media(url):
    if not url:
        return False
    lower = url.lower().split("?")[0]
    return lower.endswith(AUDIO_EXTENSIONS)


GAMEBANANA_API_BASE = "https://gamebanana.com/apiv11"
GAMEBANANA_USER_AGENT = f"{APP_NAME}/{APP_VERSION}"


def _tree_has_mod(tree, mod_file_ext):
    if isinstance(tree, list):
        for item in tree:
            if isinstance(item, str) and item.lower().endswith(mod_file_ext):
                return True
            elif isinstance(item, (dict, list)):
                if _tree_has_mod(item, mod_file_ext):
                    return True
    elif isinstance(tree, dict):
        for key, value in tree.items():
            if isinstance(key, str) and key.lower().endswith(mod_file_ext):
                return True
            if _tree_has_mod(value, mod_file_ext):
                return True
    return False


def _archive_has_mod(file_id, mod_file_ext):
    # The site's File endpoint is undocumented and broke on apiv11, so the documented Core API backs it up.
    # True/False from the archive listing, None when neither API could be read.
    for url, listing_key in (
        (f"https://gamebanana.com/apiv13/File/{file_id}", "_aArchiveFileTree"),
        (f"https://api.gamebanana.com/Core/Item/Data?itemtype=File&itemid={file_id}&fields=aFlattenedFileList()&return_keys=true", "aFlattenedFileList()"),
    ):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
            with open_url(request, timeout=8) as response:
                data = json.loads(response.read().decode("utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and listing_key in data:
            return _tree_has_mod(data[listing_key], mod_file_ext)
    return None


def _fetch_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
    with open_url(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


class RequestPoolWorker(BaseWorker):
    # Its requests run on threads that a cancel stops waiting for, so the worker ends at once instead of after their timeouts.
    # The tasks still running end on their own and check a plain event, which stays readable once Qt has freed the worker.

    CANCEL_CHECK_SECONDS = 0.2

    def __init__(self):
        super().__init__()
        self.cancel_requested = threading.Event()
        self.mod_file_ext = app_config.MOD_FILE_EXT

    def cancel(self):
        self.cancel_requested.set()
        super().cancel()

    def is_cancelled(self):
        return self.cancel_requested.is_set()

    def completed_until_cancelled(self, task, items, concurrent_requests):
        # Daemon threads rather than a ThreadPoolExecutor, whose threads Python waits for at exit: a stalled request would keep the closed app alive.
        queued = queue.SimpleQueue()
        futures = {}
        for item in items:
            future = Future()
            futures[future] = item
            queued.put((item, future))

        def run_queued():
            while not self.is_cancelled():
                try:
                    item, future = queued.get_nowait()
                except queue.Empty:
                    return
                try:
                    future.set_result(task(item))
                except Exception as error:
                    future.set_exception(error)

        for _ in range(min(concurrent_requests, len(futures))):
            threading.Thread(target=run_queued, daemon=True).start()
        pending = set(futures)
        while pending and not self.is_cancelled():
            done, pending = wait(pending, timeout=self.CANCEL_CHECK_SECONDS, return_when=FIRST_COMPLETED)
            for future in done:
                yield futures[future], future

    def result_until_cancelled(self, call):
        for _, future in self.completed_until_cancelled(lambda run: run(), [call], 1):
            return future.result()
        return None


class FetchModsWorker(RequestPoolWorker):
    finished = pyqtSignal(bool, object)

    def __init__(self, page=1, per_page=50, sort="default", gamebanana_game_id=None):
        super().__init__()
        self.page = page
        self.per_page = per_page
        self.sort = sort
        self.gamebanana_game_id = gamebanana_game_id if gamebanana_game_id else app_config.GAMEBANANA_GAME_ID

    def work(self):
        try:
            filters = f"_aFilters[Generic_Game]={self.gamebanana_game_id}"

            params = {
                "_nPage": self.page,
                "_nPerpage": self.per_page,
            }

            if self.sort and self.sort != "default":
                params["_sSort"] = self.sort

            url = f"{GAMEBANANA_API_BASE}/Sound/Index?{filters}&{urllib.parse.urlencode(params)}"

            logger.info(f"Fetching sound mods: {url}")

            data = self.result_until_cancelled(lambda: _fetch_json(url))
            if self.is_cancelled():
                return

            mods = []
            records = data.get("_aRecords", []) if isinstance(data, dict) else data

            if isinstance(records, list):
                for mod_data in records:
                    try:
                        mod = self._parse_mod_data(mod_data)
                        if mod:
                            mods.append(mod)
                    except Exception as e:
                        logger.error(f"Error parsing mod: {e}")
                        continue

            metadata = data.get("_aMetadata", {}) if isinstance(data, dict) else {}
            total_count = metadata.get("_nRecordCount", 0)
            logger.info(f"Parsed {len(mods)} mods from response (total: {total_count})")
            self.finished.emit(True, (mods, total_count))

        except urllib.error.HTTPError as e:
            self.finished.emit(False, localized("HTTP Error %1: %2", e.code, e.reason))
        except urllib.error.URLError as e:
            self.finished.emit(False, localized("Network Error: %1", e.reason))
        except Exception as e:
            logger.exception("Request failed")
            self.finished.emit(False, str(e))

    def _parse_mod_data(self, data):
        if not isinstance(data, dict):
            return None

        thumbnail = ""
        preview_media = data.get("_aPreviewMedia", {})
        if isinstance(preview_media, dict):
            images = preview_media.get("_aImages", [])
            if images:
                base_url = preview_media.get("_sBaseUrl", "")
                file_name = images[0].get("_sFile220", "") or images[0].get("_sFile", "")
                if base_url and file_name:
                    candidate = f"{base_url}/{file_name}"
                    if is_visual_media(candidate):
                        thumbnail = candidate

        submitter = data.get("_aSubmitter", {})
        author_name = submitter.get("_sName", "Unknown") if isinstance(submitter, dict) else "Unknown"
        author_id = submitter.get("_idRow", 0) if isinstance(submitter, dict) else 0
        author_avatar = submitter.get("_sUpicUrl", "") if isinstance(submitter, dict) else ""

        root_category = data.get("_aRootCategory", {})
        category_name = root_category.get("_sName", "Mod") if isinstance(root_category, dict) else "Mod"

        raw_description = data.get("_sText", "")
        clean_description, desc_images, _desc_videos = extract_media_from_html(raw_description)

        if not desc_images:
            alt_description = data.get("_sDescription", "")
            if alt_description:
                _, alt_images, _ = extract_media_from_html(alt_description)
                if alt_images:
                    desc_images = alt_images

        if not thumbnail and desc_images:
            thumbnail = desc_images[0]

        return {
            "id": data.get("_idRow", 0),
            "name": data.get("_sName", "Unknown"),
            "author": author_name,
            "author_id": author_id,
            "author_avatar": author_avatar,
            "description": clean_description,
            "views": data.get("_nViewCount", 0),
            "downloads": data.get("_nDownloadCount", 0),
            "likes": data.get("_nLikeCount", 0),
            "date_added": data.get("_tsDateAdded", 0),
            "date_updated": data.get("_tsDateUpdated", 0),
            "thumbnail": thumbnail,
            "profile_url": data.get("_sProfileUrl", ""),
            "category": category_name,
            "item_type": "Sound",
        }


class FetchMiscModsWorker(RequestPoolWorker):
    finished = pyqtSignal(bool, object)

    CONCURRENT_CHECKS = 5

    def __init__(self, page=1, per_page=50, sort="default", gamebanana_game_id=None):
        super().__init__()
        self.page = page
        self.per_page = per_page
        self.sort = sort
        self.gamebanana_game_id = gamebanana_game_id if gamebanana_game_id else app_config.GAMEBANANA_GAME_ID

    def work(self):
        try:
            filters = f"_aFilters[Generic_Game]={self.gamebanana_game_id}"
            params = {"_nPage": self.page, "_nPerpage": self.per_page}
            if self.sort and self.sort != "default":
                params["_sSort"] = self.sort

            url = f"{GAMEBANANA_API_BASE}/Mod/Index?{filters}&{urllib.parse.urlencode(params)}"
            logger.info(f"Fetching misc mods: {url}")

            data = self.result_until_cancelled(lambda: _fetch_json(url))
            if self.is_cancelled():
                return

            records = data.get("_aRecords", []) if isinstance(data, dict) else data
            if not isinstance(records, list):
                self.finished.emit(True, [])
                return

            candidates = []
            for mod_data in records:
                try:
                    mod = self._parse_mod_data(mod_data)
                    if mod:
                        candidates.append(mod)
                except Exception as e:
                    logger.error(f"Error parsing misc mod: {e}")

            native_mods = []
            for mod, future in self.completed_until_cancelled(self._check_mod, candidates, self.CONCURRENT_CHECKS):
                try:
                    is_supported, thumbnail = future.result()
                    if is_supported:
                        mod["mod_supported"] = True

                        if not mod.get("thumbnail") and thumbnail:
                            mod["thumbnail"] = thumbnail
                        native_mods.append(mod)
                except Exception:
                    pass

            if self.is_cancelled():
                return
            logger.info(f"Found {len(native_mods)} {APP_NAME}-native misc mods")
            self.finished.emit(True, native_mods)

        except urllib.error.HTTPError as e:
            self.finished.emit(False, localized("HTTP Error %1: %2", e.code, e.reason))
        except urllib.error.URLError as e:
            self.finished.emit(False, localized("Network Error: %1", e.reason))
        except Exception as e:
            logger.exception("Request failed")
            self.finished.emit(False, str(e))

    def _parse_mod_data(self, data):
        if not isinstance(data, dict):
            return None

        thumbnail = ""
        preview_media = data.get("_aPreviewMedia", {})
        if isinstance(preview_media, dict):
            images = preview_media.get("_aImages", [])
            if images:
                base_url = preview_media.get("_sBaseUrl", "")
                file_name = images[0].get("_sFile220", "") or images[0].get("_sFile", "")
                if base_url and file_name:
                    candidate = f"{base_url}/{file_name}"
                    if is_visual_media(candidate):
                        thumbnail = candidate

        submitter = data.get("_aSubmitter", {})
        author_name = submitter.get("_sName", "Unknown") if isinstance(submitter, dict) else "Unknown"
        author_id = submitter.get("_idRow", 0) if isinstance(submitter, dict) else 0
        author_avatar = submitter.get("_sUpicUrl", "") if isinstance(submitter, dict) else ""

        root_category = data.get("_aRootCategory", {})
        category_name = root_category.get("_sName", "Mod") if isinstance(root_category, dict) else "Mod"

        raw_description = data.get("_sText", "")
        clean_description, desc_images, _ = extract_media_from_html(raw_description)
        if not desc_images:
            alt_description = data.get("_sDescription", "")
            if alt_description:
                _, alt_images, _ = extract_media_from_html(alt_description)
                if alt_images:
                    desc_images = alt_images

        if not thumbnail and desc_images:
            thumbnail = desc_images[0]

        return {
            "id": data.get("_idRow", 0),
            "name": data.get("_sName", "Unknown"),
            "author": author_name,
            "author_id": author_id,
            "author_avatar": author_avatar,
            "description": clean_description,
            "views": data.get("_nViewCount", 0),
            "downloads": data.get("_nDownloadCount", 0),
            "likes": data.get("_nLikeCount", 0),
            "date_added": data.get("_tsDateAdded", 0),
            "date_updated": data.get("_tsDateUpdated", 0),
            "thumbnail": thumbnail,
            "profile_url": data.get("_sProfileUrl", ""),
            "category": category_name,
            "item_type": "Mod",
            "mod_supported": False,
        }

    def _check_mod(self, mod):
        mod_id = mod["id"]
        cached_support = _cache_get("mod_support_misc", mod_id)
        cached_thumb = _cache_get("mod_thumbnail", mod_id) or ""
        if cached_support is not None:
            return (cached_support, cached_thumb)
        try:
            url = f"{GAMEBANANA_API_BASE}/Mod/{mod_id}/ProfilePage"
            request = urllib.request.Request(url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
            with open_url(request, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
            if isinstance(data, dict):
                thumbnail = self._extract_thumbnail(data)

                for req_item in data.get("_aRequirements", []):
                    if isinstance(req_item, list) and req_item:
                        if req_item[0].lower() == APP_NAME.lower():
                            _cache_set("mod_support_misc", mod_id, True)
                            _cache_set("mod_thumbnail", mod_id, thumbnail)
                            return (True, thumbnail)
                every_file_read = True
                for f in data.get("_aFiles", []):
                    # A check cut short is not cached, since the files left might hold the mod.
                    if self.is_cancelled():
                        return (False, "")
                    if isinstance(f, dict):
                        file_id = f.get("_idRow", 0)
                        has_mod = _archive_has_mod(file_id, self.mod_file_ext) if file_id else False
                        if has_mod:
                            _cache_set("mod_support_misc", mod_id, True)
                            _cache_set("mod_thumbnail", mod_id, thumbnail)
                            return (True, thumbnail)
                        if has_mod is None:
                            every_file_read = False
                if every_file_read:
                    _cache_set("mod_support_misc", mod_id, False)
        except Exception as e:
            logger.error(f"Error checking misc mod {mod_id}: {e}")
        return (False, "")

    def _extract_thumbnail(self, data):
        preview_media = data.get("_aPreviewMedia", {})
        if isinstance(preview_media, dict):
            images = preview_media.get("_aImages", [])
            if images:
                image = images[0]

                base_url = preview_media.get("_sBaseUrl", "") or image.get("_sBaseUrl", "")
                file_name = image.get("_sFile220", "") or image.get("_sFile530", "") or image.get("_sFile", "")

                if file_name.startswith("http"):
                    return file_name
                elif file_name.startswith("//"):
                    return f"https:{file_name}"
                elif base_url and file_name:
                    base = base_url.rstrip("/")
                    return f"{base}/{file_name}"
        return ""


class FetchModDetailsWorker(RequestPoolWorker):
    finished = pyqtSignal(bool, object)

    def __init__(self, mod_id, item_type="Sound"):
        super().__init__()
        self.mod_id = mod_id
        self.item_type = item_type

    def work(self):
        try:
            load_details = self._load_mod_details if self.item_type == "Mod" else self._load_sound_details
            mod_details = self.result_until_cancelled(load_details)
            if self.is_cancelled():
                return
            self.finished.emit(True, mod_details)

        except urllib.error.HTTPError as e:
            self.finished.emit(False, localized("HTTP Error %1: %2", e.code, e.reason))
        except urllib.error.URLError as e:
            self.finished.emit(False, localized("Network Error: %1", e.reason))
        except Exception as e:
            logger.exception("Request failed")
            self.finished.emit(False, str(e))

    def _load_sound_details(self):
        fields = "name,Owner().name,text,description,views,likes,date,Files().aFiles(),Preview().sPreviewUrl()"
        url = f"https://api.gamebanana.com/Core/Item/Data?itemtype=Sound&itemid={self.mod_id}&fields={fields}"
        logger.info(f"Fetching Sound details: {url}")

        request = urllib.request.Request(url)
        request.add_header("User-Agent", GAMEBANANA_USER_AGENT)
        with open_url(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))

        mod_details = self._parse_mod_details(data)
        mod_supported = self._check_mod_support(mod_details)
        if mod_details:
            mod_details["mod_supported"] = mod_supported
        return mod_details

    def _load_mod_details(self):
        url = f"{GAMEBANANA_API_BASE}/Mod/{self.mod_id}/ProfilePage"
        logger.info(f"Fetching Mod details (ProfilePage): {url}")

        request = urllib.request.Request(url)
        request.add_header("User-Agent", GAMEBANANA_USER_AGENT)
        with open_url(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))

        mod_details = self._parse_mod_profile_page(data)

        mod_supported = self._check_mod_support(mod_details)
        if mod_details:
            mod_details["mod_supported"] = mod_supported or True
        return mod_details

    def _parse_mod_profile_page(self, data):
        if not isinstance(data, dict):
            logger.info(f"Unexpected Mod ProfilePage format: {type(data)}")
            return None

        submitter = data.get("_aSubmitter", {})
        author_name = submitter.get("_sName", "Unknown") if isinstance(submitter, dict) else "Unknown"
        author_id = submitter.get("_idRow", 0) if isinstance(submitter, dict) else 0
        author_avatar = ""
        if isinstance(submitter, dict):
            author_avatar = submitter.get("_sUpicUrl", "") or submitter.get("_sAvatarUrl", "")

        raw_text = data.get("_sText", "") or data.get("_sDescription", "")
        clean_description, desc_images, desc_videos = extract_media_from_html(raw_text)

        preview_media = data.get("_aPreviewMedia", {})
        thumbnail_url = ""
        if isinstance(preview_media, dict):
            images = preview_media.get("_aImages", [])
            if images:
                base_url = preview_media.get("_sBaseUrl", "")
                file_name = images[0].get("_sFile220", "") or images[0].get("_sFile", "")
                if base_url and file_name:
                    candidate = f"{base_url}/{file_name}"
                    if is_visual_media(candidate):
                        thumbnail_url = candidate
        if not thumbnail_url and desc_images:
            thumbnail_url = desc_images[0]

        files = []
        for f in data.get("_aFiles", []):
            if isinstance(f, dict):
                files.append({
                    "id": str(f.get("_idRow", "")),
                    "name": f.get("_sFile", "Unknown"),
                    "description": f.get("_sDescription", ""),
                    "size": f.get("_nFilesize", 0),
                    "download_url": f.get("_sDownloadUrl", ""),
                    "downloads": f.get("_nDownloadCount", 0),
                    "has_mod_file": False,
                })

        category = "Mod"
        if isinstance(data.get("_aRootCategory"), dict):
            category = data["_aRootCategory"].get("_sName", "Mod")

        return {
            "id": self.mod_id,
            "name": data.get("_sName", "Unknown"),
            "author": author_name,
            "author_id": author_id,
            "author_avatar": author_avatar,
            "description": clean_description,
            "description_images": desc_images,
            "description_videos": desc_videos,
            "views": data.get("_nViewCount", 0),
            "downloads": data.get("_nDownloadCount", 0),
            "likes": data.get("_nLikeCount", 0),
            "date_added": data.get("_tsDateAdded", 0),
            "date_updated": data.get("_tsDateUpdated", 0),
            "thumbnail": thumbnail_url,
            "preview_audio_url": "",
            "profile_url": f"https://gamebanana.com/mods/{self.mod_id}",
            "category": category,
            "files": files,
            "mod_supported": False,
        }

    def _parse_mod_details(self, data):
        if not isinstance(data, list) or len(data) < 9:
            logger.info(f"Invalid data format: {type(data)}, length: {len(data) if isinstance(data, list) else 'N/A'}")
            return None

        name = data[0] if data else "Unknown"
        owner_name = data[1] if len(data) > 1 else "Unknown"
        text = data[2] if len(data) > 2 else ""
        description = data[3] if len(data) > 3 else ""
        views = data[4] if len(data) > 4 else 0
        likes = data[5] if len(data) > 5 else 0
        date = data[6] if len(data) > 6 else 0
        files_data = data[7] if len(data) > 7 else []
        preview_url = data[8] if len(data) > 8 else ""

        author_name = owner_name if owner_name else "Unknown"
        author_avatar = ""

        files = []
        if isinstance(files_data, dict):
            for file_id, file_info in files_data.items():
                if isinstance(file_info, dict):
                    files.append({
                        "id": file_id,
                        "name": file_info.get("_sFile", "Unknown"),
                        "description": file_info.get("_sDescription", ""),
                        "size": file_info.get("_nFilesize", 0),
                        "download_url": file_info.get("_sDownloadUrl", ""),
                        "downloads": file_info.get("_nDownloadCount", 0),
                        "has_mod_file": False,
                    })

        raw_text = text if text else description
        clean_description, desc_images, desc_videos = extract_media_from_html(raw_text)

        thumbnail_url = preview_url if is_visual_media(preview_url) else ""
        if not thumbnail_url and desc_images:
            thumbnail_url = desc_images[0]

        preview_audio_url = preview_url if is_audio_media(preview_url) else ""

        return {
            "id": self.mod_id,
            "name": name,
            "author": author_name,
            "author_id": 0,
            "author_avatar": author_avatar,
            "description": clean_description,
            "description_images": desc_images,
            "description_videos": desc_videos,
            "views": views,
            "downloads": sum(f.get("downloads", 0) for f in files),
            "likes": likes,
            "date_added": date,
            "date_updated": date,
            "thumbnail": thumbnail_url,
            "preview_audio_url": preview_audio_url,
            "profile_url": f"https://gamebanana.com/{'sounds' if self.item_type == 'Sound' else 'mods'}/{self.mod_id}",
            "category": self.item_type,
            "files": files,
            "mod_supported": False,
        }

    def _check_mod_support(self, mod_details):
        if not mod_details:
            return False

        any_supported = False

        files = mod_details.get("files", [])
        for f in files:
            file_id = f.get("id", "")
            if file_id:
                cached = _cache_get("file_has_mod", int(file_id)) if str(file_id).isdigit() else None
                if cached is not None:
                    f["has_mod_file"] = cached
                    if cached:
                        any_supported = True
                    continue
                result = _archive_has_mod(file_id, self.mod_file_ext)
                f["has_mod_file"] = bool(result)
                if result is not None and str(file_id).isdigit():
                    _cache_set("file_has_mod", int(file_id), result)
                if result:
                    any_supported = True

        try:
            url = f"https://gamebanana.com/apiv11/{self.item_type}/{self.mod_id}/ProfilePage"
            request = urllib.request.Request(url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
            with open_url(request, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
            if isinstance(data, dict):
                submitter = data.get("_aSubmitter", {})
                if isinstance(submitter, dict) and mod_details:
                    avatar_url = submitter.get("_sUpicUrl", "") or submitter.get("_sAvatarUrl", "")
                    if avatar_url:
                        mod_details["author_avatar"] = avatar_url
                requirements = data.get("_aRequirements", [])
                for req_item in requirements:
                    if isinstance(req_item, list) and req_item:
                        if req_item[0].lower() == APP_NAME.lower():
                            any_supported = True
                            break
        except Exception:
            pass

        return any_supported


class FetchThumbnailsWorker(RequestPoolWorker):
    thumbnailReady = pyqtSignal("qint64", str)

    CONCURRENT_REQUESTS = 5

    def __init__(self, mod_ids):
        super().__init__()
        self.mod_ids = mod_ids

    def _fetch_one(self, mod_id):
        cached = _cache_get("thumbnails", mod_id)
        if cached:
            if cached.startswith("file://"):
                local = Path(QUrl(cached).toLocalFile())
                if local.exists():
                    return (mod_id, cached)
            else:
                pass

        try:
            url = f"https://api.gamebanana.com/Core/Item/Data?itemtype=Sound&itemid={mod_id}&fields=text"
            request = urllib.request.Request(url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
            with open_url(request, timeout=8) as response:
                data = json.loads(response.read().decode("utf-8"))

            text = data[0] if isinstance(data, list) and data else ""
            if not text:
                return None
            _, images, _ = extract_media_from_html(text)
            if not images or self.is_cancelled():
                return None

            img_url = images[0]
            extension = Path(urllib.parse.urlparse(img_url).path).suffix or ".jpg"
            dest = _thumb_dir() / f"{mod_id}{extension}"
            img_req = urllib.request.Request(img_url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
            with open_url(img_req, timeout=10) as img_response:
                dest.write_bytes(img_response.read())

            file_uri = dest.as_uri()
            _cache_set("thumbnails", mod_id, file_uri)
            return (mod_id, file_uri)
        except Exception:
            pass
        return None

    def work(self):
        for _, future in self.completed_until_cancelled(self._fetch_one, self.mod_ids, self.CONCURRENT_REQUESTS):
            result = future.result()
            if result:
                self.thumbnailReady.emit(result[0], result[1])
        _save_cache()


class FetchModSupportWorker(RequestPoolWorker):
    modSupportReady = pyqtSignal("qint64", bool)

    CONCURRENT_REQUESTS = 5

    def __init__(self, mod_ids):
        super().__init__()
        self.mod_ids = mod_ids

    def _check_one(self, mod_id):
        cached = _cache_get("mod_support", mod_id)
        if cached is not None:
            return (mod_id, cached)
        try:
            url = f"https://gamebanana.com/apiv11/Sound/{mod_id}/ProfilePage"
            request = urllib.request.Request(url, headers={"User-Agent": GAMEBANANA_USER_AGENT})
            with open_url(request, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))

            requirements = data.get("_aRequirements", []) if isinstance(data, dict) else []
            for req_item in requirements:
                if isinstance(req_item, list) and req_item:
                    if req_item[0].lower() == APP_NAME.lower():
                        _cache_set("mod_support", mod_id, True)
                        return (mod_id, True)

            every_file_read = True
            files_data = data.get("_aFiles", []) if isinstance(data, dict) else []
            if isinstance(files_data, list):
                for file_entry in files_data:
                    # A check cut short is not cached, since the files left might hold the mod.
                    if self.is_cancelled():
                        return None
                    if isinstance(file_entry, dict):
                        file_id = file_entry.get("_idRow", 0)
                        has_mod = _archive_has_mod(file_id, self.mod_file_ext) if file_id else False
                        if has_mod:
                            _cache_set("mod_support", mod_id, True)
                            return (mod_id, True)
                        if has_mod is None:
                            every_file_read = False
            if every_file_read:
                _cache_set("mod_support", mod_id, False)
        except Exception as e:
            logger.error(f"Error checking mod support for {mod_id}: {e}")
        return (mod_id, False)

    def work(self):
        for _, future in self.completed_until_cancelled(self._check_one, self.mod_ids, self.CONCURRENT_REQUESTS):
            result = future.result()
            if result:
                self.modSupportReady.emit(result[0], result[1])
        _save_cache()


def _open_archive(path):
    suffix = path.suffix.lower()
    if suffix == ".zip":
        zip_file = zipfile.ZipFile(path, "r")
        return zip_file, lambda: zip_file.namelist(), lambda name: zip_file.read(name)
    elif suffix == ".rar":
        unrar_path = _find_bundled_unrar()
        if unrar_path:
            rarfile.UNRAR_TOOL = unrar_path
        try:
            rarfile.tool_setup(force=True)
            rar_file = rarfile.RarFile(path, "r")
        except Exception as e:
            if "RarCannotExec" in type(e).__name__ or "Cannot find working tool" in str(e):
                raise RuntimeError(
                    localized("Cannot extract .rar files: UnRAR not found.\nPlease reinstall XXAR, or ask the mod author to provide a .zip.")
                )
            raise
        return rar_file, lambda: rar_file.namelist(), lambda name: rar_file.read(name)
    elif suffix in (".7z", ".7zip"):
        seven_zip_file = py7zr.SevenZipFile(path, "r")
        names = seven_zip_file.getnames()

        def read_7z(name):
            with tempfile.TemporaryDirectory() as temp_dir:
                with py7zr.SevenZipFile(path, "r") as archive:
                    archive.extract(path=temp_dir, targets=[name])
                file_path = Path(temp_dir) / name
                with open(file_path, "rb") as f:
                    return f.read()
        return seven_zip_file, lambda: names, read_7z
    else:
        raise RuntimeError(localized("Unsupported archive format: %1", suffix))


class InstallModWorker(BaseWorker):
    finished = pyqtSignal(bool, str)
    multipleFound = pyqtSignal(list)

    def __init__(self, archive_path, chosen_mod=None, gamebanana_id=0, download_url="", item_type="Sound", game_id=None):
        super().__init__()
        self.archive_path = Path(archive_path)
        self.chosen_mod = chosen_mod
        self.gamebanana_id = gamebanana_id
        self.download_url = download_url
        self.item_type = item_type
        self.game_id = game_id

    def work(self):
        try:
            mod_file_ext = get_game(self.game_id).mod_file_ext
            archive, namelist_fn, read_fn = _open_archive(self.archive_path)
            with archive:
                all_names = namelist_fn()
                mod_entries = [name for name in all_names if name.lower().endswith(mod_file_ext)]

            if not mod_entries:
                self.finished.emit(False, localized("No %1 files found in the downloaded archive", mod_file_ext))
                return

            if self.chosen_mod is None and len(mod_entries) > 1:
                self.multipleFound.emit(mod_entries)
                return

            target = self.chosen_mod if self.chosen_mod else mod_entries[0]

            temp_dir = get_temp_dir() / "gamebanana_install"
            temp_dir.mkdir(parents=True, exist_ok=True)
            extract_path = temp_dir / Path(target).name

            archive, _, read_fn = _open_archive(self.archive_path)
            with archive:
                data = read_fn(target)
            with open(extract_path, "wb") as f:
                f.write(data)

            manager = ModPackageManager(game_id=self.game_id)
            result = manager.install_mod(extract_path)

            if result is None:
                self.finished.emit(False, localized("A newer version of this mod is already installed"))
            else:
                if self.gamebanana_id or self.download_url:
                    mod_uuid = result["uuid"]
                    if self.gamebanana_id:
                        manager.mod_config["installed_mods"][mod_uuid]["metadata"]["gamebanana_id"] = self.gamebanana_id
                        manager.mod_config["installed_mods"][mod_uuid]["metadata"]["gamebanana_item_type"] = self.item_type
                    if self.download_url:
                        manager.mod_config["installed_mods"][mod_uuid]["metadata"]["gamebanana_download_url"] = self.download_url
                        manager.mod_config["installed_mods"][mod_uuid]["metadata"]["gamebanana_chosen_mod"] = target
                        total = _cache.get("mod_totals_by_url", {}).get(self.download_url)
                        if total and total > 1:
                            manager.mod_config["installed_mods"][mod_uuid]["metadata"]["gamebanana_mod_total"] = total
                    manager.save_config()
                if result["replaced"]:
                    self.finished.emit(True, localized("Updated: %1 v%2", result["mod_name"], result["version"]))
                else:
                    self.finished.emit(True, localized("Installed: %1 v%2", result["mod_name"], result["version"]))

        except Exception as e:
            logger.exception("Install failed")
            self.finished.emit(False, str(e))


class DownloadModWorker(RequestPoolWorker):
    progress = pyqtSignal(int)
    finished = pyqtSignal(bool, str)

    def __init__(self, download_url, save_path):
        super().__init__()
        self.download_url = download_url
        self.save_path = Path(save_path)

    def work(self):
        try:
            logger.info(f"Downloading: {self.download_url}")
            if not self.result_until_cancelled(self._download):
                return
            logger.info(f"Download complete: {self.save_path}")
            self.finished.emit(True, str(self.save_path))

        except Exception as e:
            logger.exception("Download failed")
            self.finished.emit(False, str(e))

    def _download(self):
        request = urllib.request.Request(self.download_url)
        request.add_header("User-Agent", GAMEBANANA_USER_AGENT)

        with open_url(request, timeout=30) as response:
            total_size = int(response.headers.get("Content-Length", 0))
            downloaded = 0

            self.save_path.parent.mkdir(parents=True, exist_ok=True)

            with open(self.save_path, "wb") as f:
                while True:
                    if self.is_cancelled():
                        return False
                    chunk = response.read(8192)
                    if not chunk:
                        if downloaded < total_size:
                            raise ConnectionError(localized("the connection closed before the end of the file"))
                        return True

                    f.write(chunk)
                    downloaded += len(chunk)

                    if total_size > 0:
                        progress = int((downloaded / total_size) * 100)
                        self.progress.emit(progress)


class GameBananaBridge(QObject):
    modsLoaded = pyqtSignal("QVariantList")
    totalModsCount = pyqtSignal(int)
    modDetailsLoaded = pyqtSignal("QVariant")
    downloadProgress = pyqtSignal(int)
    downloadComplete = pyqtSignal(str)
    nonNativeDownloadComplete = pyqtSignal(str)
    errorOccurred = pyqtSignal(str, str)
    loadingStateChanged = pyqtSignal(bool)
    thumbnailUpdated = pyqtSignal("qint64", str)
    modSupportUpdated = pyqtSignal("qint64", bool)
    installComplete = pyqtSignal(str)
    multipleModsFound = pyqtSignal("QVariantList", str)
    activeDownloadChanged = pyqtSignal(str, bool)
    installedModsChanged = pyqtSignal("QVariantList")
    previewFetched = pyqtSignal(str, str, str)

    def __init__(self):
        super().__init__()
        self._workers = WorkerRegistry("gamebanana")
        self._thumb_queue = []
        self._thumb_inflight = set()
        self.current_page = 1
        self.current_sort = "default"
        self._install_queue = []
        game_write_state().busyChanged.connect(self._start_next_install)
        self._current_download = ()
        self._chooser_downloads = {}
        self._preview_files = {}
        self._mod_item_types = {}
        self._fetch_seq = 0
        self._pending_fetch_count = 0
        self._combined_mods = []
        self._sound_mod_ids = []
        self._total_sound_mods = 0
        self._active_game_id = DEFAULT_GAME_ID
        self._active_gamebanana_game_id = get_game(DEFAULT_GAME_ID).gamebanana_game_id
        for folder in ("gamebanana_downloads", "gamebanana_install"):
            shutil.rmtree(get_temp_dir() / folder, ignore_errors=True)

    def _cancel_fetch_pipeline(self):
        # Cooperative cancel; the workers drop their results via is_cancelled() instead of being terminated.
        # The next number marks as stale a result the cancelled fetch had already sent.
        for name in ("fetch", "misc_fetch", "mod_support"):
            self._workers.cancel(f"{name}:{self._fetch_seq}")
        self._fetch_seq += 1
        self._pending_fetch_count = 0
        self._combined_mods = []
        self._sound_mod_ids = []
        self._total_sound_mods = 0

    @pyqtSlot("qint64", str)
    def _forward_thumbnail(self, mod_id, url):
        # Re-emit on the GUI thread instead of letting the worker thread fire the GUI-facing signal.
        self.thumbnailUpdated.emit(mod_id, url)

    @pyqtSlot("qint64", bool)
    def _forward_mod_support(self, mod_id, supported):
        self.modSupportUpdated.emit(mod_id, supported)

    @pyqtSlot(int)
    def _forward_download_progress(self, percent):
        self.downloadProgress.emit(percent)

    def set_active_game(self, game_id, reload=False):
        resolved_gb_id = get_game(game_id).gamebanana_game_id
        if (
            game_id == self._active_game_id
            and resolved_gb_id == self._active_gamebanana_game_id
        ):
            return False

        self._cancel_fetch_pipeline()
        self.loadingStateChanged.emit(False)
        self.current_page = 1
        self._mod_item_types = {}
        self.modsLoaded.emit([])
        self.totalModsCount.emit(0)

        self._active_game_id = game_id
        self._active_gamebanana_game_id = resolved_gb_id
        logger.info(f"Active game set to '{self._active_game_id}' "
            f"(Generic_Game={self._active_gamebanana_game_id})")

        if reload:
            self.refresh()
        return True

    @pyqtSlot("qint64")
    def fetchThumbnail(self, mod_id):
        if not load_settings().get("enable_gb_thumbnails", False):
            return

        cached = _cache_get("thumbnails", mod_id)
        if cached and cached.startswith("file://"):
            if Path(QUrl(cached).toLocalFile()).exists():
                self.thumbnailUpdated.emit(mod_id, cached)
                return

        if mod_id not in self._thumb_queue and mod_id not in self._thumb_inflight:
            self._thumb_queue.append(mod_id)
            self._maybe_start_thumb_worker()

    def _maybe_start_thumb_worker(self):
        if self._workers.is_running("thumb"):
            return
        if not self._thumb_queue:
            return

        batch = self._thumb_queue[:5]
        self._thumb_queue = self._thumb_queue[5:]
        for mod_id in batch:
            self._thumb_inflight.add(mod_id)
        worker = FetchThumbnailsWorker(batch)
        worker.thumbnailReady.connect(self._forward_thumbnail)
        worker.finished.connect(self._on_thumb_batch_done)
        self._workers.start("thumb", worker)

    def _on_thumb_batch_done(self):
        self._thumb_inflight.clear()
        self._maybe_start_thumb_worker()

    @pyqtSlot(int, str)
    def fetchMods(self, page=1, sort="default"):
        # The latest request wins: a page, sort or game asked for while a fetch runs replaces that fetch.
        self._cancel_fetch_pipeline()
        sequence = self._fetch_seq
        self.current_page = page
        self.current_sort = sort
        self._pending_fetch_count = 2
        self.loadingStateChanged.emit(True)

        fetch_worker = FetchModsWorker(
            page,
            per_page=50,
            sort=sort,
            gamebanana_game_id=self._active_gamebanana_game_id,
        )
        fetch_worker.finished.connect(lambda success, data: self._on_sound_mods_partial(sequence, success, data))
        self._workers.start(f"fetch:{sequence}", fetch_worker)

        misc_fetch_worker = FetchMiscModsWorker(
            page,
            per_page=50,
            sort=sort,
            gamebanana_game_id=self._active_gamebanana_game_id,
        )
        misc_fetch_worker.finished.connect(lambda success, data: self._on_misc_mods_partial(sequence, success, data))
        self._workers.start(f"misc_fetch:{sequence}", misc_fetch_worker)

    def _on_sound_mods_partial(self, sequence, success, data):
        if sequence != self._fetch_seq:
            return
        if success:
            mods, total_count = data if isinstance(data, tuple) else (data, 0)
            self._total_sound_mods = total_count
            for mod in mods:
                self._combined_mods.append(mod)
                self._mod_item_types[mod["id"]] = "Sound"
                self._sound_mod_ids.append(mod["id"])
        else:
            self.errorOccurred.emit(localized("Failed to Load Mods"), str(data))
            logger.error(f"Sound mods fetch failed: {data}")
        self._pending_fetch_count -= 1
        self._maybe_emit_combined()

    def _on_misc_mods_partial(self, sequence, success, data):
        if sequence != self._fetch_seq:
            return
        if success and isinstance(data, list):
            for mod in data:
                self._combined_mods.append(mod)
                self._mod_item_types[mod["id"]] = "Mod"
        elif not success:
            logger.error(f"Misc mods fetch failed: {data}")
        self._pending_fetch_count -= 1
        self._maybe_emit_combined()

    def _maybe_emit_combined(self):
        if self._pending_fetch_count > 0:
            return
        self._on_mods_fetched(True, self._combined_mods)

    def _on_mods_fetched(self, success, data):
        self.loadingStateChanged.emit(False)

        if success:
            self.modsLoaded.emit(data)
            self.totalModsCount.emit(self._total_sound_mods)
            logger.info(f"Loaded {len(data)} mods ({len(self._sound_mod_ids)} Sound + {len(data) - len(self._sound_mod_ids)} Misc {APP_NAME}), total Sound: {self._total_sound_mods}")

            if self._sound_mod_ids:
                worker = FetchModSupportWorker(self._sound_mod_ids)
                worker.modSupportReady.connect(self._forward_mod_support)
                self._workers.start(f"mod_support:{self._fetch_seq}", worker)
        else:
            self.errorOccurred.emit(localized("Failed to Load Mods"), str(data))
            logger.error(f"Failed to load mods: {data}")

    @pyqtSlot("qint64")
    def fetchModDetails(self, mod_id):
        if self._workers.is_running("details"):
            logger.info("Already fetching details")
            return

        self.loadingStateChanged.emit(True)

        item_type = self._mod_item_types.get(mod_id, "Sound")
        worker = FetchModDetailsWorker(mod_id, item_type)
        worker.finished.connect(self._on_details_fetched)
        self._workers.start("details", worker)

    def _on_details_fetched(self, success, data):
        self.loadingStateChanged.emit(False)

        if success:
            if not data:
                self.errorOccurred.emit(localized("Failed to Load Mod Details"), localized("Received empty response from GameBanana"))
                return

            mod_id = data.get("id", 0)
            if mod_id:
                for f in data.get("files", []):
                    url = f.get("download_url", "")
                    if url:
                        _cache_set("url_to_mod_id", url, mod_id)
                _save_cache()

            self.modDetailsLoaded.emit(data)
            logger.info(f"Loaded details for mod: {data.get('name', 'Unknown')}")
        else:
            self.errorOccurred.emit(localized("Failed to Load Mod Details"), str(data))
            logger.error(f"Failed to load mod details: {data}")

    @pyqtSlot(str)
    def fetchPreview(self, url):
        # Played from the disk: given the url, ffplay sends up to 14 requests, and GameBanana can take seconds to answer each.
        if url in self._preview_files:
            self.previewFetched.emit(url, self._preview_files[url], "")
            return

        save_path = get_temp_dir() / "gamebanana_downloads" / "previews" / Path(url).name
        worker = DownloadModWorker(url, save_path)
        worker.finished.connect(lambda success, result: self._on_preview_fetched(url, success, result))
        self._workers.start(f"preview:{url}", worker)

    def _on_preview_fetched(self, url, success, result):
        if success:
            self._preview_files[url] = result
            self.previewFetched.emit(url, result, "")
        else:
            self.previewFetched.emit(url, "", result)

    @pyqtSlot(str, str, str, "qint64")
    def downloadMod(self, download_url, filename, mod_name, mod_id=0):
        if self._workers.is_running("download"):
            self.errorOccurred.emit(localized("Download in Progress"), localized("Please wait for the current download to complete"))
            return

        temp_dir = get_temp_dir() / "gamebanana_downloads"
        save_path = temp_dir / filename

        item_type = self._mod_item_types.get(mod_id, "Sound")
        self._current_download = (mod_id, download_url, item_type, self._active_game_id)
        worker = DownloadModWorker(download_url, save_path)
        worker.progress.connect(self._forward_download_progress)
        worker.finished.connect(self._on_download_finished)
        self._workers.start("download", worker)
        self.activeDownloadChanged.emit(download_url, False)

        logger.info(f"Starting download: {mod_name}")

    @pyqtSlot(str, str)
    def downloadModToPath(self, download_url, filename):
        save_path = FileDialogs.get_save_file(
            title=localized("Save Mod File"),
            filter_str=localized("All Files (*)"),
            remember_key="gamebanana_download",
            default_filename=filename,
        )
        if not save_path:
            return

        if self._workers.is_running("download"):
            self.errorOccurred.emit(localized("Download in Progress"), localized("Please wait for the current download to complete"))
            return

        self._non_native_save_path = save_path
        worker = DownloadModWorker(download_url, save_path)
        worker.progress.connect(self._forward_download_progress)
        worker.finished.connect(self._on_non_native_download_finished)
        self._workers.start("download", worker)
        self.activeDownloadChanged.emit(download_url, False)

    def _on_non_native_download_finished(self, success, result):
        self.activeDownloadChanged.emit("", False)
        if success:
            self.nonNativeDownloadComplete.emit(result)
        else:
            self.errorOccurred.emit(localized("Download Failed"), result)

    def _on_download_finished(self, success, result):
        if success:
            self.downloadComplete.emit(result)
            logger.info(f"Download complete: {result}")
            self._run_install(result, None, *self._current_download)
        else:
            self.activeDownloadChanged.emit("", False)
            self.errorOccurred.emit(localized("Download Failed"), result)
            logger.error(f"Download error: {result}")

    def _run_install(self, archive_path, chosen_mod, gamebanana_id, download_url, item_type, game_id):
        self.activeDownloadChanged.emit(download_url, True)
        # A download can finish during a game write: the install waits in the queue until the lock is free.
        if self._workers.is_running("install") or game_lock_holder() is not None:
            self._install_queue.append((archive_path, chosen_mod, gamebanana_id, download_url, item_type, game_id))
            return
        self._start_install_worker(archive_path, chosen_mod, gamebanana_id, download_url, item_type, game_id)

    def _start_install_worker(self, archive_path, chosen_mod, gamebanana_id, download_url, item_type, game_id):
        worker = InstallModWorker(archive_path, chosen_mod, gamebanana_id, download_url, item_type, game_id)
        worker.finished.connect(self._on_install_finished)

        def _on_multiple_found(names):
            if download_url:
                _cache_set("mod_totals_by_url", download_url, len(names))
                _save_cache()
            self._chooser_downloads[archive_path] = (gamebanana_id, download_url, item_type, game_id)
            self.activeDownloadChanged.emit("", False)
            self.multipleModsFound.emit(names, archive_path)
        worker.multipleFound.connect(_on_multiple_found)
        self._workers.start("install", worker, holds_game_lock=True)

    @pyqtSlot(str, str)
    def installChosenMod(self, zip_path, mod_name):
        self._run_install(zip_path, mod_name, *self._chooser_downloads[zip_path])

    def _on_install_finished(self, success, message):
        if success:
            self.installComplete.emit(message)
            self.installedModsChanged.emit(self.getInstalledModNames())
            logger.info(f"Install complete: {message}")
        else:
            self.errorOccurred.emit(localized("Install Failed"), message)
            logger.error(f"Install error: {message}")

        # The next queued install starts on the next event-loop turn, once the finished worker has left the registry.
        # Started now, it would hit the double-start guard.
        if self._install_queue:
            QTimer.singleShot(0, self._start_next_install)
        else:
            self.activeDownloadChanged.emit("", False)

    def _start_next_install(self):
        if not self._install_queue or self._workers.is_running("install") or game_lock_holder() is not None:
            return
        self._start_install_worker(*self._install_queue.pop(0))

    @pyqtSlot(result="QVariantList")
    def getInstalledModNames(self):
        try:
            manager = ModPackageManager(game_id=self._active_game_id)
            return [
                mod["metadata"].get("name", "")
                for mod in manager.get_installed_mods()
                if mod["metadata"].get("name")
            ]
        except Exception:
            return []

    @pyqtSlot(result="QVariantList")
    def getInstalledModIds(self):
        try:
            manager = ModPackageManager(game_id=self._active_game_id)
            mod_ids = []
            for mod in manager.get_installed_mods():
                gamebanana_id = mod["metadata"].get("gamebanana_id")
                if gamebanana_id and gamebanana_id not in mod_ids:
                    mod_ids.append(gamebanana_id)
            return mod_ids
        except Exception:
            return []

    @pyqtSlot(result="QVariantList")
    def getInstalledDownloadUrls(self):
        try:
            manager = ModPackageManager(game_id=self._active_game_id)
            totals = dict(_cache.get("mod_totals_by_url", {}))
            mods_by_url = {}
            for mod in manager.get_installed_mods():
                url = mod["metadata"].get("gamebanana_download_url")
                chosen = mod["metadata"].get("gamebanana_chosen_mod")

                meta_total = mod["metadata"].get("gamebanana_mod_total")
                if url and meta_total and url not in totals:
                    totals[url] = meta_total
                if url:
                    if url not in mods_by_url:
                        mods_by_url[url] = []
                    if chosen and chosen not in mods_by_url[url]:
                        mods_by_url[url].append(chosen)
            fully_installed = []
            for url, installed in mods_by_url.items():
                total = totals.get(url)
                if total and total > 1:
                    if len(installed) >= total:
                        fully_installed.append(url)
                else:
                    fully_installed.append(url)
            return fully_installed
        except Exception:
            return []

    @pyqtSlot(result="QVariant")
    def getInstalledModsByUrl(self):
        try:
            manager = ModPackageManager(game_id=self._active_game_id)
            result = {}
            for mod in manager.get_installed_mods():
                url = mod["metadata"].get("gamebanana_download_url")
                chosen = mod["metadata"].get("gamebanana_chosen_mod")
                if url and chosen:
                    if url not in result:
                        result[url] = []
                    if chosen not in result[url]:
                        result[url].append(chosen)
            return result
        except Exception:
            return {}

    @pyqtSlot(result="QVariant")
    def getModTotalsByUrl(self):
        try:
            totals = dict(_cache.get("mod_totals_by_url", {}))
            for mod in ModPackageManager(game_id=self._active_game_id).get_installed_mods():
                url = mod["metadata"].get("gamebanana_download_url")
                total = mod["metadata"].get("gamebanana_mod_total")
                if url and total and url not in totals:
                    totals[url] = total
            return totals
        except Exception:
            return dict(_cache.get("mod_totals_by_url", {}))

    @pyqtSlot()
    def refresh(self):
        # A manual Refresh busts the volatile cache so badges/thumbnails/misc membership re-evaluate now.
        _cache_clear_volatile()
        self.fetchMods(self.current_page, self.current_sort)
