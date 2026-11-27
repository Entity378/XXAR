import re

from PyQt6.QtCore import QCoreApplication


def translatable(text):
    # Marks a text stored as data for the translation files; localized(text) translates it where it is shown.
    return text


def localized(text, *values):
    # The text in the user's language with %1, %2 and so on filled in one pass, so a value that holds "%2" is left as it is.
    translated = QCoreApplication.translate("Application", text)
    return re.sub(r"%(\d+)", lambda match: str(values[int(match.group(1)) - 1]) if 0 < int(match.group(1)) <= len(values) else match.group(0), translated)
