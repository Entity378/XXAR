XXAR Translations

.ts files are the translation sources (Qt Linguist XML) and .qm files the compiled ones the app loads.
Every text uses the "Application" context.

Marking text:
  QML:     qsTranslate("Application", "Text %1").replace("%1", value)
  Python:  localized("Text %1", value), from src/system/localization.py
  Text stored as data and shown later (a tab name, a label in a registry): translatable("Text") where it is
  defined, localized(name) where it is shown.
  A value goes in a placeholder (%1, %2…), never glued to the text, so a translation can move it.
  A count or a state is never a word passed into a sentence: singular and plural are two texts, and so is each
  state ("Merge mode enabled" / "Merge mode disabled").

Tools:
  lupdate and lrelease come with Qt 6 (qt6-tools on Arch, qt6-l10n-tools on Debian). On Windows they come with
  PySide6, best kept out of the app's own Python:
    python -m venv qt-tools
    qt-tools\Scripts\pip install pyside6-essentials
  then put qt-tools\Lib\site-packages\PySide6 on PATH.

Updating the .ts files after code changes:
  python scripts/fix_translations.py
  It runs lupdate on the QML, adds every localized(), translatable() and QCoreApplication.translate("Application", …)
  text of src/, keeps the existing translations and drops the texts the code no longer has. New texts come in
  with type="unfinished": translate them and remove the attribute.

Compiling:
  python scripts/release_translations.py

Adding a language:
  1. Copy xxar_en.ts to xxar_XX.ts (XX = language code) and set language="XX_YY" in it.
  2. Translate every <translation> and remove type="unfinished".
  3. Compile, then add the language to SUPPORTED_LANGUAGES in src/gui/bridges/translation_manager.py.
