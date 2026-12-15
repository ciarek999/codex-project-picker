import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
import json
import ntpath
import os
from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk
import unicodedata
from uuid import UUID


POLISH = {
    "Codex Project Picker": "Selektor projekt\u00f3w Codex",
    "Search:": "Szukaj:",
    "Search in:": "Szukaj w:",
    "Project": "Projekt",
    "Project or chat": "Projekt lub czat",
    "Chat": "Czat",
    "Open folder": "Otw\u00f3rz folder",
    "Could not open project folder": "Nie mo\u017cna otworzy\u0107 folderu projektu",
    "Refresh": "Od\u015bwie\u017c",
    "Sort by:": "Sortuj wg:",
    "Recent activity": "Ostatnia aktywno\u015b\u0107",
    "Name": "Nazwa",
    "Projects": "Projekty",
    "Chats": "Czaty",
    "Existing chats": "Istniej\u0105ce czaty",
    "Last updated": "Ostatnia zmiana",
    "Open chat": "Otw\u00f3rz czat",
    "Could not refresh projects.": "Nie uda\u0142o si\u0119 od\u015bwie\u017cy\u0107 listy.",
    "Could not open chat": "Nie mo\u017cna otworzy\u0107 czatu",
    "Local projects: {visible} of {total}": "Projekty lokalne: {visible} z {total}",
    "Untitled chat": "Czat bez tytu\u0142u",
}


@dataclass(frozen=True)
class Project:
    id: str
    title: str
    roots: tuple


@dataclass(frozen=True)
class Chat:
    id: str
    title: str
    updated: int


def windows_path(path):
    if path.startswith("\\\\?\\UNC\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    return ntpath.normcase(ntpath.normpath(path))


def search_key(text):
    text = text.casefold().replace("\u0142", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))


def chat_url(thread_id):
    return "codex://threads/" + str(UUID(thread_id))


def load_catalog(home):
    for attempt in range(2):
        try:
            return json.loads((home / ".codex-global-state.json").read_text(
                encoding="utf-8-sig"))
        except (OSError, ValueError):
            if attempt:
                raise


def latest_db(home):
    paths = [p for p in home.glob("state_*.sqlite")
             if p.stem.removeprefix("state_").isdigit()]
    if not paths:
        raise FileNotFoundError(f"No chat database found in {home}")
    return max(paths, key=lambda p: int(p.stem.removeprefix("state_")))


def add_sqlite_projects(db, projects, ids):
    tables = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name IN ('projects', 'project_roots')"
    )}
    if tables != {"projects", "project_roots"}:
        return

    by_roots = defaultdict(set)
    for project in projects.values():
        if project.roots:
            by_roots[frozenset(map(windows_path, project.roots))].add(project.id)
    db_roots = defaultdict(list)
    for key, path in db.execute("SELECT project_id, path FROM project_roots ORDER BY position"):
        db_roots[key].append(path)
    for key, name in db.execute("SELECT id, name FROM projects"):
        paths = tuple(db_roots[key])
        matches = by_roots.get(frozenset(map(windows_path, paths)), set())
        existing = ids.get(key)
        if existing is None and len(matches) == 1:
            existing = next(iter(matches))
        if existing is None:
            projects[key] = Project(key, name, paths)
        ids[key] = existing if existing is not None else key


def load_index(home):
    catalog = load_catalog(home)
    if not isinstance(catalog.get("local-projects"), dict):
        raise ValueError("This version of the Codex project catalog is not recognized.")
    projects = {}
    for key, record in catalog["local-projects"].items():
        if not isinstance(record, dict):
            continue
        roots = record.get("rootPaths") or []
        if isinstance(roots, str):
            roots = [roots]
        roots = tuple(p for p in roots if isinstance(p, str) and p)
        name = record.get("name") or (ntpath.basename(roots[0]) if roots else key)
        projects[key] = Project(key, name, roots)

    aliases = catalog.get("app-server-project-id-by-legacy-project-id-by-host", {}).get("local", {})
    ids = {key: key for key in projects}
    ids.update({value: key for key, value in aliases.items()
                if key in projects and isinstance(value, str)})
    roots = defaultdict(set)
    assignments = catalog.get("thread-project-assignments", {})
    projectless = set(catalog.get("projectless-thread-ids", []))
    chats = defaultdict(list)

    def project_id(row):
        assigned = assignments.get(row["id"])
        if isinstance(assigned, dict):
            if assigned.get("projectKind") != "local":
                return None
            return ids.get(assigned.get("projectId"))
        if row["id"] in projectless:
            return None
        if row["project_id"]:
            return ids.get(row["project_id"])
        path = windows_path(row["cwd"])
        if not ntpath.isabs(path):
            return None
        # A nested project wins; ambiguous shared roots are not guessed.
        while path:
            matches = roots.get(path)
            if matches:
                return next(iter(matches)) if len(matches) == 1 else None
            parent = ntpath.dirname(path)
            if parent == path:
                break
            path = parent
        return None

    uri = latest_db(home).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1.5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        add_sqlite_projects(db, projects, ids)
        for project in projects.values():
            for path in project.roots:
                roots[windows_path(path)].add(project.id)
        columns = {r["name"] for r in db.execute("PRAGMA table_info(threads)")}
        if not {"id", "cwd", "title", "updated_at", "archived"} <= columns:
            raise ValueError("The chat database schema is not recognized.")
        name = "name" if "name" in columns else "NULL AS name"
        project = "project_id" if "project_id" in columns else "NULL AS project_id"
        filters = ["archived = 0"]
        if "source" in columns:
            filters.append("(source IS NULL OR lower(source) NOT LIKE '%subagent%')")
        if "attached_thread_parent_id" in columns:
            filters.append("attached_thread_parent_id IS NULL")
        sql = (f"SELECT id, cwd, title, {name}, {project}, updated_at "
               f"FROM threads WHERE {' AND '.join(filters)} "
               "ORDER BY updated_at DESC, id DESC")
        for row in db.execute(sql):
            key = project_id(row)
            if key is not None:
                try:
                    chat_url(row["id"])
                except (ValueError, TypeError, AttributeError):
                    continue
                title = (row["name"] or row["title"] or "")
                chats[key].append(Chat(row["id"], " ".join(title.split()),
                                       row["updated_at"]))
    ordered = sorted(projects.values(), key=lambda p: (search_key(p.title), p.id))
    return ordered, chats


class Selector:
    def __init__(self, window, home, language="en"):
        self.translate = POLISH if language == "pl" else {}
        self.window, self.home = window, home
        self.projects, self.chats = [], {}
        self.query = tk.StringVar()
        self.search_mode = tk.StringVar(value="project")
        self.sort_mode = tk.StringVar(value="activity")
        self.status = tk.StringVar()
        self.detail = tk.StringVar()
        window.title(self.tr("Codex Project Picker"))
        window.geometry("990x610")
        window.minsize(630, 400)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(window, padding=(12, 12, 12, 8))
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(1, weight=1)
        ttk.Label(toolbar, text=self.tr("Search:")).grid(row=0, column=0, padx=(0, 8))
        self.entry = ttk.Entry(toolbar, textvariable=self.query)
        self.entry.grid(row=0, column=1, sticky="ew")
        ttk.Button(toolbar, text=self.tr("Refresh"), command=self.refresh).grid(
            row=0, column=2, padx=(8, 0))
        sort_controls = ttk.Frame(toolbar)
        sort_controls.grid(row=2, column=0, columnspan=3, sticky="w", pady=(5, 0))
        search_controls = ttk.Frame(toolbar)
        search_controls.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(search_controls, text=self.tr("Search in:")).pack(side="left", padx=(0, 8))
        for label, mode in (("Project", "project"), ("Project or chat", "either"),
                            ("Chat", "chat")):
            ttk.Radiobutton(search_controls, text=self.tr(label), value=mode,
                            variable=self.search_mode).pack(side="left", padx=(0, 8))
        ttk.Label(sort_controls, text=self.tr("Sort by:")).pack(side="left", padx=(0, 8))
        for label, mode in ((self.tr("Recent activity"), "activity"), (self.tr("Name"), "name")):
            ttk.Radiobutton(sort_controls, text=label, value=mode,
                            variable=self.sort_mode).pack(side="left", padx=(0, 8))

        panes = ttk.Panedwindow(window, orient="horizontal")
        panes.grid(row=1, column=0, sticky="nsew", padx=12)
        left, right = ttk.Frame(panes), ttk.Frame(panes, padding=(8, 0, 0, 0))
        panes.add(left, weight=1)
        panes.add(right, weight=2)
        self.project_view = self.tree(left, ("title", "n"), (
            ("title", self.tr("Projects"), 255, 125, True),
            ("n", self.tr("Chats"), 55, 45, False),
        ))
        self.chat_view = self.tree(right, ("title", "updated"), (
            ("title", self.tr("Existing chats"), 390, 140, True),
            ("updated", self.tr("Last updated"), 140, 120, False),
        ))
        ttk.Label(window, textvariable=self.detail, padding=(12, 6, 12, 0)).grid(
            row=2, column=0, sticky="ew")
        footer = ttk.Frame(window, padding=(12, 5, 12, 12))
        footer.grid(row=3, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.status).grid(row=0, column=0, sticky="w")
        self.open_button = ttk.Button(footer, text=self.tr("Open chat"),
                                      command=self.open_chat, state="disabled")
        self.open_button.grid(row=0, column=1, sticky="e")
        self.folder_button = ttk.Button(footer, text=self.tr("Open folder"),
                                        command=self.open_folder, state="disabled")
        self.folder_button.grid(row=0, column=2, sticky="e", padx=(8, 0))
        self.entry.focus_set()

        self.query.trace_add("write", self.render_projects)
        self.search_mode.trace_add("write", self.render_projects)
        self.sort_mode.trace_add("write", self.render_projects)
        self.project_view.bind("<<TreeviewSelect>>", self.render_chats)
        self.project_view.bind("<Return>", self.focus_first_chat)
        self.entry.bind("<Return>", self.focus_first_chat)
        self.chat_view.bind("<<TreeviewSelect>>", self.update_open_button)
        self.chat_view.bind("<Double-1>", self.open_at_pointer)
        self.chat_view.bind("<Return>", lambda _: self.open_chat())
        window.bind("<F5>", lambda _: self.refresh())
        window.bind("<Control-f>", lambda _: self.entry.focus_set())
        window.bind("<Configure>", self.fit_detail)
        self.detail_label = window.grid_slaves(row=2, column=0)[0]
        window.after(0, self.refresh)

    def tr(self, text):
        return self.translate.get(text, text)

    @staticmethod
    def tree(frame, columns, specs):
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        view = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
        view.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(frame, orient="vertical", command=view.yview)
        bar.grid(row=0, column=1, sticky="ns")
        view.configure(yscrollcommand=bar.set)
        for col, label, width, minimum, stretch in specs:
            view.heading(col, text=label)
            view.column(col, width=width, minwidth=minimum, stretch=stretch)
        return view

    def fit_detail(self, event):
        if event.widget is self.window:
            self.detail_label.configure(wraplength=max(200, event.width - 24))

    def refresh(self):
        try:
            projects, chats = load_index(self.home)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.status.set(self.tr("Could not refresh projects."))
            messagebox.showerror(self.tr("Codex Project Picker"), str(exc), parent=self.window)
            return
        self.projects, self.chats = projects, chats
        self.render_projects()

    def render_projects(self, *_):
        old = self.project_view.selection()
        query = search_key(self.query.get()).split()
        mode = self.search_mode.get()
        visible = []
        self.visible_chats = {}

        def matches(title):
            title = search_key(title)
            return all(term in title for term in query)

        for project in self.projects:
            chats = self.chats.get(project.id, [])
            if not query or (mode != "chat" and matches(project.title)):
                self.visible_chats[project.id] = chats
            elif mode != "project":
                hits = [chat for chat in chats if matches(chat.title or self.tr("Untitled chat"))]
                if hits:
                    self.visible_chats[project.id] = hits
            if project.id in self.visible_chats:
                visible.append(project)
        if self.sort_mode.get() == "activity":
            # The index already orders chats newest first and projects by name.
            def activity(project):
                chats = self.chats.get(project.id)
                return (True, chats[0].updated) if chats else (False, 0)

            visible.sort(key=activity, reverse=True)
        self.project_view.delete(*self.project_view.get_children())
        self.visible = {p.id: p for p in visible}
        for project in visible:
            self.project_view.insert("", "end", iid=project.id,
                                     values=(project.title, len(self.visible_chats[project.id])))
        if visible:
            selected = old[0] if old and old[0] in self.visible else visible[0].id
            self.project_view.selection_set(selected)
            self.project_view.focus(selected)
            self.project_view.see(selected)
        self.status.set(self.tr("Local projects: {visible} of {total}").format(
            visible=len(visible), total=len(self.projects)))
        self.render_chats()

    def render_chats(self, _=None):
        old = self.chat_view.selection()
        project = self.selected_project()
        self.chat_view.delete(*self.chat_view.get_children())
        self.folder_button.configure(state="normal" if project and project.roots else "disabled")
        if project is None:
            self.detail.set("")
        else:
            self.detail.set("  |  ".join(project.roots))
            for chat in self.visible_chats.get(project.id, []):
                date = datetime.fromtimestamp(chat.updated).strftime("%Y-%m-%d %H:%M")
                self.chat_view.insert("", "end", iid=chat.id, values=(chat.title or self.tr("Untitled chat"), date))
        if old and self.chat_view.exists(old[0]):
            self.chat_view.selection_set(old[0])
        self.update_open_button()

    def selected_project(self):
        selected = self.project_view.selection()
        return self.visible.get(selected[0]) if selected else None

    def open_folder(self):
        project = self.selected_project()
        if not project or not project.roots:
            return
        try:
            for path in project.roots:
                if os.path.isdir(path):
                    os.startfile(path)
                    return
                normalized = windows_path(path)
                if normalized != path and os.path.isdir(normalized):
                    os.startfile(normalized)
                    return
            raise FileNotFoundError("\n".join(project.roots))
        except (OSError, ValueError) as exc:
            messagebox.showerror(self.tr("Could not open project folder"), str(exc),
                                 parent=self.window)

    def update_open_button(self, _=None):
        self.open_button.configure(state="normal" if self.chat_view.selection() else "disabled")

    def focus_first_chat(self, _):
        children = self.chat_view.get_children()
        if children:
            self.chat_view.focus_set()
            self.chat_view.focus(children[0])
            self.chat_view.selection_set(children[0])
        return "break"

    def open_at_pointer(self, event):
        item = self.chat_view.identify_row(event.y)
        if item and self.chat_view.identify_region(event.x, event.y) not in {"heading", "separator"}:
            self.open_chat(item)

    def open_chat(self, item=None):
        selected = self.chat_view.selection()
        item = item or (selected[0] if selected else None)
        if not item:
            return
        try:
            os.startfile(chat_url(item))
        except (OSError, ValueError) as exc:
            messagebox.showerror(self.tr("Could not open chat"), str(exc), parent=self.window)


def main(default_language="en"):
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=("en", "pl"), default=default_language)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--open-chat", metavar="ID")
    parser.add_argument("--codex-home", type=Path,
                        default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"))
    args = parser.parse_args()
    if args.open_chat:
        os.startfile(chat_url(args.open_chat))
        print("OK: Windows accepted the Codex chat link")
        return
    if args.check:
        projects, chats = load_index(args.codex_home)
        print(f"OK: projects={len(projects)}; chats={sum(map(len, chats.values()))}")
        return
    root = tk.Tk()
    Selector(root, args.codex_home, args.lang)
    root.mainloop()


if __name__ == "__main__":
    main()
