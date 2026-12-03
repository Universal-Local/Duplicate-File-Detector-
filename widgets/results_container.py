"""Dynamic results container for displaying duplicate file groups.

Renders duplicate groups, provides batch heuristic selectors ('Keep Oldest',
'Keep Newest', 'Keep Shortest Path'), supports individual copy retention toggles,
dynamically tracks recoverable storage, and synchronizes state after file recycling.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Set

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.models import DeletionResult, DuplicateGroup, FileStatus, ScanStats, format_bytes
from widgets.action_bar import ActionBar
from widgets.duplicate_card import DuplicateCard
from widgets.progress_panel import ProgressPanel


class ResultsContainer(QWidget):
    """Main results panel managing scan progress, duplicate group cards, and actions."""

    # Forward delete request for MainWindow / DeleteWorker handling
    delete_requested = Signal(list)
    scan_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.duplicate_groups: List[DuplicateGroup] = []
        self.current_stats: Optional[ScanStats] = None
        self.selected_files: Dict[str, Dict[str, Any]] = {}
        self.group_card_widgets: Dict[str, List[DuplicateCard]] = {}
        self.group_frames: Dict[str, QFrame] = {}
        self._active_folder_name: str = ""
        self._active_folder_path: str = ""
        self.setup_ui()

    def setup_ui(self) -> None:
        """Initialize base UI containers."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(12)

        # Header Section
        self.header_widget = QWidget()
        header_layout = QVBoxLayout(self.header_widget)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(4)

        self.heading = QLabel("Duplicate Detection")
        self.heading.setStyleSheet("font-size: 24px; font-weight: bold; color: white;")
        header_layout.addWidget(self.heading)

        self.subtitle = QLabel("Select a folder to start scanning for duplicate files.")
        self.subtitle.setStyleSheet("color: #92959c; font-size: 13px;")
        self.subtitle.setWordWrap(True)
        header_layout.addWidget(self.subtitle)

        main_layout.addWidget(self.header_widget)

        # Active Folder Bar
        self.folder_bar = QFrame()
        self.folder_bar.setObjectName("folderBar")
        self.folder_bar.setStyleSheet("""
            QFrame#folderBar {
                background-color: #202226;
                border: 1px solid #34373e;
                border-radius: 8px;
            }
            QPushButton#scanFolderBtn {
                background-color: #3d7bf0;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 7px 16px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton#scanFolderBtn:hover:!disabled {
                background-color: #508cf7;
            }
            QPushButton#scanFolderBtn:disabled {
                background-color: #34373e;
                color: #656870;
            }
        """)
        folder_bar_layout = QHBoxLayout(self.folder_bar)
        folder_bar_layout.setContentsMargins(14, 10, 14, 10)
        folder_bar_layout.setSpacing(12)

        folder_info_layout = QVBoxLayout()
        folder_info_layout.setSpacing(2)

        self.folder_name_label = QLabel("No folder selected")
        self.folder_name_label.setStyleSheet("color: white; font-size: 14px; font-weight: bold; border: none;")
        folder_info_layout.addWidget(self.folder_name_label)

        self.folder_path_label = QLabel("")
        self.folder_path_label.setStyleSheet("color: #92959c; font-size: 12px; border: none;")
        self.folder_path_label.setWordWrap(True)
        folder_info_layout.addWidget(self.folder_path_label)

        folder_bar_layout.addLayout(folder_info_layout, 1)

        self.scan_folder_btn = QPushButton("Scan Folder")
        self.scan_folder_btn.setObjectName("scanFolderBtn")
        self.scan_folder_btn.setEnabled(False)
        self.scan_folder_btn.clicked.connect(self.scan_requested.emit)
        folder_bar_layout.addWidget(self.scan_folder_btn)

        self.folder_bar.setVisible(False)
        main_layout.addWidget(self.folder_bar)

        # Progress Panel (Hidden by default, displayed during active scans)
        self.progress_panel = ProgressPanel()
        self.progress_panel.setVisible(False)
        main_layout.addWidget(self.progress_panel)

        # Batch Operations Toolbar (Hidden until results are available)
        self.batch_toolbar = QFrame()
        self.batch_toolbar.setStyleSheet("""
            QFrame {
                background-color: #1f2126;
                border: 1px solid #34373e;
                border-radius: 8px;
            }
            QPushButton {
                background-color: #2c2f36;
                color: #e8e8e8;
                border: 1px solid #41444c;
                border-radius: 5px;
                padding: 6px 12px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: #3d7bf0;
                color: white;
                border: 1px solid #508cf7;
            }
        """)
        batch_layout = QHBoxLayout(self.batch_toolbar)
        batch_layout.setContentsMargins(12, 8, 12, 8)
        batch_layout.setSpacing(8)

        batch_title = QLabel("Auto-Retention Rules:")
        batch_title.setStyleSheet("color: #b5b7bd; font-size: 12px; font-weight: bold; border: none;")
        batch_layout.addWidget(batch_title)

        btn_oldest = QPushButton("Keep Oldest")
        btn_oldest.setToolTip("Retain the earliest modified file in every group")
        btn_oldest.clicked.connect(lambda: self.apply_global_heuristic("oldest"))
        batch_layout.addWidget(btn_oldest)

        btn_newest = QPushButton("Keep Newest")
        btn_newest.setToolTip("Retain the most recently modified file in every group")
        btn_newest.clicked.connect(lambda: self.apply_global_heuristic("newest"))
        batch_layout.addWidget(btn_newest)

        btn_shortest = QPushButton("Keep Shortest Path")
        btn_shortest.setToolTip("Retain the file located at the shortest file path")
        btn_shortest.clicked.connect(lambda: self.apply_global_heuristic("shortest_path"))
        batch_layout.addWidget(btn_shortest)

        batch_layout.addStretch()

        btn_select_all = QPushButton("Select All Duplicates")
        btn_select_all.clicked.connect(self.select_all_duplicates)
        batch_layout.addWidget(btn_select_all)

        btn_deselect_all = QPushButton("Deselect All")
        btn_deselect_all.clicked.connect(self.deselect_all_duplicates)
        batch_layout.addWidget(btn_deselect_all)

        self.batch_toolbar.setVisible(False)
        main_layout.addWidget(self.batch_toolbar)

        # Scrollable Area for Duplicate Groups or Status Views
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        self.scroll_content = QWidget()
        self.results_layout = QVBoxLayout(self.scroll_content)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(15)

        self.scroll_area.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll_area, 1)

        # Action Bar (Bottom Bar)
        self.action_bar = ActionBar()
        self.action_bar.delete_requested.connect(self.handle_delete_requested)
        main_layout.addWidget(self.action_bar)

        # Show initial empty state
        self.show_empty_state()

    def set_active_folder(
        self,
        folder_name: str,
        folder_path: str,
        can_scan: bool = True,
        is_scanning: bool = False,
        has_results: bool = False,
    ) -> None:
        """Update the active folder banner and scan button state."""
        self._active_folder_name = folder_name
        self._active_folder_path = folder_path
        self.folder_name_label.setText(folder_name)
        self.folder_path_label.setText(folder_path)
        self.folder_bar.setVisible(bool(folder_path))

        if is_scanning:
            self.scan_folder_btn.setText("Scanning...")
            self.scan_folder_btn.setEnabled(False)
        elif has_results:
            self.scan_folder_btn.setText("Rescan Folder")
            self.scan_folder_btn.setEnabled(can_scan)
        else:
            self.scan_folder_btn.setText("Scan Folder")
            self.scan_folder_btn.setEnabled(can_scan)

    def clear_content_area(self) -> None:
        """Remove all existing child widgets from the scroll layout."""
        self.group_card_widgets.clear()
        self.group_frames.clear()
        self.selected_files.clear()

        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def show_empty_state(
        self,
        title: str = "Ready to Scan",
        message: str = "Choose a folder from the sidebar or click '+ Add Folder' to begin scanning.",
        heading: str = "Duplicate Detection",
        subtitle: str = "Select a folder to start scanning for duplicate files.",
        show_scan_cta: bool = False,
    ) -> None:
        """Display placeholder when no scan has been performed or no duplicates found."""
        self.progress_panel.setVisible(False)
        self.duplicate_groups = []
        self.clear_content_area()
        self.heading.setText(heading)
        self.subtitle.setText(subtitle)
        self.batch_toolbar.setVisible(False)
        self.action_bar.update_selection([])

        empty_frame = QFrame()
        empty_frame.setObjectName("emptyStateFrame")
        empty_frame.setStyleSheet("""
            QFrame#emptyStateFrame {
                background-color: #202226;
                border: 1px dashed #34373e;
                border-radius: 12px;
                padding: 36px;
            }
        """)
        empty_layout = QVBoxLayout(empty_frame)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.setSpacing(12)

        icon_label = QLabel("🔍")
        icon_label.setStyleSheet("font-size: 40px; border: none;")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setStyleSheet("color: white; font-size: 18px; font-weight: bold; border: none;")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(title_label)

        msg_label = QLabel(message)
        msg_label.setStyleSheet("color: #92959c; font-size: 13px; border: none;")
        msg_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg_label.setWordWrap(True)
        empty_layout.addWidget(msg_label)

        if show_scan_cta:
            cta_btn = QPushButton("Scan This Folder")
            cta_btn.setStyleSheet("""
                QPushButton {
                    background-color: #3d7bf0;
                    color: white;
                    border: none;
                    border-radius: 6px;
                    padding: 9px 22px;
                    font-size: 13px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #508cf7;
                }
            """)
            cta_btn.clicked.connect(self.scan_requested.emit)
            empty_layout.addWidget(cta_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.results_layout.addWidget(empty_frame)
        self.results_layout.addStretch()

    def show_folder_ready_state(self, folder_name: str, folder_path: str) -> None:
        """Display folder-specific ready state before a scan has been run."""
        self.current_stats = None
        self.set_active_folder(
            folder_name=folder_name,
            folder_path=folder_path,
            can_scan=True,
            is_scanning=False,
            has_results=False,
        )
        self.show_empty_state(
            title=f"Ready to Scan {folder_name}",
            message=f"Click 'Scan Folder' to scan for duplicate files in:\n{folder_path}",
            heading="Duplicate Detection",
            subtitle=f"{folder_name} — {folder_path}",
            show_scan_cta=True,
        )

    def show_missing_folder_state(self, folder_name: str, folder_path: str, reason: str) -> None:
        """Gracefully display an error card when a folder is missing or inaccessible."""
        self.progress_panel.setVisible(False)
        self.duplicate_groups = []
        self.current_stats = None
        self.clear_content_area()
        self.set_active_folder(
            folder_name=folder_name,
            folder_path=folder_path,
            can_scan=False,
            is_scanning=False,
            has_results=False,
        )
        self.heading.setText("Duplicate Detection")
        self.subtitle.setText(f"{folder_name} unavailable — {folder_path}")
        self.batch_toolbar.setVisible(False)
        self.action_bar.update_selection([])

        warn_frame = QFrame()
        warn_frame.setObjectName("missingFolderFrame")
        warn_frame.setStyleSheet("""
            QFrame#missingFolderFrame {
                background-color: #2c2320;
                border: 1px solid #6b4c35;
                border-radius: 10px;
                padding: 25px;
            }
        """)
        warn_layout = QVBoxLayout(warn_frame)
        warn_layout.setSpacing(10)

        warn_title = QLabel(f"Cannot Access {folder_name}")
        warn_title.setStyleSheet("color: #f6c177; font-size: 16px; font-weight: bold; border: none;")
        warn_layout.addWidget(warn_title)

        warn_text = QLabel(
            f"{reason}\n\nYou can select another section or use '+ Add Folder' to choose an accessible directory."
        )
        warn_text.setStyleSheet("color: #e8e8e8; font-size: 13px; border: none;")
        warn_text.setWordWrap(True)
        warn_layout.addWidget(warn_text)

        self.results_layout.addWidget(warn_frame)
        self.results_layout.addStretch()

    def show_scanning_state(self, folder_path: str, reset_progress: bool = True) -> None:
        """Prepare UI for an active scan."""
        self.duplicate_groups = []
        self.clear_content_area()
        self.heading.setText("Scanning in Progress...")
        self.subtitle.setText(f"Scanning target: {folder_path}")
        self.batch_toolbar.setVisible(False)
        self.action_bar.update_selection([])
        if self._active_folder_path:
            self.set_active_folder(
                folder_name=self._active_folder_name or os.path.basename(folder_path) or folder_path,
                folder_path=folder_path,
                can_scan=False,
                is_scanning=True,
                has_results=False,
            )
        if reset_progress:
            self.progress_panel.reset()
        self.progress_panel.setVisible(True)

    def show_cancelled_state(self, stats: Optional[ScanStats] = None) -> None:
        """Display message after user cancels a scan."""
        self.progress_panel.setVisible(False)
        scanned_count = stats.total_files_scanned if stats else 0
        if self._active_folder_path:
            self.set_active_folder(
                folder_name=self._active_folder_name,
                folder_path=self._active_folder_path,
                can_scan=True,
                is_scanning=False,
                has_results=False,
            )
        self.show_empty_state(
            title="Scan Cancelled by User",
            message=f"The scan was stopped early. {scanned_count:,} files were examined.",
            heading="Scan Cancelled",
            subtitle=f"Scan aborted after inspecting {scanned_count:,} files.",
            show_scan_cta=bool(self._active_folder_path),
        )

    def show_error_state(self, error_message: str) -> None:
        """Display error alert if a scan failed."""
        self.progress_panel.setVisible(False)
        self.duplicate_groups = []
        self.clear_content_area()
        self.heading.setText("Scan Failed")
        self.subtitle.setText("An unexpected error occurred during the scan.")
        self.batch_toolbar.setVisible(False)
        self.action_bar.update_selection([])
        if self._active_folder_path:
            self.set_active_folder(
                folder_name=self._active_folder_name,
                folder_path=self._active_folder_path,
                can_scan=True,
                is_scanning=False,
                has_results=False,
            )

        error_frame = QFrame()
        error_frame.setStyleSheet("""
            QFrame {
                background-color: #3b2224;
                border: 1px solid #733e41;
                border-radius: 10px;
                padding: 25px;
            }
        """)
        err_layout = QVBoxLayout(error_frame)
        err_layout.setSpacing(10)

        err_title = QLabel("Error Details")
        err_title.setStyleSheet("color: #ff958e; font-size: 16px; font-weight: bold; border: none;")
        err_layout.addWidget(err_title)

        err_text = QLabel(error_message)
        err_text.setStyleSheet("color: #e8e8e8; font-size: 13px; border: none;")
        err_text.setWordWrap(True)
        err_layout.addWidget(err_text)

        self.results_layout.addWidget(error_frame)
        self.results_layout.addStretch()

    def set_results(
        self,
        duplicate_groups: List[DuplicateGroup],
        stats: ScanStats,
        selected_paths: Optional[Set[str]] = None,
    ) -> None:
        """Populate the container with duplicate groups found by the scanner."""
        self.progress_panel.setVisible(False)
        self.current_stats = stats
        self.clear_content_area()
        self.duplicate_groups = duplicate_groups

        if self._active_folder_path:
            self.set_active_folder(
                folder_name=self._active_folder_name,
                folder_path=self._active_folder_path,
                can_scan=True,
                is_scanning=False,
                has_results=True,
            )

        if not duplicate_groups:
            self.show_empty_state(
                title="All Files Unique",
                message=f"Checked {stats.total_files_scanned:,} files. No duplicates detected.",
                heading="Scan Complete — No Duplicates Found",
                subtitle=(
                    f"Scanned {stats.total_files_scanned:,} files ({stats.formatted_total_size}) "
                    f"in {stats.duration_seconds:.2f}s. All files are unique!"
                ),
            )
            return

        # Results found: Update headers
        self.heading.setText("Duplicate Scan Results")
        self.subtitle.setText(
            f"Found {len(duplicate_groups):,} groups ({stats.duplicate_files_count:,} duplicates) "
            f"wasting {stats.formatted_wasted_space} across {stats.total_files_scanned:,} scanned files."
        )
        self.batch_toolbar.setVisible(True)

        # Build duplicate group frames
        for index, group in enumerate(duplicate_groups, start=1):
            group_frame = self._create_group_frame(index, group, selected_paths=selected_paths)
            self.group_frames[group.group_id] = group_frame
            self.results_layout.addWidget(group_frame)

        self.results_layout.addStretch()

        # Update action bar with initially marked duplicates
        self.action_bar.update_selection(list(self.selected_files.values()))

    def _create_group_frame(
        self,
        index: int,
        group: DuplicateGroup,
        selected_paths: Optional[Set[str]] = None,
    ) -> QFrame:
        """Create visual group frame containing the header and duplicate file cards."""
        group_frame = QFrame()
        group_frame.setObjectName("groupFrame")
        group_frame.setStyleSheet("""
            QFrame#groupFrame {
                background-color: #202226;
                border: 1px solid #34373e;
                border-radius: 10px;
            }
        """)

        group_layout = QVBoxLayout(group_frame)
        group_layout.setContentsMargins(14, 14, 14, 14)
        group_layout.setSpacing(12)

        # Group Header
        header = QHBoxLayout()

        title_label = QLabel(f"Group {index}: {group.group_name}")
        title_label.setStyleSheet("color: white; font-size: 14px; font-weight: bold; border: none;")
        header.addWidget(title_label)

        header.addStretch()

        meta_label = QLabel(
            f"{len(group.files)} copies  |  {format_bytes(group.file_size)} each  |  "
            f"Wasting {group.formatted_wasted_size}"
        )
        meta_label.setStyleSheet("color: #92959c; font-size: 12px; border: none;")
        header.addWidget(meta_label)

        group_layout.addLayout(header)

        # File Cards Container
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        card_list: List[DuplicateCard] = []

        for file_info in group.files:
            file_data = file_info.to_dict()
            is_dup = (file_info.status == FileStatus.DUPLICATE)
            if is_dup:
                if selected_paths is None:
                    is_selected = True
                else:
                    is_selected = os.path.normpath(file_info.path) in selected_paths
            else:
                is_selected = False

            card = DuplicateCard(file_data, selected_for_delete=is_selected)

            # Listen for checkbox selection changes
            card.selection_changed.connect(self._handle_card_selection_changed)
            # Listen for "Keep This Copy" button
            card.set_as_keep_requested.connect(
                lambda data, grp=group: self._handle_switch_keep(grp, data)
            )

            cards_layout.addWidget(card, 1)
            card_list.append(card)

            if is_dup and is_selected:
                self.selected_files[file_info.path] = file_data

        self.group_card_widgets[group.group_id] = card_list
        group_layout.addLayout(cards_layout)

        return group_frame

    def _handle_card_selection_changed(self, checked: bool, file_data: dict) -> None:
        """Handle individual file card checkbox selection toggle."""
        path = file_data["path"]
        if checked:
            self.selected_files[path] = file_data
        else:
            self.selected_files.pop(path, None)

        self.action_bar.update_selection(list(self.selected_files.values()))

    def _handle_switch_keep(self, group: DuplicateGroup, file_data: dict) -> None:
        """Switch the retained copy in a duplicate group and refresh that group's cards."""
        target_path = file_data["path"]
        group.mark_keep(target_path)
        self._refresh_group_ui(group)

    def _refresh_group_ui(self, group: DuplicateGroup) -> None:
        """Rebuild the cards for a single duplicate group without re-rendering the whole page."""
        old_frame = self.group_frames.get(group.group_id)
        if not old_frame:
            return

        # Remove existing file entries of this group from selected_files
        for f in group.files:
            self.selected_files.pop(f.path, None)

        # Find position of old frame in results_layout
        index = self.results_layout.indexOf(old_frame)
        if index < 0:
            return

        # Re-create group frame (new duplicates default to selected)
        group_number = list(self.group_frames.keys()).index(group.group_id) + 1
        new_frame = self._create_group_frame(group_number, group)

        self.results_layout.replaceWidget(old_frame, new_frame)
        old_frame.deleteLater()
        self.group_frames[group.group_id] = new_frame

        # Update action bar with updated selections
        self.action_bar.update_selection(list(self.selected_files.values()))

    def apply_global_heuristic(self, heuristic: str) -> None:
        """Apply a retention rule ('oldest', 'newest', 'shortest_path') across all groups."""
        if not self.duplicate_groups:
            return

        for group in self.duplicate_groups:
            group.apply_heuristic(heuristic)

        base_stats = self.current_stats
        total_scanned = (
            base_stats.total_files_scanned
            if base_stats
            else sum(len(g.files) for g in self.duplicate_groups)
        )
        total_size = base_stats.total_size_scanned_bytes if base_stats else 0
        duration = base_stats.duration_seconds if base_stats else 0.0

        # Re-render all groups with the new retention choices
        self.set_results(
            self.duplicate_groups,
            ScanStats(
                total_files_scanned=total_scanned,
                total_size_scanned_bytes=total_size,
                duplicate_groups_count=len(self.duplicate_groups),
                duplicate_files_count=sum(len(g.files) - 1 for g in self.duplicate_groups),
                wasted_space_bytes=sum(g.wasted_size_bytes for g in self.duplicate_groups),
                duration_seconds=duration,
            ),
        )

    def select_all_duplicates(self) -> None:
        """Select all eligible duplicate files (excluding kept files) for deletion."""
        for card_list in self.group_card_widgets.values():
            for card in card_list:
                if card.file_data.get("status") == "Duplicate":
                    card.set_selected_for_delete(True)

    def deselect_all_duplicates(self) -> None:
        """Deselect all files in all groups."""
        for card_list in self.group_card_widgets.values():
            for card in card_list:
                card.set_selected_for_delete(False)

    def sync_post_deletion(self, deletion_results: List[DeletionResult]) -> None:
        """Update duplicate groups and selection after files have been moved to the Recycle Bin.

        Removes successfully deleted files from their groups, eliminates groups that
        now contain fewer than 2 files, and updates all counters and metrics.
        """
        deleted_paths: Set[str] = {
            os.path.normcase(os.path.normpath(res.file_path))
            for res in deletion_results
            if res.success
        }

        if not deleted_paths:
            self.action_bar.update_selection(list(self.selected_files.values()))
            return

        # Prune deleted paths from selected files
        for path in list(self.selected_files.keys()):
            if os.path.normcase(os.path.normpath(path)) in deleted_paths:
                self.selected_files.pop(path, None)

        remaining_selected = {os.path.normpath(p) for p in self.selected_files.keys()}

        # Update groups
        remaining_groups: List[DuplicateGroup] = []
        for group in self.duplicate_groups:
            group.files = [
                f for f in group.files
                if os.path.normcase(os.path.normpath(f.path)) not in deleted_paths
            ]
            # Only groups with 2 or more files remain duplicates
            if len(group.files) >= 2:
                # Ensure at least one copy is marked KEEP
                has_keep = any(f.status == FileStatus.KEEP for f in group.files)
                if not has_keep:
                    group.files[0].status = FileStatus.KEEP
                    group.group_name = group.files[0].name
                    remaining_selected.discard(os.path.normpath(group.files[0].path))
                remaining_groups.append(group)

        base_stats = self.current_stats
        total_scanned = (
            base_stats.total_files_scanned
            if base_stats
            else sum(len(g.files) for g in remaining_groups)
        )
        total_size = base_stats.total_size_scanned_bytes if base_stats else 0
        duration = base_stats.duration_seconds if base_stats else 0.0

        updated_stats = ScanStats(
            total_files_scanned=total_scanned,
            total_size_scanned_bytes=total_size,
            duplicate_groups_count=len(remaining_groups),
            duplicate_files_count=sum(len(g.files) - 1 for g in remaining_groups),
            wasted_space_bytes=sum(g.wasted_size_bytes for g in remaining_groups),
            duration_seconds=duration,
        )

        self.set_results(remaining_groups, updated_stats, selected_paths=remaining_selected)

    def handle_delete_requested(self, files: list) -> None:
        """Forward delete request to MainWindow for confirmation dialog and execution."""
        self.delete_requested.emit(files)
