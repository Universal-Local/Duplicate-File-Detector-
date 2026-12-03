"""Comprehensive final milestone tests for Settings UI, folder navigation,
safe full-SHA-256 deletion, partial Recycle Bin failures, and Archive logging.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from app.main_window import MainWindow
from core.deleter import recycle_single_file
from core.models import DeletionResult, DuplicateGroup, FileInfo, FileStatus, ScanStats
from widgets.confirmation_dialog import DeletionConfirmationDialog
from widgets.results_container import ResultsContainer
from widgets.settings_view import SettingsView

app = QApplication.instance()
if not app:
    app = QApplication([])


class TestFinalMilestone(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = self.temp_dir.name
        self.config_path = Path(self.root) / "settings.json"

        self.downloads_dir = os.path.join(self.root, "Downloads")
        self.pictures_dir = os.path.join(self.root, "Pictures")
        self.documents_dir = os.path.join(self.root, "Documents")
        self.custom_dir = os.path.join(self.root, "CustomWork")

        for d in (self.downloads_dir, self.pictures_dir, self.documents_dir, self.custom_dir):
            os.makedirs(d, exist_ok=True)

        self.standard_folders = {
            "Downloads": self.downloads_dir,
            "Pictures": self.pictures_dir,
            "Documents": self.documents_dir,
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_window(self, folders=None) -> MainWindow:
        return MainWindow(
            config_path=self.config_path,
            standard_folders=folders or self.standard_folders,
        )

    def _close_window(self, window: MainWindow) -> None:
        if window.current_scan_worker and window.current_scan_worker.isRunning():
            window.current_scan_worker.cancel()
            window.current_scan_worker.wait(2000)
        if window.current_delete_worker and window.current_delete_worker.isRunning():
            window.current_delete_worker.cancel()
            window.current_delete_worker.wait(2000)
        window.close()
        window.deleteLater()
        app.processEvents()

    # 1. Settings UI layout visibility, list editing, validation, reset, and persistence
    def test_settings_controls_visible_and_laid_out(self):
        window = self._create_window()
        window.show()
        window.handle_section_change("Settings")
        app.processEvents()

        sv: SettingsView = window.settings_view
        controls = [
            sv.min_size_spin,
            sv.enable_max_check,
            sv.max_size_spin,
            sv.folder_list,
            sv.folder_edit,
            sv.add_folder_btn,
            sv.remove_folder_btn,
            sv.ext_list,
            sv.ext_edit,
            sv.add_ext_btn,
            sv.remove_ext_btn,
            sv.symlink_check,
            sv.reset_btn,
            sv.save_btn,
        ]
        for ctrl in controls:
            self.assertTrue(ctrl.isVisibleTo(sv), f"Control {ctrl} is not visible in SettingsView")
            self.assertGreater(ctrl.height(), 0, f"Control {ctrl} has zero height")
            self.assertGreater(ctrl.width(), 0, f"Control {ctrl} has zero width")

        self._close_window(window)

    def test_settings_list_add_remove_validation_and_persistence_across_restart(self):
        window = self._create_window()
        sv = window.settings_view

        # Invalid max < min should fail validation and show error banner
        sv.min_size_spin.setValue(3000)  # ~2.93 MB
        sv.enable_max_check.setChecked(True)
        sv.max_size_spin.setValue(1)     # 1 MB
        self.assertFalse(sv.save_current_settings())
        self.assertFalse(sv.feedback_label.isHidden())
        self.assertIn("Validation error", sv.feedback_label.text())
        self.assertFalse(self.config_path.exists())

        # Fix sizes, add/remove excluded folders & extensions, toggle symlinks
        sv.min_size_spin.setValue(2)     # 2048 bytes
        sv.max_size_spin.setValue(50)    # 50 MB

        # Invalid folder name rejected cleanly
        sv.folder_edit.setText("bad/folder")
        self.assertFalse(sv.add_excluded_folder())
        self.assertIn("Cannot add folder", sv.feedback_label.text())

        # Valid folder add & remove
        sv.folder_edit.setText("dist_cache")
        self.assertTrue(sv.add_excluded_folder())
        folder_items = [sv.folder_list.item(i).text() for i in range(sv.folder_list.count())]
        self.assertIn("dist_cache", folder_items)

        # Remove node_modules from folder list
        for i in range(sv.folder_list.count()):
            if sv.folder_list.item(i).text() == "node_modules":
                sv.folder_list.item(i).setSelected(True)
                break
        removed = sv.remove_selected_folders()
        self.assertEqual(removed, 1)

        # Add extension without leading dot -> normalized to .iso
        sv.ext_edit.setText("iso")
        self.assertTrue(sv.add_excluded_extension())
        ext_items = [sv.ext_list.item(i).text() for i in range(sv.ext_list.count())]
        self.assertIn(".iso", ext_items)

        sv.symlink_check.setChecked(True)

        # Save settings
        self.assertTrue(sv.save_current_settings())
        self.assertTrue(self.config_path.exists())
        self.assertIn("saved successfully", sv.feedback_label.text().lower())
        self.assertEqual(window.scan_settings.min_size_bytes, 2048)
        self.assertEqual(window.scan_settings.max_size_bytes, 50 * 1024 * 1024)
        self.assertIn("dist_cache", window.scan_settings.excluded_folders)
        self.assertNotIn("node_modules", window.scan_settings.excluded_folders)
        self.assertIn(".iso", window.scan_settings.excluded_extensions)
        self.assertTrue(window.scan_settings.follow_symlinks)

        # Close and reopen application (new MainWindow using same config_path)
        self._close_window(window)

        reopened = self._create_window()
        sv2 = reopened.settings_view
        self.assertEqual(reopened.scan_settings.min_size_bytes, 2048)
        self.assertEqual(reopened.scan_settings.max_size_bytes, 50 * 1024 * 1024)
        self.assertTrue(reopened.scan_settings.follow_symlinks)
        self.assertEqual(sv2.min_size_spin.value(), 2)
        self.assertTrue(sv2.enable_max_check.isChecked())
        self.assertEqual(sv2.max_size_spin.value(), 50)
        self.assertTrue(sv2.symlink_check.isChecked())
        reopened_folders = {sv2.folder_list.item(i).text() for i in range(sv2.folder_list.count())}
        reopened_exts = {sv2.ext_list.item(i).text() for i in range(sv2.ext_list.count())}
        self.assertIn("dist_cache", reopened_folders)
        self.assertNotIn("node_modules", reopened_folders)
        self.assertIn(".iso", reopened_exts)

        # Reset defaults restores list & size controls
        sv2.reset_defaults()
        self.assertEqual(sv2.min_size_spin.value(), 0)
        self.assertFalse(sv2.enable_max_check.isChecked())
        self.assertFalse(sv2.symlink_check.isChecked())
        reset_folders = {sv2.folder_list.item(i).text() for i in range(sv2.folder_list.count())}
        self.assertIn("node_modules", reset_folders)
        self.assertNotIn("dist_cache", reset_folders)

        self._close_window(reopened)

    # 2. Folder-specific navigation and stale-result isolation
    def test_folder_navigation_isolation_and_custom_folders(self):
        # Create duplicates in Downloads, unique files in Pictures, duplicates in CustomWork
        dl_payload = b"Downloads duplicate bytes" * 40
        with open(os.path.join(self.downloads_dir, "dl1.bin"), "wb") as f:
            f.write(dl_payload)
        with open(os.path.join(self.downloads_dir, "dl2.bin"), "wb") as f:
            f.write(dl_payload)

        with open(os.path.join(self.pictures_dir, "pic1.jpg"), "wb") as f:
            f.write(b"unique picture one")
        with open(os.path.join(self.pictures_dir, "pic2.jpg"), "wb") as f:
            f.write(b"unique picture two different")

        cust_payload = b"Custom folder duplicate bytes" * 30
        with open(os.path.join(self.custom_dir, "c1.txt"), "wb") as f:
            f.write(cust_payload)
        with open(os.path.join(self.custom_dir, "c2.txt"), "wb") as f:
            f.write(cust_payload)

        window = self._create_window()

        # Initial view is Downloads
        self.assertEqual(window.results.folder_name_label.text(), "Downloads")
        self.assertEqual(window.results.folder_path_label.text(), os.path.normpath(self.downloads_dir))

        # Scan Downloads via scan_current_folder()
        window.scan_current_folder()
        window.current_scan_worker.wait(5000)
        app.processEvents()
        self.assertEqual(len(window.results.duplicate_groups), 1)
        self.assertEqual(len(window.results.selected_files), 1)

        # Uncheck the duplicate in Downloads to test selection preservation across section switches
        window.results.deselect_all_duplicates()
        self.assertEqual(len(window.results.selected_files), 0)

        # Switch to Pictures -> must NOT show Downloads' duplicate groups!
        window.handle_section_change("Pictures")
        self.assertEqual(window.results.folder_name_label.text(), "Pictures")
        self.assertEqual(window.results.folder_path_label.text(), os.path.normpath(self.pictures_dir))
        self.assertEqual(len(window.results.duplicate_groups), 0)
        self.assertEqual(window.results.heading.text(), "Duplicate Detection")

        # Scan Pictures -> Clean result
        window.scan_current_folder()
        window.current_scan_worker.wait(5000)
        app.processEvents()
        self.assertEqual(len(window.results.duplicate_groups), 0)
        self.assertEqual(window.results.heading.text(), "Scan Complete — No Duplicates Found")

        # Switch to Documents -> ready state, not Pictures' "Scan Complete" state
        window.handle_section_change("Documents")
        self.assertEqual(window.results.folder_name_label.text(), "Documents")
        self.assertEqual(window.results.folder_path_label.text(), os.path.normpath(self.documents_dir))
        self.assertEqual(window.results.heading.text(), "Duplicate Detection")

        # Add custom folder via + Add Folder handler -> independent scan & sidebar entry
        window.handle_add_folder_selected(self.custom_dir)
        window.current_scan_worker.wait(5000)
        app.processEvents()
        self.assertEqual(len(window.results.duplicate_groups), 1)
        self.assertEqual(window.results.folder_path_label.text(), os.path.normpath(self.custom_dir))

        # Switch back to Downloads -> restores Downloads' 1 duplicate group AND deselected state
        window.handle_section_change("Downloads")
        self.assertEqual(window.results.folder_path_label.text(), os.path.normpath(self.downloads_dir))
        self.assertEqual(len(window.results.duplicate_groups), 1)
        self.assertEqual(len(window.results.selected_files), 0)

        self._close_window(window)

    def test_missing_and_inaccessible_folders_handled_gracefully(self):
        missing_pictures = os.path.join(self.root, "MissingPictures")
        restricted_docs = os.path.join(self.root, "RestrictedDocs")
        os.makedirs(restricted_docs, exist_ok=True)

        folders = {
            "Downloads": self.downloads_dir,
            "Pictures": missing_pictures,
            "Documents": restricted_docs,
        }
        window = self._create_window(folders=folders)

        # Missing Pictures folder
        window.handle_section_change("Pictures")
        self.assertFalse(window.results.scan_folder_btn.isEnabled())
        self.assertEqual(window.sidebar.status_value.text(), "Folder unavailable")

        # PermissionError on Documents folder
        original_scandir = os.scandir

        def mocked_scandir(path):
            if os.path.normpath(str(path)) == os.path.normpath(restricted_docs):
                raise PermissionError("Access denied")
            return original_scandir(path)

        with patch("os.scandir", side_effect=mocked_scandir):
            window.handle_section_change("Documents")
            self.assertFalse(window.results.scan_folder_btn.isEnabled())
            self.assertEqual(window.sidebar.status_value.text(), "Folder unavailable")

        self._close_window(window)

    # 3. Safe deletion: full SHA-256 verification beyond 16 KB, missing hash rejection, partial failures
    def test_full_sha256_verification_catches_tamper_past_16kb_sample(self):
        file_path = os.path.join(self.root, "large_tampered.bin")
        # 40 KB file (> 16 KB quick_hash sample boundary)
        original = (b"A" * 20480) + (b"B" * 20480)
        tampered = (b"A" * 20480) + (b"C" * 20480)  # First 20 KB identical!

        with open(file_path, "wb") as f:
            f.write(original)
        st = os.stat(file_path)
        original_sha = hashlib.sha256(original).hexdigest()

        # Modify bytes past 16 KB and restore original mtime and exact same byte length
        with open(file_path, "wb") as f:
            f.write(tampered)
        os.utime(file_path, (st.st_atime, st.st_mtime))

        file_data = {
            "path": file_path,
            "name": "large_tampered.bin",
            "size_bytes": len(original),
            "mtime": st.st_mtime,
            "sha256": original_sha,
            "status": "Duplicate",
        }

        with patch("send2trash.send2trash") as mock_trash:
            res = recycle_single_file(file_data, verify_identity_hash=True, require_identity_hash=True)
            self.assertFalse(res.success)
            self.assertIn("Cryptographic verification failed", res.error_message)
            mock_trash.assert_not_called()

    def test_require_identity_hash_rejects_missing_sha256_and_case_insensitive_protection(self):
        p = os.path.join(self.root, "NoHash.txt")
        with open(p, "wb") as f:
            f.write(b"abc")
        st = os.stat(p)

        with patch("send2trash.send2trash") as mock_trash:
            res_missing = recycle_single_file(
                {"path": p, "size_bytes": st.st_size, "mtime": st.st_mtime, "status": "Duplicate"},
                require_identity_hash=True,
            )
            self.assertFalse(res_missing.success)
            self.assertIn("Missing scan SHA-256", res_missing.error_message)
            mock_trash.assert_not_called()

            # Case-insensitive protected path check
            sha = hashlib.sha256(b"abc").hexdigest()
            res_prot = recycle_single_file(
                {"path": p, "size_bytes": st.st_size, "mtime": st.st_mtime, "sha256": sha, "status": "Duplicate"},
                protected_paths={p.lower()},
                require_identity_hash=True,
            )
            self.assertFalse(res_prot.success)
            self.assertIn("protected retention list", res_prot.error_message)
            mock_trash.assert_not_called()

    def test_end_to_end_partial_and_total_recycle_failures_and_archive_logging(self):
        payload = b"End to end deletion verification payload" * 10
        keep_path = os.path.join(self.downloads_dir, "keep.txt")
        del_ok = os.path.join(self.downloads_dir, "dup_ok.txt")
        del_fail = os.path.join(self.downloads_dir, "dup_locked.txt")

        for idx, p in enumerate((keep_path, del_ok, del_fail)):
            with open(p, "wb") as f:
                f.write(payload)
            # Ensure keep.txt is oldest so it is retained
            os.utime(p, (1000.0 + idx * 100, 1000.0 + idx * 100))

        window = self._create_window()
        window.scan_current_folder()
        window.current_scan_worker.wait(5000)
        app.processEvents()

        self.assertEqual(len(window.results.duplicate_groups), 1)
        self.assertEqual(len(window.results.selected_files), 2)
        # Archive has 1 entry for the scan
        self.assertEqual(len(window.archive_view.history_records), 1)

        def fake_trash(path):
            if "dup_locked.txt" in path:
                raise PermissionError("Locked by another process")
            if os.path.exists(path):
                os.remove(path)

        with patch.object(DeletionConfirmationDialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch("send2trash.send2trash", side_effect=fake_trash), \
             patch.object(QMessageBox, "warning") as mock_warn:
            selected = list(window.results.selected_files.values())
            window.handle_delete_requested(selected)
            self.assertIsNotNone(window.current_delete_worker)
            window.current_delete_worker.wait(5000)
            app.processEvents()

            mock_warn.assert_called_once()
            # Retained file preserved, del_ok recycled, del_fail still exists & remains selectable
            self.assertTrue(os.path.exists(keep_path))
            self.assertFalse(os.path.exists(del_ok))
            self.assertTrue(os.path.exists(del_fail))
            self.assertEqual(len(window.results.duplicate_groups), 1)
            self.assertEqual(len(window.results.selected_files), 1)
            self.assertTrue(window.results.action_bar.delete_button.isEnabled())
            # Archive logged the cleanup event
            self.assertEqual(len(window.archive_view.history_records), 2)
            self.assertIn("1 failed", window.archive_view.history_records[1]["stats"])

        # Now test total failure on remaining duplicate -> delete button MUST be re-enabled
        with patch.object(DeletionConfirmationDialog, "exec", return_value=QDialog.DialogCode.Accepted), \
             patch("send2trash.send2trash", side_effect=fake_trash), \
             patch.object(QMessageBox, "warning") as mock_warn2:
            selected = list(window.results.selected_files.values())
            window.handle_delete_requested(selected)
            window.current_delete_worker.wait(5000)
            app.processEvents()

            mock_warn2.assert_called_once()
            self.assertTrue(window.results.action_bar.delete_button.isEnabled())
            self.assertEqual(len(window.results.selected_files), 1)

        self._close_window(window)

    def test_error_state_resets_action_bar_and_groups(self):
        container = ResultsContainer()
        f1 = FileInfo(path="C:/a/1.txt", name="1.txt", size=1024, mtime=10.0, status=FileStatus.KEEP, sha256="x")
        f2 = FileInfo(path="C:/a/2.txt", name="2.txt", size=1024, mtime=20.0, status=FileStatus.DUPLICATE, sha256="x")
        grp = DuplicateGroup("g1", "1.txt", 1024, "x", [f1, f2])
        stats = ScanStats(total_files_scanned=10, duplicate_groups_count=1, duplicate_files_count=1, wasted_space_bytes=1024)

        container.set_results([grp], stats)
        self.assertTrue(container.action_bar.delete_button.isEnabled())

        container.show_error_state("Disk read failure")
        self.assertEqual(len(container.duplicate_groups), 0)
        self.assertEqual(len(container.selected_files), 0)
        self.assertFalse(container.action_bar.delete_button.isEnabled())
        self.assertEqual(container.action_bar.count_label.text(), "0 file(s) selected")
        container.close()


if __name__ == "__main__":
    unittest.main()
