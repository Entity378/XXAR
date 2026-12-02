import shlex
from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

DEFAULT_THEME_NAME = "default"

@dataclass(frozen=True)
class ConsoleCommand:
    description: str
    run: Callable[[list], None]


def split_command_line(command_line: str) -> list:
    lexer = shlex.shlex(command_line, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return list(lexer)


class ConsoleBridge(QObject):
    linesChanged = pyqtSignal()
    historyChanged = pyqtSignal()

    def __init__(self, ui_theme_bridge, parent=None):
        super().__init__(parent)
        self._ui_theme_bridge = ui_theme_bridge
        self._lines = []
        self._history = []
        self._commands = {
            "clear": ConsoleCommand("Clears console", self._run_clear),
            "dbg": ConsoleCommand("Debug", self._run_debug),
            "help": ConsoleCommand("Lists commands", self._run_help),
        }
        self._debug_commands = {
            "theme": self._run_debug_theme,
        }

    @pyqtProperty("QVariant", notify=linesChanged)
    def lines(self):
        return self._lines

    @pyqtProperty("QVariant", notify=historyChanged)
    def history(self):
        return self._history

    @pyqtSlot(str)
    def run(self, command_line):
        if not command_line.strip():
            return
        self._remember(command_line)
        self._add_line("command", command_line)
        try:
            words = split_command_line(command_line)
        except ValueError:
            self.print_error("A quotation mark is not closed.")
        else:
            self._run_command(words[0], words[1:])
        self.linesChanged.emit()

    def print_output(self, text, label=""):
        self._add_line("output", text, label)

    def print_error(self, text):
        self._add_line("error", text)

    def _add_line(self, kind, text, label=""):
        self._lines.append({"kind": kind, "label": label, "text": text})

    def _remember(self, command_line):
        if self._history[-1:] != [command_line]:
            self._history.append(command_line)
            self.historyChanged.emit()

    def _run_command(self, name, arguments):
        command = self._commands.get(name.lower())
        if command is None:
            self.print_error(f"Unknown command: {name}")
            return
        command.run(arguments)

    def _run_clear(self, arguments):
        self._lines.clear()

    def _run_help(self, arguments):
        listed_commands = {name: command for name, command in self._commands.items() if command.description}
        width = max(len(name) for name in listed_commands) + 1
        for name, command in sorted(listed_commands.items()):
            self.print_output(command.description, label=name.ljust(width))

    def _run_debug(self, arguments):
        run_debug_command = self._debug_commands.get(arguments[0].lower()) if arguments else None
        if run_debug_command is None:
            self.print_error( "Invalid debug command")
            return
        run_debug_command(arguments[1:])

    def _run_debug_theme(self, arguments):
        theme_name = arguments[0].lower() if arguments else ""
        if not theme_name or not self._ui_theme_bridge.setCustomTheme("" if theme_name == DEFAULT_THEME_NAME else theme_name):
            self.print_error("Invalid theme parameter")
            return
        self.print_output(f"Theme set to {theme_name}")
