import subprocess
from pathlib import Path

from PyQt6.QtWidgets import QFileDialog

from src.settings.path_memory import get_last_dir, save_last_dir
from src.system.logger import get_logger
from src.system.subprocess_utils import IS_LINUX, clean_child_env

logger = get_logger(__name__)


class FileDialogs:
    @staticmethod
    def _is_linux():
        return IS_LINUX

    @staticmethod
    def _zenity_available():

        try:
            subprocess.run(
                ["zenity", "--version"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                env=clean_child_env(),
            )
            return True
        except (FileNotFoundError, subprocess.CalledProcessError):
            return False
        except Exception as e:
            logger.error(f"Zenity check error: {e}")
            return False

    @staticmethod
    def _run_zenity(args):

        try:
            command = ["zenity"] + args
            result = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env=clean_child_env(),
            )
            if result.returncode == 0:
                return (True, result.stdout.strip())
            return (True, None)
        except Exception as e:
            logger.error(f"Native dialog error: {e}")
            return (False, None)

    @staticmethod
    def _parse_qt_filters(filter_str):

        zenity_args = []
        if not filter_str:
            return zenity_args

        filters = filter_str.split(";;")
        for f in filters:
            f = f.strip()
            if not f:
                continue

            if "(" in f and ")" in f:
                name = f.split("(")[0].strip()
                patterns = f.split("(")[1].split(")")[0]
                zenity_args.append(f"--file-filter={name} | {patterns}")
            else:

                zenity_args.append(f"--file-filter={f} | {f}")

        return zenity_args

    @staticmethod
    def _resolve_start_dir(start_dir, remember_key, default_filename=None):
        if remember_key:
            remembered = get_last_dir(remember_key, fallback=None)
            if remembered:
                if default_filename:
                    return str(Path(remembered) / default_filename)
                return remembered
        return start_dir or ""

    @staticmethod
    def get_open_file(title="Open File", start_dir=None, filter_str="", remember_key=None):
        start_dir = FileDialogs._resolve_start_dir(start_dir, remember_key)

        if FileDialogs._is_linux() and FileDialogs._zenity_available():
            args = ["--file-selection", f"--title={title}"]
            if start_dir:
                args.append(f"--filename={start_dir}/")

            args.extend(FileDialogs._parse_qt_filters(filter_str))

            success, chosen = FileDialogs._run_zenity(args)
            if success:
                path = chosen if chosen else ""
                if path and remember_key:
                    save_last_dir(remember_key, path)
                return path

        path, _ = QFileDialog.getOpenFileName(None, title, start_dir or "", filter_str)
        if path and remember_key:
            save_last_dir(remember_key, path)
        return path

    @staticmethod
    def get_open_files(title="Select Files", start_dir=None, filter_str="", remember_key=None):
        start_dir = FileDialogs._resolve_start_dir(start_dir, remember_key)

        if FileDialogs._is_linux() and FileDialogs._zenity_available():
            args = [
                "--file-selection",
                "--multiple",
                "--separator=|",
                f"--title={title}",
            ]
            if start_dir:
                args.append(f"--filename={start_dir}/")

            args.extend(FileDialogs._parse_qt_filters(filter_str))

            success, chosen = FileDialogs._run_zenity(args)
            if success:
                paths = chosen.split("|") if chosen else []
                if paths and remember_key:
                    save_last_dir(remember_key, paths[0])
                return paths

        paths, _ = QFileDialog.getOpenFileNames(
            None, title, start_dir or "", filter_str
        )
        if paths and remember_key:
            save_last_dir(remember_key, paths[0])
        return paths

    @staticmethod
    def get_directory(title="Select Directory", start_dir=None, remember_key=None):
        start_dir = FileDialogs._resolve_start_dir(start_dir, remember_key)

        if FileDialogs._is_linux() and FileDialogs._zenity_available():
            args = ["--file-selection", "--directory", f"--title={title}"]
            if start_dir:
                args.append(f"--filename={start_dir}/")

            success, chosen = FileDialogs._run_zenity(args)
            if success:
                path = chosen if chosen else ""
                if path and remember_key:
                    save_last_dir(remember_key, path)
                return path

        path = QFileDialog.getExistingDirectory(None, title, start_dir or "")
        if path and remember_key:
            save_last_dir(remember_key, path)
        return path

    @staticmethod
    def get_save_file(title="Save File", start_dir=None, filter_str="", remember_key=None, default_filename=None):
        # Save dialogs receive a full path; if remember_key is set, split into remembered dir + filename.
        if remember_key and start_dir and not default_filename:
            try:
                p = Path(start_dir)
                if p.suffix or not p.is_dir():
                    default_filename = p.name
            except Exception:
                pass
        start_dir = FileDialogs._resolve_start_dir(start_dir, remember_key, default_filename)

        if FileDialogs._is_linux() and FileDialogs._zenity_available():
            args = [
                "--file-selection",
                "--save",
                "--confirm-overwrite",
                f"--title={title}",
            ]
            if start_dir:
                args.append(f"--filename={start_dir}")

            args.extend(FileDialogs._parse_qt_filters(filter_str))

            success, chosen = FileDialogs._run_zenity(args)
            if success:
                path = chosen if chosen else ""
                if path and remember_key:
                    save_last_dir(remember_key, path)
                return path

        path, _ = QFileDialog.getSaveFileName(None, title, start_dir or "", filter_str)
        if path and remember_key:
            save_last_dir(remember_key, path)
        return path
