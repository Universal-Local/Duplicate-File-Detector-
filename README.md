# Duplicate File Detector

A Windows desktop application built with Python and PySide6 for detecting and safely recycling duplicate files.

## Overview and Features

- **Multi-Stage Duplicate Detection Pipeline**:
  1. **Directory Traversal & Size Binning**: Recursively scans directories while respecting exclusion rules and symlink policies, immediately discarding unique file sizes.
  2. **Quick Partial Hashing**: Computes a 16 KB SHA-256 sample (`quick_sha256_sample`) to eliminate non-matching size collisions quickly.
  3. **Full Cryptographic Hashing**: Computes streaming chunked SHA-256 digests (`compute_sha256`) across full file contents for candidate matches.
- **Folder-Specific Navigation**:
  - Dedicated sidebar views for **Downloads**, **Pictures**, and **Documents** (resolved via Windows User Shell Folders with fallback to the user home directory).
  - **+ Add Folder** support for selecting and scanning custom directories independently.
  - Per-folder state isolation so switching between folders, **Archive**, and **Settings** never leaks stale results or interrupts running operations.
  - Graceful handling of missing or permission-restricted folders.
- **Interactive Results & Auto-Retention**:
  - Visual duplicate group cards showing file paths, sizes, modification dates, and `Keep` / `Duplicate` badges.
  - One-click retention switching (`Keep This Copy`) and global heuristics (`Keep Oldest`, `Keep Newest`, `Keep Shortest Path`), plus `Select All Duplicates` and `Deselect All`.
  - Live recoverable storage calculation in the bottom action bar.
- **Safe Recycle Bin Deletion**:
  - Moves duplicates strictly to the Windows Recycle Bin via `send2trash` (never permanently deletes files).
  - Pre-deletion revalidation checks existence, regular-file status, size, modification timestamp, protected-path membership, and a **fresh full SHA-256 verification** immediately before recycling.
  - Explicit confirmation modal (`DeletionConfirmationDialog`) listing all target paths and recoverable space.
- **Persistent Application Settings**:
  - Configurable minimum/maximum file size limits, editable excluded folders list, editable excluded file extensions list, and symlink/junction traversal toggle.
  - Settings are validated and persisted to `%APPDATA%\DuplicateFileDetector\settings.json`.
- **Scan History & Archive**:
  - Logs completed scans and cleanup summaries with timestamps in the **Archive** view.

## Installation (From Source)

### Prerequisites
- Windows 10 or Windows 11
- Python 3.10+ (tested on Python 3.14.3)

### Setup Virtual Environment
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

To also build the standalone Windows executable, install the build-only dependency:
```powershell
pip install -r requirements-build.txt
```

## Running from Source

With the virtual environment activated:
```powershell
python main.py
```

Or without activating the environment:
```powershell
.venv\Scripts\python.exe main.py
```

You can also launch the development version on Windows using [Launch Duplicate detector.bat](Launch%20Duplicate%20detector.bat).

### Running the Automated Test Suite
```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Building the Standalone Executable

Runtime dependencies (`requirements.txt`) are separated from packaging dependencies (`requirements-build.txt`). The PyInstaller configuration is defined in `DuplicateFileDetector.spec`.

```powershell
.venv\Scripts\pyinstaller.exe DuplicateFileDetector.spec --clean --noconfirm
```

The packaged folder output is created at:
```text
dist\DuplicateFileDetector\DuplicateFileDetector.exe
```

## Running the Packaged Application

Double-click `dist\DuplicateFileDetector\DuplicateFileDetector.exe` or launch it from PowerShell/CMD:
```powershell
.\dist\DuplicateFileDetector\DuplicateFileDetector.exe
```

The executable is standalone and does not require Python or the `.venv` virtual environment to be installed or active. Keep `DuplicateFileDetector.exe` together with its `_internal` folder inside `dist\DuplicateFileDetector\`.

## Usage Instructions

1. **Choose a Folder**: Select **Downloads**, **Pictures**, or **Documents** in the left sidebar, or click **+ Add Folder** to pick any custom folder.
2. **Start a Scan**: Click **Scan Folder** (or **Scan This Folder**) to begin scanning. Use **Cancel Scan** at any time to stop cleanly.
3. **Review Duplicates**:
   - Inspect each group card. One copy is marked **Keep** (`★ Retained`) and remaining copies are marked **Duplicate**.
   - Click **Keep This Copy** on any card to change which file is retained, or apply a global rule (**Keep Oldest**, **Keep Newest**, **Keep Shortest Path**).
   - Check/uncheck individual duplicate files or use **Select All Duplicates** / **Deselect All**.
4. **Move Duplicates to Recycle Bin**:
   - Click **Delete Selected Duplicates** in the bottom bar.
   - Review the file list and recoverable storage in the confirmation dialog, then click **Move to Recycle Bin**.
5. **View History**: Open **Archive** in the sidebar to inspect recorded scans and cleanups from the current session.

## Settings and Folder Navigation

Open **Settings** from the sidebar to customize scan behavior:
- **File Size Filters**:
  - **Minimum File Size (KB)**: Skips files smaller than the specified threshold. Set to `0 KB` to include empty (`0`-byte) files.
  - **Enable Maximum File Size Limit (MB)**: Optional upper cap on scanned file sizes. Must be greater than or equal to the minimum file size.
- **Excluded Folders**: View, inline-edit (double-click), add, or remove directory names skipped during traversal (e.g., `.git`, `.venv`, `node_modules`, `$RECYCLE.BIN`).
- **Excluded File Extensions**: View, inline-edit, add, or remove ignored extensions (e.g., `.tmp`, `.bak`, `.log`, `.sys`). Leading periods are normalized automatically.
- **Symlink and Junction Policy**: Disabled by default to avoid directory loops and duplicate counting across linked paths.
- **Save Settings / Reset to Defaults**: **Save Settings** validates inputs, applies them immediately, and writes them to `%APPDATA%\DuplicateFileDetector\settings.json`. **Reset to Defaults** restores default values in the form.

Each standard folder (**Downloads**, **Pictures**, **Documents**) and any custom folder added via **+ Add Folder** tracks its own results, selection state, and scan status independently so switching tabs never mixes results across folders.

## Safe Deletion Behaviour

Duplicate File Detector enforces multiple safeguards before calling `send2trash`:
1. **Recycle Bin Only**: Uses `send2trash` to send files to the Windows Recycle Bin so deleted files can be restored if needed.
2. **Retained Copy Protection**: Files marked `Keep` and paths in the group's protected retention list are unconditionally blocked from deletion.
3. **Fresh Metadata Validation**: Confirms the target still exists, is a regular file (not a directory), and matches the scanned byte size and modification timestamp.
4. **Fresh Full SHA-256 Reverification**: Recomputes the complete SHA-256 digest (`max_bytes=None`) immediately prior to recycling—never relying on the 16 KB partial hash, regardless of file size—and aborts if the digest is missing or altered.
5. **Partial Failure Reporting**: Locked, missing, modified, or permission-denied files are safely skipped and reported individually without halting valid deletions or corrupting remaining groups.

## Known Limitations and Troubleshooting

- **In-Memory Archive History**: The **Archive** view records scan and cleanup summaries for the active application session and resets when the app is closed.
- **Standard Folder Redirection (OneDrive)**: On Windows systems with OneDrive folder backup enabled, `Pictures` and `Documents` resolve to the active Windows Shell Folder paths (such as `OneDrive\Pictures`). If a folder does not exist or access is denied, the UI displays an unavailable state and disables scanning for that folder; use **+ Add Folder** to choose another directory.
- **Locked Files During Recycling**: Files currently open in another application or requiring administrator privileges cannot be moved to the Recycle Bin and are reported in the post-deletion summary.
- **Duplicate `settings.json` Location**: Preferences are stored at `%APPDATA%\DuplicateFileDetector\settings.json`. Delete this file to return to factory defaults if needed.
- **Windows SmartScreen / Antivirus Notice**: Locally built unsigned PyInstaller executables may trigger an initial Windows SmartScreen prompt on other machines until signed or explicitly allowed.
