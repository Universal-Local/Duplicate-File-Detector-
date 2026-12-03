"""Main application window for Duplicate File Detector.

Integrates Sidebar navigation, dynamic ResultsContainer, SettingsView, ArchiveView,
per-folder scan/results isolation, and background ScanWorker and DeleteWorker
lifecycle management with non-destructive page switching.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set

from PySide6.QtCore import QThread
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from app.sidebar import Sidebar
from app.styles import MAIN_STYLESHEET
from app.workers import DeleteWorker, ScanWorker
from core.config import (
    check_folder_accessible,
    load_settings,
    resolve_standard_folders,
)
from core.models import (
    DeletionResult,
    DuplicateGroup,
    FileStatus,
    ScanSettings,
    ScanStats,
    format_bytes,
)
from widgets.archive_view import ArchiveView
from widgets.confirmation_dialog import DeletionConfirmationDialog
from widgets.results_container import ResultsContainer
from widgets.settings_view import SettingsView


@dataclass
class FolderState:
    """Isolated scan and UI state for an individual folder section."""

    key: str
    label: str
    path: str
    status: str = "ready"  # "ready" | "scanning" | "results" | "cancelled" | "error" | "missing"
    duplicate_groups: List[DuplicateGroup] = field(default_factory=list)
    stats: Optional[ScanStats] = None
    selected_paths: Optional[Set[str]] = None
    error_message: str = ""


class MainWindow(QMainWindow):
    """Primary application window coordinating navigation, workers, and view stacks."""

    def __init__(
        self,
        config_path: Optional[Path] = None,
        standard_folders: Optional[Dict[str, str]] = None,
    ):
        super().__init__()
        self.setWindowTitle("Duplicate File Detector")
        self.resize(1200, 750)
        self.setMinimumSize(950, 600)

        self.config_path = config_path
        self.scan_settings: ScanSettings = load_settings(config_path=self.config_path)
        self.current_scan_worker: Optional[ScanWorker] = None
        self.current_delete_worker: Optional[DeleteWorker] = None
        self._orphan_workers: List[QThread] = []

        resolved = standard_folders or resolve_standard_folders()
        self.folder_states: Dict[str, FolderState] = {
            section: FolderState(
                key=section,
                label=section,
                path=os.path.normpath(resolved[section]),
            )
            for section in ("Downloads", "Pictures", "Documents")
            if section in resolved
        }
        self.active_folder_key: str = "Downloads"
        self.current_scan_folder_key: Optional[str] = None
        self.current_delete_folder_key: Optional[str] = None

        self.setup_ui()
        self._render_folder_state(self.active_folder_key)

    @property
    def current_worker(self) -> Optional[ScanWorker]:
        """Backward-compatible alias for current_scan_worker."""
        return self.current_scan_worker

    def setup_ui(self) -> None:
        """Initialize main layout, views, and signal connections."""
        self.setStyleSheet(MAIN_STYLESHEET)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(15)

        # Left Sidebar
        self.sidebar = Sidebar()
        main_layout.addWidget(self.sidebar)

        # Right Stacked Area (Results, Settings, Archive)
        self.stacked_widget = QStackedWidget()

        # Page 0: Results Container
        self.results = ResultsContainer()
        self.stacked_widget.addWidget(self.results)

        # Page 1: Settings View
        self.settings_view = SettingsView(config_path=self.config_path)
        self.settings_view.settings_saved.connect(self.handle_settings_saved)
        self.stacked_widget.addWidget(self.settings_view)

        # Page 2: Archive / History View
        self.archive_view = ArchiveView()
        self.stacked_widget.addWidget(self.archive_view)

        main_layout.addWidget(self.stacked_widget, 1)

        # Connect Sidebar signals
        self.sidebar.section_changed.connect(self.handle_section_change)
        self.sidebar.folder_selected.connect(self.handle_add_folder_selected)

        # Connect ResultsContainer signals
        self.results.scan_requested.connect(self.scan_current_folder)
        self.results.progress_panel.cancel_requested.connect(self.cancel_active_scan)
        self.results.delete_requested.connect(self.handle_delete_requested)

    def handle_settings_saved(self, new_settings: ScanSettings) -> None:
        """Update active scan settings when saved in the settings view."""
        self.scan_settings = new_settings
        self.sidebar.status_value.setText("Settings saved")

    def is_worker_active(self) -> bool:
        """Returns True if a scan or deletion worker is currently running."""
        scan_busy = False
        if self.current_scan_worker is not None:
            try:
                scan_busy = self.current_scan_worker.isRunning()
            except RuntimeError:
                self.current_scan_worker = None

        del_busy = False
        if self.current_delete_worker is not None:
            try:
                del_busy = self.current_delete_worker.isRunning()
            except RuntimeError:
                self.current_delete_worker = None

        return scan_busy or del_busy

    def _save_active_folder_selections(self) -> None:
        """Persist current checkbox selections in memory before switching views."""
        if (
            self.stacked_widget.currentWidget() == self.results
            and self.active_folder_key in self.folder_states
        ):
            state = self.folder_states[self.active_folder_key]
            if state.status == "results":
                state.duplicate_groups = list(self.results.duplicate_groups)
                state.stats = self.results.current_stats
                state.selected_paths = {
                    os.path.normpath(p) for p in self.results.selected_files.keys()
                }

    def _resolve_or_register_folder_key(self, folder_path: str) -> str:
        """Return matching standard/custom section key or register a new custom folder."""
        norm_path = os.path.normpath(os.path.abspath(folder_path))
        norm_case = os.path.normcase(norm_path)

        for key, state in self.folder_states.items():
            existing_case = os.path.normcase(os.path.normpath(os.path.abspath(state.path)))
            if existing_case == norm_case:
                return key

        key = self.sidebar.add_custom_folder(norm_path, emit_signal=False)
        label = os.path.basename(norm_path) or norm_path
        self.folder_states[key] = FolderState(
            key=key,
            label=label,
            path=norm_path,
        )
        return key

    def scan_current_folder(self) -> None:
        """Start scanning the currently active folder section."""
        state = self.folder_states.get(self.active_folder_key)
        if state:
            self.start_scan(state.path)

    def start_scan(self, folder_path: str) -> None:
        """Initiate background scanning for the specified directory path."""
        self._save_active_folder_selections()

        norm_path = os.path.normpath(os.path.abspath(folder_path))
        folder_key = self._resolve_or_register_folder_key(norm_path)
        state = self.folder_states[folder_key]

        accessible, reason = check_folder_accessible(norm_path)
        if not accessible:
            self.active_folder_key = folder_key
            self.sidebar.select_section(folder_key, emit_signal=False)
            self.stacked_widget.setCurrentWidget(self.results)
            state.status = "missing"
            state.error_message = reason
            state.duplicate_groups = []
            state.stats = None
            state.selected_paths = None
            self.results.show_missing_folder_state(state.label, norm_path, reason)
            self.sidebar.status_value.setText("Folder unavailable")
            return

        if self.is_worker_active():
            reply = QMessageBox.question(
                self,
                "Scan in Progress",
                "An operation is currently running. Do you want to cancel it to start this new scan?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.sidebar.select_section(self.active_folder_key, emit_signal=False)
                return

            self._terminate_active_workers()

        # Always disconnect and cleanly terminate any previous worker before creating a new one
        self._terminate_active_workers()

        self.active_folder_key = folder_key
        self.current_scan_folder_key = folder_key
        self.sidebar.select_section(folder_key, emit_signal=False)

        state.status = "scanning"
        state.duplicate_groups = []
        state.stats = None
        state.selected_paths = None
        state.error_message = ""

        # Ensure Results view is active
        self.stacked_widget.setCurrentWidget(self.results)

        self.sidebar.status_value.setText("Scanning...")
        self.results.set_active_folder(
            folder_name=state.label,
            folder_path=norm_path,
            can_scan=False,
            is_scanning=True,
            has_results=False,
        )
        self.results.show_scanning_state(norm_path)

        # Create and launch background scan worker with persistent settings
        worker = ScanWorker(
            folder_path=norm_path,
            settings=self.scan_settings,
        )
        self.current_scan_worker = worker
        worker.phase_changed.connect(
            lambda phase, fk=folder_key: self._on_scan_phase_changed(fk, phase)
        )
        worker.progress_updated.connect(
            lambda cur, tot, item, fk=folder_key: self._on_scan_progress_updated(fk, cur, tot, item)
        )
        worker.scan_completed.connect(
            lambda groups, stats, p=norm_path, fk=folder_key, w=worker: self.handle_scan_completed(groups, stats, p, fk, w)
        )
        worker.scan_cancelled.connect(
            lambda fk=folder_key, w=worker: self.handle_scan_cancelled(fk, w)
        )
        worker.scan_error.connect(
            lambda err, fk=folder_key, w=worker: self.handle_scan_error(err, fk, w)
        )
        worker.finished.connect(worker.deleteLater)

        worker.start()

    def _on_scan_phase_changed(self, folder_key: str, phase_text: str) -> None:
        if self.active_folder_key == folder_key:
            self.results.progress_panel.set_phase(phase_text)

    def _on_scan_progress_updated(self, folder_key: str, current: int, total: int, item: str) -> None:
        if self.active_folder_key == folder_key:
            self.results.progress_panel.update_progress(current, total, item)

    def _retire_worker(self, worker: Optional[QThread]) -> None:
        """Safely cancel, wait on, and release a QThread without destroying a running thread."""
        if not worker:
            return
        try:
            running = worker.isRunning()
        except RuntimeError:
            return
        if running:
            if hasattr(worker, "cancel"):
                worker.cancel()
            finished = worker.wait(5000)
            if not finished:
                # Keep reference until the thread naturally exits so Qt never aborts on destroy
                self._orphan_workers.append(worker)
                worker.finished.connect(
                    lambda w=worker: self._orphan_workers.remove(w) if w in self._orphan_workers else None
                )
                worker.finished.connect(worker.deleteLater)
                return
        worker.deleteLater()

    def _terminate_active_workers(self) -> None:
        """Safely disconnect and terminate any running background workers."""
        if self.current_scan_worker:
            worker = self.current_scan_worker
            self.current_scan_worker = None
            try:
                worker.phase_changed.disconnect()
                worker.progress_updated.disconnect()
                worker.scan_completed.disconnect()
                worker.scan_cancelled.disconnect()
                worker.scan_error.disconnect()
            except (RuntimeError, TypeError):
                pass
            self._retire_worker(worker)

        if self.current_delete_worker:
            worker = self.current_delete_worker
            self.current_delete_worker = None
            try:
                worker.progress_updated.disconnect()
                worker.deletion_completed.disconnect()
                worker.deletion_cancelled.disconnect()
                worker.deletion_error.disconnect()
            except (RuntimeError, TypeError):
                pass
            self._retire_worker(worker)

    def closeEvent(self, event) -> None:
        """Ensure all background workers are cleanly stopped before window closes."""
        self._terminate_active_workers()
        event.accept()

    def cancel_active_scan(self) -> None:
        """Cancel the currently running background scan."""
        if self.current_scan_worker and self.current_scan_worker.isRunning():
            self.sidebar.status_value.setText("Cancelling...")
            self.current_scan_worker.cancel()

    def handle_scan_completed(
        self,
        duplicate_groups: list,
        stats: ScanStats,
        folder_path: str,
        folder_key: Optional[str] = None,
        worker: Optional[ScanWorker] = None,
    ) -> None:
        """Handle successful scan completion, update folder state, and log to archive."""
        if worker is None or self.current_scan_worker is worker:
            self.current_scan_worker = None
        target_key = folder_key or self.current_scan_folder_key or self.active_folder_key
        group_count = len(duplicate_groups)
        if group_count > 0:
            status_text = f"{group_count} duplicate group(s)"
            summary_desc = f"{group_count} duplicate groups ({stats.formatted_wasted_space} wasted)"
        else:
            status_text = "No duplicates"
            summary_desc = f"Clean: {stats.total_files_scanned:,} files scanned, no duplicates found"

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.archive_view.add_record(folder_path, summary_desc, now_str)

        state = self.folder_states.get(target_key)
        if state:
            state.status = "results"
            state.duplicate_groups = duplicate_groups
            state.stats = stats
            state.selected_paths = {
                os.path.normpath(f.path)
                for g in duplicate_groups
                for f in g.files
                if f.status == FileStatus.DUPLICATE
            }
            state.error_message = ""

        if self.active_folder_key == target_key:
            self.sidebar.status_value.setText(status_text)
            self.results.set_results(duplicate_groups, stats)

    def handle_scan_cancelled(
        self,
        folder_key: Optional[str] = None,
        worker: Optional[ScanWorker] = None,
    ) -> None:
        """Handle scan cancellation."""
        if worker is None or self.current_scan_worker is worker:
            self.current_scan_worker = None
        target_key = folder_key or self.current_scan_folder_key or self.active_folder_key
        state = self.folder_states.get(target_key)
        if state:
            state.status = "cancelled"
            state.duplicate_groups = []
            state.selected_paths = None

        if self.active_folder_key == target_key:
            self.sidebar.status_value.setText("Scan cancelled")
            self.results.show_cancelled_state(state.stats if state else None)

    def handle_scan_error(
        self,
        error_message: str,
        folder_key: Optional[str] = None,
        worker: Optional[ScanWorker] = None,
    ) -> None:
        """Handle unhandled scan errors."""
        if worker is None or self.current_scan_worker is worker:
            self.current_scan_worker = None
        target_key = folder_key or self.current_scan_folder_key or self.active_folder_key
        state = self.folder_states.get(target_key)
        if state:
            state.status = "error"
            state.error_message = error_message
            state.duplicate_groups = []
            state.selected_paths = None

        if self.active_folder_key == target_key:
            self.sidebar.status_value.setText("Scan error")
            self.results.show_error_state(error_message)

    def _render_folder_state(self, section: str) -> None:
        """Render the view for a specific folder section without showing stale results."""
        state = self.folder_states.get(section)
        if not state:
            self.results.show_empty_state()
            return

        if (
            self.current_scan_worker
            and self.current_scan_worker.isRunning()
            and self.current_scan_folder_key == section
        ):
            self.results.set_active_folder(
                folder_name=state.label,
                folder_path=state.path,
                can_scan=False,
                is_scanning=True,
                has_results=False,
            )
            self.results.show_scanning_state(state.path, reset_progress=False)
            self.sidebar.status_value.setText("Scanning...")
            return

        if state.status == "results" and state.stats is not None:
            self.results.set_active_folder(
                folder_name=state.label,
                folder_path=state.path,
                can_scan=True,
                is_scanning=False,
                has_results=True,
            )
            self.results.set_results(
                state.duplicate_groups,
                state.stats,
                selected_paths=state.selected_paths,
            )
            group_count = len(state.duplicate_groups)
            self.sidebar.status_value.setText(
                f"{group_count} duplicate group(s)" if group_count > 0 else "No duplicates"
            )
            return

        if state.status == "cancelled":
            self.results.set_active_folder(
                folder_name=state.label,
                folder_path=state.path,
                can_scan=True,
                is_scanning=False,
                has_results=False,
            )
            self.results.show_cancelled_state(state.stats)
            self.sidebar.status_value.setText("Scan cancelled")
            return

        if state.status == "error":
            self.results.set_active_folder(
                folder_name=state.label,
                folder_path=state.path,
                can_scan=True,
                is_scanning=False,
                has_results=False,
            )
            self.results.show_error_state(state.error_message or "Unknown scan error.")
            self.sidebar.status_value.setText("Scan error")
            return

        accessible, reason = check_folder_accessible(state.path)
        if accessible:
            state.status = "ready"
            state.error_message = ""
            self.results.show_folder_ready_state(state.label, state.path)
            self.sidebar.status_value.setText("Ready to scan")
        else:
            state.status = "missing"
            state.error_message = reason
            self.results.show_missing_folder_state(state.label, state.path, reason)
            self.sidebar.status_value.setText("Folder unavailable")

    def handle_section_change(self, section: str) -> None:
        """Handle sidebar navigation clicks without interrupting active tasks."""
        self._save_active_folder_selections()

        if section == "Settings":
            self.stacked_widget.setCurrentWidget(self.settings_view)
            return

        if section == "Archive":
            self.stacked_widget.setCurrentWidget(self.archive_view)
            return

        # Folder views: Switch to Results view and display that folder's isolated state
        self.active_folder_key = section
        self.stacked_widget.setCurrentWidget(self.results)
        self._render_folder_state(section)

    def handle_add_folder_selected(self, folder: str) -> None:
        """Handle custom folder selection from '+ Add Folder' button."""
        self.stacked_widget.setCurrentWidget(self.results)
        self.start_scan(folder)

    def handle_delete_requested(self, files_to_delete: list) -> None:
        """Execute explicit confirmation and trigger safe background file recycling."""
        if not files_to_delete:
            return

        if self.is_worker_active():
            QMessageBox.warning(
                self,
                "Operation in Progress",
                "Please wait for the current background operation to finish before recycling files.",
            )
            return

        protected_paths: Set[str] = set()
        for group in self.results.duplicate_groups:
            for file_info in group.files:
                if file_info.status == FileStatus.KEEP:
                    protected_paths.add(os.path.normpath(os.path.abspath(file_info.path)))

        # Defense-in-depth: never pass retained files to deletion
        safe_targets = [
            f for f in files_to_delete
            if f.get("status") != "Keep"
            and os.path.normcase(os.path.normpath(os.path.abspath(f.get("path", ""))))
            not in {os.path.normcase(p) for p in protected_paths}
        ]
        if not safe_targets:
            QMessageBox.warning(
                self,
                "Protected Files",
                "No eligible duplicate files are selected for recycling. Retained copies cannot be deleted.",
            )
            return

        # Explicit Confirmation Dialog
        dialog = DeletionConfirmationDialog(safe_targets, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        self.sidebar.status_value.setText("Recycling files...")
        self.results.action_bar.delete_button.setEnabled(False)
        self.current_delete_folder_key = self.active_folder_key

        # Launch DeleteWorker with strict full SHA-256 identity enforcement
        worker = DeleteWorker(
            files_to_delete=safe_targets,
            protected_paths=protected_paths,
            require_identity_hash=True,
            parent=self,
        )
        self.current_delete_worker = worker
        worker.deletion_completed.connect(
            lambda res, cnt, freed, w=worker: self.handle_deletion_completed(res, cnt, freed, w)
        )
        worker.deletion_cancelled.connect(
            lambda res, cnt, freed, w=worker: self.handle_deletion_cancelled(res, cnt, freed, w)
        )
        worker.deletion_error.connect(
            lambda err, w=worker: self.handle_deletion_error(err, w)
        )
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _sync_folder_state_after_deletion(
        self,
        target_key: Optional[str],
        results: List[DeletionResult],
    ) -> None:
        """Update cached FolderState and active ResultsContainer after deletion."""
        if target_key and target_key == self.active_folder_key:
            self.results.sync_post_deletion(results)
            self.results.action_bar.update_selection(list(self.results.selected_files.values()))
            state = self.folder_states.get(target_key)
            if state:
                state.duplicate_groups = list(self.results.duplicate_groups)
                state.stats = self.results.current_stats
                state.selected_paths = {
                    os.path.normpath(p) for p in self.results.selected_files.keys()
                }
        elif target_key and target_key in self.folder_states:
            state = self.folder_states[target_key]
            deleted_paths = {
                os.path.normcase(os.path.normpath(res.file_path))
                for res in results
                if res.success
            }
            if deleted_paths:
                remaining_groups: List[DuplicateGroup] = []
                for group in state.duplicate_groups:
                    group.files = [
                        f for f in group.files
                        if os.path.normcase(os.path.normpath(f.path)) not in deleted_paths
                    ]
                    if len(group.files) >= 2:
                        if not any(f.status == FileStatus.KEEP for f in group.files):
                            group.files[0].status = FileStatus.KEEP
                            group.group_name = group.files[0].name
                        remaining_groups.append(group)
                state.duplicate_groups = remaining_groups
                if state.selected_paths is not None:
                    state.selected_paths = {
                        p for p in state.selected_paths
                        if os.path.normcase(os.path.normpath(p)) not in deleted_paths
                    }
                if state.stats is not None:
                    state.stats = ScanStats(
                        total_files_scanned=state.stats.total_files_scanned,
                        total_size_scanned_bytes=state.stats.total_size_scanned_bytes,
                        duplicate_groups_count=len(remaining_groups),
                        duplicate_files_count=sum(len(g.files) - 1 for g in remaining_groups),
                        wasted_space_bytes=sum(g.wasted_size_bytes for g in remaining_groups),
                        duration_seconds=state.stats.duration_seconds,
                    )

    def handle_deletion_completed(
        self,
        results: list,
        succeeded: int,
        freed_bytes: int,
        worker: Optional[DeleteWorker] = None,
    ) -> None:
        """Synchronize results, log cleanup to archive, and notify user of deletion results."""
        if worker is None or self.current_delete_worker is worker:
            self.current_delete_worker = None
        target_key = self.current_delete_folder_key
        self._sync_folder_state_after_deletion(target_key, results)

        failed = [r for r in results if not r.success]
        self.sidebar.status_value.setText(f"{succeeded} files recycled")

        folder_label = (
            self.folder_states[target_key].path
            if target_key and target_key in self.folder_states
            else "Selected Files"
        )
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        if failed:
            self.archive_view.add_record(
                folder_label,
                f"Cleanup: {succeeded} file(s) recycled ({format_bytes(freed_bytes)} freed), {len(failed)} failed",
                now_str,
            )
            failed_lines = "\n".join(
                f"- {os.path.basename(r.file_path)}: {r.error_message}"
                for r in failed[:5]
            )
            if len(failed) > 5:
                failed_lines += f"\n... and {len(failed) - 5} more."

            QMessageBox.warning(
                self,
                "Recycle Bin Results",
                f"Recycled {succeeded} file(s), freeing {format_bytes(freed_bytes)}.\n\n"
                f"{len(failed)} file(s) could not be recycled:\n{failed_lines}",
            )
        else:
            self.archive_view.add_record(
                folder_label,
                f"Cleanup: {succeeded} file(s) moved to Recycle Bin ({format_bytes(freed_bytes)} freed)",
                now_str,
            )
            QMessageBox.information(
                self,
                "Recycle Bin Success",
                f"Successfully moved {succeeded} duplicate file(s) to the Windows Recycle Bin.\n"
                f"Recovered storage: {format_bytes(freed_bytes)}.\n\n"
                "Files can be restored from the Recycle Bin if needed.",
            )

    def handle_deletion_cancelled(
        self,
        results: list,
        succeeded: int,
        freed_bytes: int,
        worker: Optional[DeleteWorker] = None,
    ) -> None:
        """Handle cancelled deletion."""
        if worker is None or self.current_delete_worker is worker:
            self.current_delete_worker = None
        target_key = self.current_delete_folder_key
        self._sync_folder_state_after_deletion(target_key, results)
        self.sidebar.status_value.setText("Deletion cancelled")
        QMessageBox.information(
            self,
            "Deletion Aborted",
            f"Operation was cancelled. {succeeded} file(s) were moved to the Recycle Bin "
            f"({format_bytes(freed_bytes)} freed) before cancellation.",
        )

    def handle_deletion_error(
        self,
        error_message: str,
        worker: Optional[DeleteWorker] = None,
    ) -> None:
        """Handle unexpected deletion worker error."""
        if worker is None or self.current_delete_worker is worker:
            self.current_delete_worker = None
        self.sidebar.status_value.setText("Deletion error")
        self.results.action_bar.update_selection(list(self.results.selected_files.values()))
        QMessageBox.critical(
            self,
            "Recycle Bin Error",
            f"An error occurred while moving files to the Recycle Bin:\n{error_message}",
        )
