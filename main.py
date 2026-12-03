import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

from PySide6.QtWidgets import QApplication
from app.main_window import MainWindow


def _run_packaged_verification(report_path: str) -> int:
    """Exercise packaged UI, navigation, settings persistence, and core imports."""
    try:
        import send2trash  # noqa: F401
        if not callable(getattr(send2trash, "send2trash", None)):
            raise RuntimeError("send2trash.send2trash is not callable")

        app = QApplication(sys.argv)
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            folders = {
                "Downloads": str(tmp_path / "Downloads"),
                "Pictures": str(tmp_path / "Pictures"),
                "Documents": str(tmp_path / "Documents"),
            }
            for folder in folders.values():
                os.makedirs(folder, exist_ok=True)

            # Create a duplicate pair in Downloads
            payload = b"packaged-exe-verification-payload" * 20
            with open(os.path.join(folders["Downloads"], "a.bin"), "wb") as f:
                f.write(payload)
            with open(os.path.join(folders["Downloads"], "b.bin"), "wb") as f:
                f.write(payload)

            # Launch 1: verify navigation & settings controls & save settings
            w1 = MainWindow(standard_folders=folders)
            w1.show()
            app.processEvents()

            nav_results = {}
            for sec in ("Downloads", "Pictures", "Documents", "Archive", "Settings"):
                w1.handle_section_change(sec)
                app.processEvents()
                if sec in folders:
                    nav_results[sec] = w1.results.folder_path_label.text()
                else:
                    nav_results[sec] = w1.stacked_widget.currentWidget().__class__.__name__

            sv = w1.settings_view
            controls_visible = all([
                sv.min_size_spin.isVisibleTo(sv) and sv.min_size_spin.height() > 0,
                sv.enable_max_check.isVisibleTo(sv) and sv.enable_max_check.height() > 0,
                sv.max_size_spin.isVisibleTo(sv) and sv.max_size_spin.height() > 0,
                sv.folder_list.isVisibleTo(sv) and sv.folder_list.height() > 0,
                sv.folder_edit.isVisibleTo(sv) and sv.folder_edit.height() > 0,
                sv.ext_list.isVisibleTo(sv) and sv.ext_list.height() > 0,
                sv.ext_edit.isVisibleTo(sv) and sv.ext_edit.height() > 0,
                sv.symlink_check.isVisibleTo(sv) and sv.symlink_check.height() > 0,
                sv.save_btn.isVisibleTo(sv) and sv.save_btn.height() > 0,
                sv.reset_btn.isVisibleTo(sv) and sv.reset_btn.height() > 0,
            ])

            sv.min_size_spin.setValue(0)
            sv.enable_max_check.setChecked(True)
            sv.max_size_spin.setValue(25)
            sv.folder_edit.setText("pkg_skip")
            sv.add_excluded_folder()
            sv.ext_edit.setText(".pkg")
            sv.add_excluded_extension()
            sv.symlink_check.setChecked(True)
            saved_ok = sv.save_current_settings()

            # Scan Downloads inside packaged exe
            w1.handle_section_change("Downloads")
            w1.scan_current_folder()
            if w1.current_scan_worker:
                w1.current_scan_worker.wait(5000)
            app.processEvents()
            scan_groups_found = len(w1.results.duplicate_groups)

            w1.close()
            w1.deleteLater()
            app.processEvents()

            # Launch 2: verify settings persisted across reopen
            w2 = MainWindow(standard_folders=folders)
            persisted_ok = (
                w2.scan_settings.max_size_bytes == 25 * 1024 * 1024
                and "pkg_skip" in w2.scan_settings.excluded_folders
                and ".pkg" in w2.scan_settings.excluded_extensions
                and w2.scan_settings.follow_symlinks is True
                and w2.settings_view.max_size_spin.value() == 25
                and w2.settings_view.symlink_check.isChecked() is True
            )
            w2.close()
            w2.deleteLater()
            app.processEvents()

            report = {
                "frozen": bool(getattr(sys, "frozen", False)),
                "executable": sys.executable,
                "nav_results": nav_results,
                "controls_visible": controls_visible,
                "saved_ok": saved_ok,
                "persisted_ok": persisted_ok,
                "scan_groups_found": scan_groups_found,
            }
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)

        return 0 if (controls_visible and saved_ok and persisted_ok and scan_groups_found == 1) else 1
    except Exception as exc:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump({"error": str(exc), "traceback": traceback.format_exc()}, f, indent=2)
        return 1


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--verify-packaged":
        sys.exit(_run_packaged_verification(sys.argv[2]))

    app = QApplication(sys.argv)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
