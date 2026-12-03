from __future__ import annotations

import os
from typing import Dict

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class Sidebar(QWidget):
    """Left navigation sidebar with standard folders, custom folders, Archive, and Settings."""

    # Signals communicate events to other components
    section_changed = Signal(str)
    folder_selected = Signal(str)

    def __init__(self):
        super().__init__()

        self.setFixedWidth(230)
        self.nav_buttons: Dict[str, QPushButton] = {}
        self.custom_folder_keys: Dict[str, str] = {}  # key -> norm_path

        self.setStyleSheet("""
            Sidebar {
                background-color: #222429;
                border-radius: 10px;
            }

            QLabel {
                color: #eeeeee;
            }

            QPushButton {
                background-color: transparent;
                color: #b5b7bd;
                border: none;
                padding: 10px 12px;
                text-align: left;
                border-radius: 6px;
                font-size: 14px;
            }

            QPushButton:hover {
                background-color: #34373e;
                color: white;
            }
        """)

        self.setup_ui()

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 18, 12, 12)
        layout.setSpacing(6)

        title = QLabel("Duplicate Finder")
        title.setStyleSheet("""
            font-size: 19px;
            font-weight: bold;
        """)

        layout.addWidget(title)
        layout.addSpacing(12)

        # Add Folder button
        self.add_folder_btn = QPushButton("+  Add Folder")
        self.add_folder_btn.setStyleSheet("""
            QPushButton {
                background-color: #2c2f36;
                color: #ffffff;
                border: 1px solid #41444c;
                padding: 10px 12px;
                text-align: left;
                border-radius: 6px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #3d7bf0;
                border: 1px solid #508cf7;
            }
        """)
        self.add_folder_btn.clicked.connect(self.open_folder_picker)
        layout.addWidget(self.add_folder_btn)

        layout.addSpacing(10)

        # Standard Folder Navigation
        for section in ("Downloads", "Pictures", "Documents"):
            button = QPushButton(section)
            button.clicked.connect(
                lambda checked=False, name=section: self.select_section(name)
            )
            layout.addWidget(button)
            self.nav_buttons[section] = button

        # Custom folders container (populated dynamically when "+ Add Folder" is used)
        self.custom_folders_header = QLabel("CUSTOM FOLDERS")
        self.custom_folders_header.setStyleSheet(
            "color: #858991; font-size: 10px; font-weight: bold; padding: 8px 6px 2px 6px;"
        )
        self.custom_folders_header.setVisible(False)
        layout.addWidget(self.custom_folders_header)

        self.custom_folders_layout = QVBoxLayout()
        self.custom_folders_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_folders_layout.setSpacing(4)
        layout.addLayout(self.custom_folders_layout)

        layout.addSpacing(8)

        # App Sections
        for section in ("Archive", "Settings"):
            button = QPushButton(section)
            button.clicked.connect(
                lambda checked=False, name=section: self.select_section(name)
            )
            layout.addWidget(button)
            self.nav_buttons[section] = button

        layout.addStretch()

        # Status panel
        status_panel = QFrame()
        status_panel.setStyleSheet("""
            QFrame {
                background-color: #303238;
                border-radius: 8px;
            }
        """)

        status_layout = QVBoxLayout(status_panel)

        status_title = QLabel("Scanning status")
        self.status_value = QLabel("Ready to scan")
        self.status_value.setWordWrap(True)

        status_title.setStyleSheet("font-weight: bold;")

        status_layout.addWidget(status_title)
        status_layout.addWidget(self.status_value)

        layout.addWidget(status_panel)

        # Initial selection
        self.select_section("Downloads", emit_signal=False)

    @staticmethod
    def custom_key_for_path(folder_path: str) -> str:
        """Build a stable section key for a custom folder path."""
        norm = os.path.normpath(os.path.abspath(folder_path))
        return f"custom:{os.path.normcase(norm)}"

    def add_custom_folder(self, folder_path: str, emit_signal: bool = False) -> str:
        """Register and display a custom folder button in the sidebar."""
        norm_path = os.path.normpath(os.path.abspath(folder_path))
        key = self.custom_key_for_path(norm_path)

        if key not in self.nav_buttons:
            display_name = os.path.basename(norm_path) or norm_path
            button = QPushButton(f"📁  {display_name}")
            button.setToolTip(norm_path)
            button.clicked.connect(
                lambda checked=False, name=key: self.select_section(name)
            )
            self.custom_folders_layout.addWidget(button)
            self.nav_buttons[key] = button
            self.custom_folder_keys[key] = norm_path
            self.custom_folders_header.setVisible(True)

        self.select_section(key, emit_signal=emit_signal)
        return key

    def select_section(self, section: str, emit_signal: bool = True) -> None:
        """Highlight the active navigation item and optionally emit section_changed."""
        for name, button in self.nav_buttons.items():
            if name == section:
                button.setStyleSheet("""
                    background-color: #41444c;
                    color: white;
                    font-weight: bold;
                """)
            else:
                button.setStyleSheet("")

        if emit_signal:
            self.section_changed.emit(section)

    def open_folder_picker(self) -> None:
        """Prompt user to choose a custom directory to scan."""
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Folder",
        )

        if folder:
            self.folder_selected.emit(folder)
            self.status_value.setText("Folder selected")
