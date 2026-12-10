# PyInstaller spec for ControlDesk MCP Server — Windows single-file executable.
#
# Build from the repository root:
#   uv run pyinstaller packaging/ControlDeskMCP.spec

import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

project_root = Path(SPECPATH).parent

# The Windows file version comes from controldesk_mcp.__version__, the same constant
# that --version prints and scripts/verify_release_version.py compares with the tag.
_init = (project_root / "controldesk_mcp" / "__init__.py").read_text(encoding="utf-8")
version = re.search(r'^__version__ = "([^"]+)"', _init, re.MULTILINE).group(1)
_numbers = tuple(int(part) for part in re.match(r"(\d+)\.(\d+)\.(\d+)", version).groups()) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_numbers, prodvers=_numbers, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("CompanyName", "dSPACE GmbH"),
                        StringStruct("FileDescription", "ControlDesk MCP Server"),
                        StringStruct("FileVersion", version),
                        StringStruct("InternalName", "ControlDeskMCP"),
                        StringStruct("OriginalFilename", "ControlDeskMCP.exe"),
                        StringStruct("ProductName", "ControlDesk MCP Server"),
                        StringStruct("ProductVersion", version),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    [str(project_root / "controldesk_mcp" / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[
        (
            str(project_root / "controldesk_mcp" / "prompts" / "templates" / "v1" / "*.md"),
            "controldesk_mcp/prompts/templates/v1",
        ),
    ],
    hiddenimports=[
        # pywin32 is lazy-imported by the COM bridge after MCP initialization.
        "win32com",
        "win32com.client",
        "pywintypes",
        "pythoncom",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ControlDeskMCP",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,  # stdio transport requires a console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=version_info,
)
