from contextlib import closing
import json
import os
from pathlib import Path
import runpy
import sqlite3
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch
from uuid import UUID


picker = runpy.run_path(str(Path(__file__).with_name("codex_project_picker.pyw")))
ALPHA, ZETA, ARCHIVED = (str(UUID(int=n)) for n in (1, 2, 3))


class PickerTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="@CDX@_picker_test_")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        catalog = {
            "local-projects": {
                "alpha": {"name": "Alpha", "rootPaths": [r"C:\Demo\Alpha"]},
                "empty": {"name": "Empty", "rootPaths": [r"C:\Demo\Empty"]},
                "zeta": {"name": "Z\u00e9ta", "rootPaths": [r"C:\Demo\Zeta"]},
            },
            "thread-project-assignments": {
                ZETA: {"projectKind": "local", "projectId": "zeta"},
            },
        }
        (self.home / ".codex-global-state.json").write_text(
            json.dumps(catalog), encoding="utf-8"
        )
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("CREATE TABLE threads (id, cwd, title, updated_at, archived)")
            db.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?)", [
                (ALPHA, r"\\?\C:\Demo\Alpha\work", "Alpha chat", 10, 0),
                (ZETA, r"C:\Demo\DifferentRoot", "Zeta chat", 20, 0),
                (ARCHIVED, r"C:\Demo\Alpha", "Archived chat", 30, 1),
            ])

    def test_index(self):
        projects, chats = picker["load_index"](self.home)
        self.assertEqual([p.id for p in projects], ["alpha", "empty", "zeta"])
        self.assertEqual({key: [c.id for c in value] for key, value in chats.items()},
                         {"alpha": [ALPHA], "zeta": [ZETA]})

    def test_sqlite_projects_merge_with_legacy_catalog(self):
        sqlite_chat = str(UUID(int=4))
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("CREATE TABLE projects (id, name)")
            db.execute("CREATE TABLE project_roots (project_id, path, position)")
            db.executemany("INSERT INTO projects VALUES (?, ?)", [
                ("db-alpha", "Alpha"), ("db-new", "New project"),
            ])
            db.executemany("INSERT INTO project_roots VALUES (?, ?, ?)", [
                ("db-alpha", r"\\?\C:\Demo\Alpha", 0),
                ("db-new", r"D:\Demo\New", 0),
            ])
            db.execute("ALTER TABLE threads ADD COLUMN project_id TEXT")
            db.execute("UPDATE threads SET project_id = ? WHERE id = ?", ("db-alpha", ALPHA))
            db.execute("INSERT INTO threads VALUES (?, ?, ?, ?, ?, NULL)",
                       (sqlite_chat, r"D:\Demo\New\work", "Existing chat", 40, 0))

        projects, chats = picker["load_index"](self.home)
        self.assertEqual([p.id for p in projects], ["alpha", "empty", "db-new", "zeta"])
        self.assertEqual([c.id for c in chats["alpha"]], [ALPHA])
        self.assertEqual([c.id for c in chats["db-new"]], [sqlite_chat])

    def test_search_sort_and_open(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        app = picker["Selector"](root, self.home, language="pl")
        root.update()
        self.assertEqual(root.title(), "Selektor projekt\u00f3w Codex")
        self.assertEqual(app.project_view.heading("title", "text"), "Projekty")
        self.assertEqual(app.project_view.get_children(), ("zeta", "alpha", "empty"))
        app.sort_mode.set("name")
        self.assertEqual(app.project_view.get_children(), ("alpha", "empty", "zeta"))
        self.assertEqual(app.project_view.selection(), ("zeta",))
        app.query.set("zeta")
        root.update()
        self.assertEqual(app.project_view.get_children(), ("zeta",))
        self.assertEqual(app.chat_view.get_children(), (ZETA,))
        with patch.object(os, "startfile") as launch:
            app.open_chat(ZETA)
            launch.assert_called_once_with(f"codex://threads/{ZETA}")

    def test_search_modes_and_folder_in_both_languages(self):
        empty_path = r"C:\Demo\Empty"
        for language, folder_label in (("en", "Open folder"), ("pl", "Otw\u00f3rz folder")):
            with self.subTest(language=language):
                root = tk.Tk()
                root.withdraw()
                try:
                    app = picker["Selector"](root, self.home, language=language)
                    root.update()
                    app.query.set("chat")
                    self.assertFalse(app.project_view.get_children())
                    app.search_mode.set("either")
                    self.assertEqual(app.project_view.get_children(), ("zeta", "alpha"))
                    app.search_mode.set("chat")
                    app.query.set("alpha")
                    self.assertEqual(app.project_view.get_children(), ("alpha",))
                    self.assertEqual(app.chat_view.get_children(), (ALPHA,))
                    app.query.set("empty")
                    self.assertFalse(app.project_view.get_children())
                    app.search_mode.set("either")
                    self.assertEqual(app.project_view.get_children(), ("empty",))
                    self.assertFalse(app.chat_view.get_children())
                    self.assertEqual(app.folder_button.cget("text"), folder_label)
                    with patch.object(os.path, "isdir", return_value=True), \
                            patch.object(os, "startfile") as launch:
                        app.folder_button.invoke()
                        launch.assert_called_once_with(empty_path)
                finally:
                    root.destroy()


if __name__ == "__main__":
    unittest.main()
