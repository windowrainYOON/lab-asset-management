"""Asset Manager entry point:  python -m app.main  [project.labproj]"""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):  # running as a script / frozen app
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "app"

import shiboken6  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core import settings  # noqa: E402
from app.core.project import Project  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import apply_theme  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if "--reminders" in argv:  # event alert mails, every few minutes from launchd
        from app.core.services.reminders import run as run_reminders
        return run_reminders()
    if "--ocr-check" in argv:  # check the bundled OCR engine of a build (일정표 이미지 가져오기)
        from app.core.ocr_engine import self_check
        rest = argv[argv.index("--ocr-check") + 1:]
        return self_check(rest[0] if rest else "")
    if "--briefing" in argv:  # scheduled run from launchd: no window
        from app.core.services.briefing_run import run
        return run(force="--force" in argv)
    app = QApplication(argv)
    app.setApplicationName(settings.APP_NAME)
    app.setOrganizationName(settings.APP_DIR_NAME)
    icon = settings.source_root() / "assets" / "icon" / "icon.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    app.setStyle("Fusion")  # draws with the token palette in every theme
    apply_theme(app)
    args = [a for a in argv[1:] if not a.startswith("-")]
    window = None
    if args:
        project = Project(Path(args[0]))
        settings.remember_project(project.path)
        window = MainWindow(project)
    else:
        window = _start_cloud()
    if window is None:
        project = Project(settings.startup_project_path())
        settings.remember_project(project.path)
        window = MainWindow(project)
    window.show()
    return app.exec()


def _start_cloud():
    """Open the last location set without asking. The 데이터 파일 window shows first only
    when there is no set yet, the last one could not be opened, ⌥ is held at launch, or
    ‘켤 때 이 창 먼저 보여주기’ is on. Returns None for a local project."""
    from app.ui import cloud as cloud_ui
    from app.ui.locations_ui import DataFilesDialog

    error = ""
    s = _launch_set()
    if s is not None:
        opened = cloud_ui.open_folder_session(None, s.root_id, location_set=s, cached=True)
        if opened is not None:
            session, project = opened
            return MainWindow(project, session)
        error = f"마지막으로 연 ‘{s.name or s.root_name}’을(를) 열지 못했습니다. 위치와 로그인 상태를 확인해 주세요."
    while True:
        dlg = DataFilesDialog(None, error=error, launch=True)
        accepted, use_local, s = dlg.exec(), dlg.use_local, dlg.chosen
        # Gone right now: left to the interpreter's exit, PySide frees its widgets in any
        # order and the app crashes while quitting.
        shiboken6.delete(dlg)
        if not accepted:
            raise SystemExit(0)
        if use_local or s is None:
            return None
        opened = cloud_ui.open_folder_session(None, s.root_id, location_set=s)
        if opened is not None:
            session, project = opened
            return MainWindow(project, session)
        error = "열지 못했습니다. 위치와 로그인 상태를 확인해 주세요."


def _launch_set():
    """The set to open straight away, or None when the 데이터 파일 window should ask."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    from app.core import locations
    from app.integrations.gdrive import drive
    from app.ui.locations_ui import ask_at_launch

    if QGuiApplication.queryKeyboardModifiers() & Qt.AltModifier or ask_at_launch():
        return None
    if drive.load_credentials() is None:  # signed out: the window offers the login
        return None
    return locations.last_set()


if __name__ == "__main__":
    sys.exit(main())
