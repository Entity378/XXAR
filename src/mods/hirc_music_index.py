# Index of the WEMs a game plays as music, the only ones loop points and volume act on, with the pcks whose banks hold their MusicTracks.
# Built from StreamingAssets, reading only the HIRC chunk of each bank, and kept on disk until a pck changes.

import json
import struct
import threading

from src.settings.config_manager import get_cache_dir
from src.system.logger import get_logger
from src.wwise.hirc_replacement_patcher import music_track_source_ids
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)

MUSIC_INDEX_VERSION = 1

_loaded_indexes = {}
_lock = threading.Lock()


def load_music_track_pcks(game, streaming_root, cancel_event=None):
    # Maps each WEM a MusicTrack plays to the pcks, relative to the StreamingAssets root, whose banks hold those tracks.
    # A second caller waits for the build of the first instead of starting its own, and a cancelled build returns None.
    if not streaming_root or not streaming_root.exists():
        return {}
    pck_paths = sorted(path for path in streaming_root.rglob("*.pck") if not game.is_protected_pck(path.name))
    fingerprint = []
    for pck_path in pck_paths:
        stat = pck_path.stat()
        fingerprint.append([pck_path.relative_to(streaming_root).as_posix(), stat.st_size, stat.st_mtime_ns])
    with _lock:
        loaded_index = _loaded_indexes.get(str(streaming_root))
        if loaded_index is not None and loaded_index[0] == fingerprint:
            return loaded_index[1]
        cache_file = get_cache_dir() / "music_index" / f"{game.id}.json"
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = {}
        if cached.get("version") == MUSIC_INDEX_VERSION and cached.get("root") == str(streaming_root) and cached.get("fingerprint") == fingerprint:
            pck_keys_by_wem_id = {int(wem_id): pck_keys for wem_id, pck_keys in cached["pck_keys_by_wem_id"].items()}
        else:
            found_pck_keys = {}
            for pck_path in pck_paths:
                if cancel_event is not None and cancel_event.is_set():
                    return None
                pck_key = pck_path.relative_to(streaming_root).as_posix()
                try:
                    banks = PCKIndexer(str(pck_path)).build_index().get("banks") or []
                    with open(pck_path, "rb") as pck_file:
                        for bank in banks:
                            # Only the HIRC chunk is read, since DATA holds the audio.
                            hirc_chunk, position = b"", 0
                            while position + 8 <= bank["size"]:
                                pck_file.seek(bank["offset"] + position)
                                header = pck_file.read(8)
                                if len(header) < 8:
                                    break
                                chunk_size = struct.unpack_from("<I", header, 4)[0]
                                if header[:4] == b"HIRC":
                                    hirc_chunk = header + pck_file.read(chunk_size)
                                    break
                                position += 8 + chunk_size
                            for wem_id in music_track_source_ids(hirc_chunk):
                                found_pck_keys.setdefault(wem_id, set()).add(pck_key)
                except Exception as e:
                    logger.warning(f"[Music index] Skipping {pck_key}: {e}")
            pck_keys_by_wem_id = {wem_id: sorted(pck_keys) for wem_id, pck_keys in found_pck_keys.items()}
            logger.info(f"[Music index] {game.id}: {len(pck_keys_by_wem_id)} music WEMs")
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps({
                    "version": MUSIC_INDEX_VERSION, "root": str(streaming_root), "fingerprint": fingerprint,
                    "pck_keys_by_wem_id": {str(wem_id): pck_keys for wem_id, pck_keys in pck_keys_by_wem_id.items()},
                }), encoding="utf-8")
            except OSError as e:
                logger.warning(f"[Music index] Cache not saved: {e}")
        _loaded_indexes[str(streaming_root)] = (fingerprint, pck_keys_by_wem_id)
        return pck_keys_by_wem_id
