"""Settings view widget.

Allows users to configure scan preferences (minimum/maximum file size, excluded
folders, excluded extensions, symlink rules), validates input constraints, and
persists preferences between launches.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.config import (
    DEFAULT_EXCLUDED_EXTENSIONS,
    DEFAULT_EXCLUDED_FOLDERS,
    load_settings,
    sanitize_extensions,
    sanitize_folders,
    save_settings,
    validate_settings,
)
from core.models import ScanSettings


class SettingsView(QWidget):
    """View panel for managing and persisting scanner configuration."""

    settings_saved = Signal(ScanSettings)

    def __init__(self, parent=None, config_path: Optional[Path] = None):
        super().__init__(parent)
        self.config_path = config_path
        self.current_settings = load_settings(config_path=self.config_path)
        self.setup_ui()
        self.apply_settings_to_ui(self.current_settings)

    def setup_ui(self) -> None:
        """Initialize UI controls and dark styling."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(15)

        # Header Section
        header = QVBoxLayout()
        header.setSpacing(4)

        title = QLabel("Application Settings")
        title.setStyleSheet("font-size: 24px; font-weight: bold; color: white;")
        header.addWidget(title)

        subtitle = QLabel("Configure scan filters, exclusions, and safety rules.")
        subtitle.setStyleSheet("color: #92959c; font-size: 13px;")
        header.addWidget(subtitle)

        main_layout.addLayout(header)

        # Scrollable form container
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        form_layout = QVBoxLayout(container)
        form_layout.setContentsMargins(0, 0, 4, 0)
        form_layout.setSpacing(16)

        # 1. File Size Filters Card
        size_card, size_layout = self._create_card("File Size Filters")

        min_row = QHBoxLayout()
        min_label = QLabel("Minimum File Size (KB):")
        min_label.setStyleSheet("color: #e8e8e8; font-size: 13px;")
        self.min_size_spin = QSpinBox()
        self.min_size_spin.setRange(0, 10_000_000)
        self.min_size_spin.setSuffix(" KB")
        self.min_size_spin.setFixedWidth(150)
        self.min_size_spin.setStyleSheet(self._input_style())
        min_row.addWidget(min_label)
        min_row.addStretch()
        min_row.addWidget(self.min_size_spin)
        size_layout.addLayout(min_row)

        max_row = QHBoxLayout()
        self.enable_max_check = QCheckBox("Enable Maximum File Size Limit (MB):")
        self.enable_max_check.setStyleSheet(self._checkbox_style())

        self.max_size_spin = QSpinBox()
        self.max_size_spin.setRange(1, 100_000)
        self.max_size_spin.setSuffix(" MB")
        self.max_size_spin.setFixedWidth(150)
        self.max_size_spin.setStyleSheet(self._input_style())

        self.enable_max_check.toggled.connect(self.max_size_spin.setEnabled)

        max_row.addWidget(self.enable_max_check)
        max_row.addStretch()
        max_row.addWidget(self.max_size_spin)
        size_layout.addLayout(max_row)

        size_hint = QLabel("Set Minimum File Size to 0 KB to include empty (0-byte) files.")
        size_hint.setStyleSheet("color: #92959c; font-size: 12px;")
        size_layout.addWidget(size_hint)

        form_layout.addWidget(size_card)

        # 2. Excluded Folders Card (Editable List)
        folder_card, folder_layout = self._create_card("Excluded Folders")

        folder_desc = QLabel(
            "Directories matching these names will be skipped during scans (double-click an entry to edit):"
        )
        folder_desc.setStyleSheet("color: #92959c; font-size: 12px;")
        folder_desc.setWordWrap(True)
        folder_layout.addWidget(folder_desc)

        self.folder_list = QListWidget()
        self.folder_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.folder_list.setMinimumHeight(130)
        self.folder_list.setMaximumHeight(180)
        self.folder_list.setStyleSheet(self._list_style())
        folder_layout.addWidget(self.folder_list)

        folder_controls = QHBoxLayout()
        folder_controls.setSpacing(8)

        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Add folder name (e.g. node_modules, build)...")
        self.folder_edit.setStyleSheet(self._input_style())
        self.folder_edit.returnPressed.connect(self.add_excluded_folder)
        folder_controls.addWidget(self.folder_edit, 1)

        self.add_folder_btn = QPushButton("Add")
        self.add_folder_btn.setStyleSheet(self._secondary_button_style())
        self.add_folder_btn.clicked.connect(self.add_excluded_folder)
        folder_controls.addWidget(self.add_folder_btn)

        self.remove_folder_btn = QPushButton("Remove Selected")
        self.remove_folder_btn.setStyleSheet(self._danger_outline_button_style())
        self.remove_folder_btn.clicked.connect(self.remove_selected_folders)
        folder_controls.addWidget(self.remove_folder_btn)

        folder_layout.addLayout(folder_controls)
        form_layout.addWidget(folder_card)

        # 3. Excluded Extensions Card (Editable List)
        ext_card, ext_layout = self._create_card("Excluded File Extensions")

        ext_desc = QLabel(
            "Files ending with these extensions will be ignored (e.g. .tmp, .bak, .log):"
        )
        ext_desc.setStyleSheet("color: #92959c; font-size: 12px;")
        ext_desc.setWordWrap(True)
        ext_layout.addWidget(ext_desc)

        self.ext_list = QListWidget()
        self.ext_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ext_list.setMinimumHeight(110)
        self.ext_list.setMaximumHeight(160)
        self.ext_list.setStyleSheet(self._list_style())
        ext_layout.addWidget(self.ext_list)

        ext_controls = QHBoxLayout()
        ext_controls.setSpacing(8)

        self.ext_edit = QLineEdit()
        self.ext_edit.setPlaceholderText("Add extension (e.g. .tmp or tmp)...")
        self.ext_edit.setStyleSheet(self._input_style())
        self.ext_edit.returnPressed.connect(self.add_excluded_extension)
        ext_controls.addWidget(self.ext_edit, 1)

        self.add_ext_btn = QPushButton("Add")
        self.add_ext_btn.setStyleSheet(self._secondary_button_style())
        self.add_ext_btn.clicked.connect(self.add_excluded_extension)
        ext_controls.addWidget(self.add_ext_btn)

        self.remove_ext_btn = QPushButton("Remove Selected")
        self.remove_ext_btn.setStyleSheet(self._danger_outline_button_style())
        self.remove_ext_btn.clicked.connect(self.remove_selected_extensions)
        ext_controls.addWidget(self.remove_ext_btn)

        ext_layout.addLayout(ext_controls)
        form_layout.addWidget(ext_card)

        # 4. Symlink Handling Card
        symlink_card, sym_layout = self._create_card("Symlink and Junction Policy")

        self.symlink_check = QCheckBox(
            "Follow directory symlinks and junctions (Caution: may increase scan time)"
        )
        self.symlink_check.setStyleSheet(self._checkbox_style())
        sym_layout.addWidget(self.symlink_check)

        form_layout.addWidget(symlink_card)

        form_layout.addStretch()
        scroll.setWidget(container)
        main_layout.addWidget(scroll, 1)

        # Inline Feedback Banner
        self.feedback_label = QLabel()
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setVisible(False)
        main_layout.addWidget(self.feedback_label)

        # Bottom Buttons
        btn_layout = QHBoxLayout()

        self.reset_btn = QPushButton("Reset to Defaults")
        self.reset_btn.setStyleSheet(self._secondary_button_style(padding="9px 18px"))
        self.reset_btn.clicked.connect(self.reset_defaults)
        btn_layout.addWidget(self.reset_btn)

        btn_layout.addStretch()

        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setStyleSheet("""
            QPushButton {
                background-color: #3d7bf0;
                color: white;
                border-radius: 6px;
                padding: 9px 24px;
                font-weight: bold;
                font-size: 13px;
                border: none;
            }
            QPushButton:hover {
                background-color: #508cf7;
            }
        """)
        self.save_btn.clicked.connect(self.save_current_settings)
        btn_layout.addWidget(self.save_btn)

        main_layout.addLayout(btn_layout)

    def _create_card(self, title: str) -> Tuple[QFrame, QVBoxLayout]:
        """Create a styled card container and return (card, inner_layout)."""
        card = QFrame()
        card.setObjectName("settingsCard")
        card.setStyleSheet("""
            QFrame#settingsCard {
                background-color: #202226;
                border: 1px solid #34373e;
                border-radius: 10px;
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)

        header = QLabel(title)
        header.setStyleSheet("color: white; font-size: 14px; font-weight: bold; border: none;")
        card_layout.addWidget(header)
        return card, card_layout

    @staticmethod
    def _input_style() -> str:
        """Standard input control styling."""
        return """
            QLineEdit, QSpinBox {
                background-color: #17181b;
                color: white;
                border: 1px solid #41444c;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 13px;
            }
            QLineEdit:focus, QSpinBox:focus {
                border: 1px solid #3d7bf0;
            }
            QSpinBox:disabled {
                color: #6c7079;
                background-color: #1b1d21;
                border: 1px solid #2e3138;
            }
        """

    @staticmethod
    def _checkbox_style() -> str:
        return """
            QCheckBox {
                color: #e8e8e8;
                font-size: 13px;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1px solid #5a5e69;
                background-color: #17181b;
            }
            QCheckBox::indicator:checked {
                background-color: #3d7bf0;
                border: 1px solid #508cf7;
            }
        """

    @staticmethod
    def _list_style() -> str:
        return """
            QListWidget {
                background-color: #17181b;
                color: #e8e8e8;
                border: 1px solid #41444c;
                border-radius: 6px;
                padding: 4px;
                font-size: 13px;
            }
            QListWidget::item {
                padding: 4px 8px;
                border-radius: 4px;
            }
            QListWidget::item:selected {
                background-color: #3d7bf0;
                color: white;
            }
            QListWidget::item:hover:!selected {
                background-color: #292c32;
            }
        """

    @staticmethod
    def _secondary_button_style(padding: str = "6px 14px") -> str:
        return f"""
            QPushButton {{
                background-color: #2c2f36;
                color: #e8e8e8;
                border: 1px solid #41444c;
                border-radius: 6px;
                padding: {padding};
                font-weight: bold;
                font-size: 13px;
            }}
            QPushButton:hover {{
                background-color: #383b44;
                color: white;
            }}
        """

    @staticmethod
    def _danger_outline_button_style() -> str:
        return """
            QPushButton {
                background-color: #2c2f36;
                color: #ff958e;
                border: 1px solid #542e30;
                border-radius: 6px;
                padding: 6px 14px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #542e30;
                color: white;
            }
        """

    def show_feedback(self, message: str, level: str = "info") -> None:
        """Display inline status feedback ('success', 'error', or 'info')."""
        palette = {
            "success": ("#1b3b2d", "#2e6852", "#75d6aa"),
            "error": ("#3b2224", "#733e41", "#ff958e"),
            "info": ("#1f2c44", "#355187", "#9cc2ff"),
        }
        bg, border, fg = palette.get(level, palette["info"])
        self.feedback_label.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
            "border-radius: 6px; padding: 8px 12px; font-size: 13px;"
        )
        self.feedback_label.setText(message)
        self.feedback_label.setVisible(True)

    @staticmethod
    def _populate_list(list_widget: QListWidget, values: List[str]) -> None:
        """Populate a QListWidget with editable text items."""
        list_widget.clear()
        for val in sorted(values):
            item = QListWidgetItem(val)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            list_widget.addItem(item)

    @staticmethod
    def _collect_list_values(list_widget: QListWidget) -> List[str]:
        """Extract all non-empty item strings from a QListWidget."""
        values: List[str] = []
        for i in range(list_widget.count()):
            text = list_widget.item(i).text().strip()
            if text:
                values.append(text)
        return values

    def apply_settings_to_ui(self, settings: ScanSettings) -> None:
        """Synchronize all UI controls with the provided ScanSettings."""
        self.min_size_spin.setValue(max(0, settings.min_size_bytes // 1024))
        has_max = settings.max_size_bytes is not None
        self.enable_max_check.setChecked(has_max)
        max_val_mb = max(1, settings.max_size_bytes // (1024 * 1024)) if has_max else 500
        self.max_size_spin.setValue(max_val_mb)
        self.max_size_spin.setEnabled(has_max)

        self._populate_list(self.folder_list, list(settings.excluded_folders))
        self.folder_edit.clear()

        self._populate_list(self.ext_list, list(settings.excluded_extensions))
        self.ext_edit.clear()

        self.symlink_check.setChecked(settings.follow_symlinks)

    def add_excluded_folder(self) -> bool:
        """Validate and add folder name(s) from folder_edit into folder_list."""
        raw = self.folder_edit.text().strip()
        if not raw:
            self.show_feedback("Enter a folder name to add to the exclusion list.", "error")
            return False

        candidates = sanitize_folders([p for p in raw.split(",") if p.strip()])
        if not candidates:
            self.show_feedback("Enter a valid folder name to exclude.", "error")
            return False

        valid, errors = validate_settings(0, None, candidates, set(), False)
        if not valid:
            self.show_feedback("Cannot add folder: " + "; ".join(errors), "error")
            return False

        existing = set(self._collect_list_values(self.folder_list))
        added = candidates - existing
        merged = sorted(existing | candidates)
        self._populate_list(self.folder_list, merged)
        self.folder_edit.clear()

        if added:
            self.show_feedback(f"Added excluded folder(s): {', '.join(sorted(added))}", "info")
        else:
            self.show_feedback("Folder is already in the excluded list.", "info")
        return True

    def remove_selected_folders(self) -> int:
        """Remove currently selected items from folder_list."""
        selected = self.folder_list.selectedItems()
        if not selected:
            self.show_feedback("Select one or more excluded folders to remove.", "info")
            return 0
        for item in selected:
            row = self.folder_list.row(item)
            self.folder_list.takeItem(row)
        self.show_feedback(f"Removed {len(selected)} folder(s) from the list. Click 'Save Settings' to persist.", "info")
        return len(selected)

    def add_excluded_extension(self) -> bool:
        """Validate and add extension(s) from ext_edit into ext_list."""
        raw = self.ext_edit.text().strip()
        if not raw:
            self.show_feedback("Enter a file extension (e.g. .tmp) to exclude.", "error")
            return False

        candidates = sanitize_extensions([p for p in raw.split(",") if p.strip()])
        if not candidates:
            self.show_feedback("Enter a valid file extension to exclude.", "error")
            return False

        valid, errors = validate_settings(0, None, set(), candidates, False)
        if not valid:
            self.show_feedback("Cannot add extension: " + "; ".join(errors), "error")
            return False

        existing = set(self._collect_list_values(self.ext_list))
        added = candidates - existing
        merged = sorted(existing | candidates)
        self._populate_list(self.ext_list, merged)
        self.ext_edit.clear()

        if added:
            self.show_feedback(f"Added excluded extension(s): {', '.join(sorted(added))}", "info")
        else:
            self.show_feedback("Extension is already in the excluded list.", "info")
        return True

    def remove_selected_extensions(self) -> int:
        """Remove currently selected items from ext_list."""
        selected = self.ext_list.selectedItems()
        if not selected:
            self.show_feedback("Select one or more excluded extensions to remove.", "info")
            return 0
        for item in selected:
            row = self.ext_list.row(item)
            self.ext_list.takeItem(row)
        self.show_feedback(f"Removed {len(selected)} extension(s) from the list. Click 'Save Settings' to persist.", "info")
        return len(selected)

    def save_current_settings(self) -> bool:
        """Validate input fields and persist settings. Returns True on success."""
        min_bytes = self.min_size_spin.value() * 1024
        max_bytes = (
            (self.max_size_spin.value() * 1024 * 1024)
            if self.enable_max_check.isChecked()
            else None
        )

        raw_folders = self._collect_list_values(self.folder_list)
        if self.folder_edit.text().strip():
            raw_folders.extend([f.strip() for f in self.folder_edit.text().split(",") if f.strip()])

        raw_exts = self._collect_list_values(self.ext_list)
        if self.ext_edit.text().strip():
            raw_exts.extend([e.strip() for e in self.ext_edit.text().split(",") if e.strip()])

        folders = sanitize_folders(raw_folders)
        exts = sanitize_extensions(raw_exts)
        symlinks = self.symlink_check.isChecked()

        is_valid, errors = validate_settings(min_bytes, max_bytes, folders, exts, symlinks)
        if not is_valid:
            self.show_feedback("Validation error: " + " | ".join(errors), "error")
            return False

        new_settings = ScanSettings(
            min_size_bytes=min_bytes,
            max_size_bytes=max_bytes,
            excluded_folders=folders,
            excluded_extensions=exts,
            follow_symlinks=symlinks,
        )

        success, save_errors = save_settings(new_settings, config_path=self.config_path)
        if success:
            self.current_settings = new_settings
            self.apply_settings_to_ui(new_settings)
            self.settings_saved.emit(new_settings)
            self.show_feedback("Settings validated and saved successfully.", "success")
            return True

        self.show_feedback("Unable to save settings: " + " | ".join(save_errors), "error")
        return False

    def reset_defaults(self) -> None:
        """Reset fields to default system preferences."""
        default_settings = ScanSettings(
            min_size_bytes=0,
            max_size_bytes=None,
            excluded_folders=set(DEFAULT_EXCLUDED_FOLDERS),
            excluded_extensions=set(DEFAULT_EXCLUDED_EXTENSIONS),
            follow_symlinks=False,
        )
        self.apply_settings_to_ui(default_settings)
        self.show_feedback(
            "Default settings restored. Click 'Save Settings' to persist changes.",
            "info",
        )
