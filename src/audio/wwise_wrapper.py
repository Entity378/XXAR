import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from src.core.app_config import APP_VERSION
from src.core.config_manager import get_tools_dir
from src.core.logger import get_logger
from src.core.subprocess_utils import (
    IS_FLATPAK,
    IS_WINDOWS,
)
from src.core.subprocess_utils import HOST_SPAWN_KWARGS as _host_spawn_kwargs
from src.core.subprocess_utils import (
    get_bundled_resources_dir,
    is_frozen,
)

logger = get_logger(__name__)


# Wwise writes temp files in the project dir; bundle is read-only, so copy template to a writable per-user dir.
_BUNDLED_RESOURCE_DIR = get_bundled_resources_dir()

if IS_FLATPAK or is_frozen():
    # The copy is keyed by version because the conversion settings live inside the project.
    # An upgrade lands on a path that does not exist yet, so it re-copies and drops every older copy.
    _RESOURCE_DIR = get_tools_dir() / "wwise_project" / APP_VERSION
    _wproj = _RESOURCE_DIR / "WAVtoWEM" / "WAVtoWEM.wproj"
    src_wav = _BUNDLED_RESOURCE_DIR / "WAVtoWEM"
    if src_wav.exists() and not _wproj.exists():
        shutil.copytree(str(src_wav), str(_RESOURCE_DIR / "WAVtoWEM"), dirs_exist_ok=True)
        for stale_copy in _RESOURCE_DIR.parent.iterdir():
            if stale_copy != _RESOURCE_DIR:
                shutil.rmtree(stale_copy, ignore_errors=True)
else:
    _RESOURCE_DIR = _BUNDLED_RESOURCE_DIR


class WwiseConsole:

    def __init__(self, wwise_dir=None, project_path=None):

        if wwise_dir is None:
            wwise_dir = get_tools_dir() / "wwise"
        else:
            wwise_dir = Path(wwise_dir)

        self.wwise_dir = wwise_dir.resolve()

        self.wwise_console = self.wwise_dir / "WWIse/Authoring/x64/Release/bin/WwiseConsole.exe"
        self.is_windows = IS_WINDOWS
        if self.is_windows:
            self.wine_cmd = None
        elif IS_FLATPAK:
            # In Flatpak, call the host system's Wine via flatpak-spawn
            self.wine_cmd = self._detect_host_wine()
        else:
            wine = shutil.which('wine64') or shutil.which('wine')
            self.wine_cmd = [wine] if wine else None

        if project_path is None:
            self.project_path = _RESOURCE_DIR / "WAVtoWEM" / "WAVtoWEM.wproj"
        else:
            self.project_path = Path(project_path)

        self.project_path = self.project_path.resolve()

        self._ensure_project_structure()

    @staticmethod
    def _detect_host_wine():
        for name in ('wine64', 'wine'):
            try:
                result = subprocess.run(
                    ['flatpak-spawn', '--host', name, '--version'],
                    capture_output=True, timeout=5, **_host_spawn_kwargs,
                )
                if result.returncode == 0:
                    return ['flatpak-spawn', '--host', name]
                logger.warning(f"[WwiseConsole] Host probe for {name} exited with {result.returncode}")
            except Exception as e:
                logger.warning(f"[WwiseConsole] Host probe for {name} could not run: {e}")
        return None

    def is_installed(self):

        if self.is_windows:
            return self.wwise_console.exists()
        else:
            return self.wwise_console.exists() and self.wine_cmd is not None

    def _ensure_project_structure(self):

        if not self.project_path.exists():
            return

        project_root = self.project_path.parent
        # The bundle ships the project without Originals or .cache, so both are recreated here.
        required_dirs = [
            "GeneratedSoundBanks",
            "Originals",
            "Originals/ExternalSources",
            "Attenuations",
            "Conversion Settings",
            "Actor-Mixer Hierarchy"
        ]

        for d in required_dirs:
            folder = project_root / d
            if not folder.exists():
                folder.mkdir(parents=True, exist_ok=True)

    def _migrate_project(self):

        logger.info("Running one-time project migration...")
        try:
            if self.is_windows:
                cmd = [str(self.wwise_console), "migrate", str(self.project_path)]
            else:
                cmd = self.wine_cmd + [str(self.wwise_console), "migrate", str(self.project_path)]

            subprocess.run(cmd, capture_output=True, check=False, **_host_spawn_kwargs)
        except Exception as e:
            logger.warning(f"Migration warning: {e}")

    def _cleanup_wwise_artifacts(self, output_dir: Path):
        wsources = output_dir / "list.wsources"
        if wsources.exists():
            wsources.unlink()
        windows_dir = output_dir / "Windows"
        if windows_dir.exists() and windows_dir.is_dir():
            shutil.rmtree(windows_dir)

    def _create_wsources_file(self, wav_files, wav_dir: Path, output_path, adpcm=False):

        wav_dir_path = wav_dir.resolve()

        if self.is_windows:
            root_path = str(wav_dir_path)
        else:
            root_path = "Z:" + str(wav_dir_path).replace('/', '\\')

        root = ET.Element("ExternalSourcesList", {
            "SchemaVersion": "1",
            "Root": root_path
        })

        for wav_file in wav_files:
            wav_path = wav_file.resolve()

            filename = wav_path.name
            ET.SubElement(root, "Source", {
                "Path": filename,
                "Conversion": "ADPCM As Input" if adpcm else "Vorbis Quality High"
            })

        tree = ET.ElementTree(root)
        wsources_path = output_path / "list.wsources"
        tree.write(wsources_path, encoding="utf-8", xml_declaration=True)
        return wsources_path

    def convert_to_wem(self, wav_file: Path, output_dir=None, adpcm=False):
        wav_file = wav_file.resolve()
        if output_dir is None:
            output_dir = wav_file.parent
        result = self.batch_convert_to_wem([wav_file], output_dir, adpcm)
        if not result:
            raise RuntimeError(f"WEM file not created from {wav_file.name}")
        return result[0]

    def batch_convert_to_wem(self, wav_files, output_dir: Path, adpcm=False):
        output_dir = output_dir.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)

        wav_paths = [f.resolve() for f in wav_files]
        if not wav_paths:
            return []

        logger.info(f"\nProcessing {len(wav_paths)} files...")

        # Wwise convert-external-source resolves Source paths against a single Root in the .wsources
        by_parent: dict[Path, list[Path]] = {}
        for w in wav_paths:
            by_parent.setdefault(w.parent, []).append(w)

        converted = []
        for parent, group in by_parent.items():
            self._run_wwise_batch(group, parent, output_dir, adpcm)
            # Wwise writes WEMs into output_dir/Windows/<name>.wem (platform subfolder)
            converted.extend(self._collect_wems(group, output_dir))
            self._cleanup_wwise_artifacts(output_dir)

        return converted

    def _run_wwise_batch(self, wav_files, wav_dir, output_dir, adpcm=False):
        wsources_path = self._create_wsources_file(wav_files, wav_dir, output_dir, adpcm)

        if self.is_windows:
            cmd = [
                str(self.wwise_console), "convert-external-source",
                str(self.project_path),
                "--source-file", str(wsources_path),
                "--output", str(output_dir),
            ]
        else:
            cmd = self.wine_cmd + [
                str(self.wwise_console), "convert-external-source",
                str(self.project_path),
                "--source-file", "Z:" + str(wsources_path).replace('/', '\\'),
                "--output", "Z:" + str(output_dir).replace('/', '\\'),
            ]

        logger.info(f"[WwiseConsole] Running: {' '.join(cmd)}")
        proc = subprocess.run(cmd, capture_output=True, text=True, **_host_spawn_kwargs)
        if proc.returncode != 0:
            detail = (proc.stdout + proc.stderr).strip() or f"WwiseConsole exited with code {proc.returncode}"
            logger.error(f"[WwiseConsole] Batch failed: {detail}")
        else:
            if proc.stdout:
                logger.info(f"[WwiseConsole] {proc.stdout}")
            if proc.stderr:
                logger.warning(f"[WwiseConsole] {proc.stderr}")

    def _collect_wems(self, wav_files, output_dir):
        project_cache = self.project_path.parent / ".cache"
        found = []
        for wav in wav_files:
            wem_file = output_dir / wav.with_suffix(".wem").name
            if not wem_file.exists():
                # Wwise normally writes here:
                for p in output_dir.rglob(wem_file.name):
                    if p != wem_file:
                        shutil.copy(p, wem_file)
                        break
            if not wem_file.exists() and project_cache.exists():
                # Some Wwise versions stash output under the project .cache/ dir.
                for p in project_cache.rglob(wem_file.name):
                    shutil.copy(p, wem_file)
                    break
            if wem_file.exists():
                found.append(wem_file)
            else:
                logger.error(f"[X] Failed: {wav.name}")
        return found


def main():
    if len(sys.argv) < 2:
        logger.info("Usage: python wwise_wrapper.py <input.wav or folder> [output_folder]")
        sys.exit(1)

    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2]) if len(sys.argv) > 2 else None

    wwise = WwiseConsole()

    if input_path.is_file():
        wwise.convert_to_wem(input_path, output_path)
    elif input_path.is_dir():
        wavs = list(input_path.glob("*.wav"))
        if not output_path:
            output_path = input_path / "wem"
        wwise.batch_convert_to_wem(wavs, output_path)


if __name__ == "__main__":
    main()
