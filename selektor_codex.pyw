from pathlib import Path
from runpy import run_path


if __name__ == "__main__":
    picker = run_path(str(Path(__file__).with_name("codex_project_picker.pyw")))
    picker["main"](default_language="pl")
