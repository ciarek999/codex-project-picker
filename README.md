# Codex Project Picker for Windows

An unofficial, local-only project switcher for Codex Desktop. Search by
**Project**, **Project or chat**, or **Chat**. Chat-only search lists every
project with a matching chat title and shows its matching chats.
Double-click a chat to open it without creating a new one, or use
**Open folder** to open the selected project in Windows File Explorer.
Projects are sorted by the latest update to their chats by default. Switch to
**Name** for alphabetical order, or click **Refresh** to reload the index.

## Run

Use Windows with Codex Desktop and Python 3.10 or later with Tkinter
(included in the standard Windows Python installer). No pip packages are needed.
Double-click **codex_project_picker.pyw** for English or **selektor_codex.pyw**
for Polish. Both launchers use the same code; keep them together. From a terminal,
use **--lang en** or **--lang pl** to choose the interface language explicitly:

    python codex_project_picker.pyw --lang en

The picker uses the local Codex home directory (%USERPROFILE%\.codex or the
directory set by CODEX_HOME). Use --codex-home PATH to override it, or --check
to print the number of indexed projects and chats.

## Privacy and compatibility

The picker reads the local project catalog and opens the local SQLite database
in read-only mode. It displays project paths and chat titles but does not read
chat messages, send data over the network, or modify Codex's project settings.
Opening a chat hands its ID to the installed Codex app via a local Codex link.
Archived chats and remote projects are not shown.

The catalog and database are internal app formats and may change with
Codex updates. This is a community utility, not an OpenAI product.

## Test

Run **python -B -m unittest -v** on Windows. The tests use a synthetic Codex
profile and mock the Windows link handler; they do not touch your profile.

## Po polsku

Uruchom **selektor_codex.pyw** dwuklikiem. Wybierz **Projekt**, **Projekt lub
czat** albo **Czat**. Tryb **Czat** pokazuje wszystkie projekty z pasującym
tytułem czatu, a po prawej wyświetla tylko pasujące czaty. Kliknij dwukrotnie
czat, aby otworzyć go w Codexie, albo użyj **Otwórz folder**, aby otworzyć folder
projektu w Eksploratorze Windows. Domyślne sortowanie to **Ostatnia
aktywność**; można przełączyć je na **Nazwa**. Selektor czyta lokalne metadane
Codexa bez ich modyfikowania i nie wysyła ich do internetu.
