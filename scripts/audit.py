"""Prove that the program folder is complete before it reaches another computer."""

from __future__ import annotations

from pathlib import Path

import pefile

# Part of every Windows 10 (1809 or later) and Windows 11.
SYSTEM = set(
    """
    advapi32 apphelp authz avrt bcrypt bcryptprimitives cabinet cfgmgr32 combase comctl32 comdlg32 credui crypt32
    cryptbase cryptui d2d1 d3d10warp d3d11 d3d12 d3d9 dbghelp dcomp dhcpcsvc dnsapi dwmapi dwrite dxgi dxva2 fwpuclnt gdi32
    gdiplus hid icuuc icuin icu imagehlp imm32 iphlpapi kernel32 kernelbase mf mfplat mfreadwrite mlang mpr mscms
    mscoree msi msimg32 msvcrt mswsock ncrypt netapi32 normaliz ntdll ole32 oleacc oleaut32 opengl32 powrprof propsys
    psapi rpcrt4 secur32 setupapi shcore shell32 shlwapi sspicli synchronization uiautomationcore ucrtbase urlmon
    user32 userenv usp10 uxtheme version wevtapi windowscodecs winhttp wininet winmm winspool.drv wintrust wlanapi
    wldap32 ws2_32 wsock32 wtsapi32 xmllite
    """.split()
)
WINE_MARKS = (b"Wine builtin DLL", b"Wine placeholder DLL")


def _is_system(name: str) -> bool:
    return name.startswith(("api-ms-win-", "ext-ms-")) or name.removesuffix(".dll") in SYSTEM or name in SYSTEM


def _imports(image: pefile.PE) -> set[str]:
    image.parse_data_directories([1, 13])
    return {
        entry.dll.decode("ascii", "replace").lower()
        for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT")
        for entry in getattr(image, table, [])
    }


def audit_program(program: Path, report: Path) -> None:
    """Check every executable and library. Raises ``SystemExit`` if anything is missing."""
    files = [p for p in program.rglob("*") if p.suffix.lower() in (".exe", ".dll", ".pyd") and p.is_file()]
    runtime = {p.name.lower() for p in (program / "_internal").glob("*.dll")}
    lines, problems = [], []
    for path in sorted(files):
        relative = path.relative_to(program).as_posix()
        head = path.open("rb").read(4096)
        if any(mark in head for mark in WINE_MARKS):
            problems.append(f"{relative} is a stand-in from Wine, not a Windows file")
        image = pefile.PE(str(path), fast_load=True)
        if image.FILE_HEADER.Machine != 0x8664:
            problems.append(f"{relative} is not a 64-bit file")
        beside = {p.name.lower() for p in path.parent.glob("*.dll")}
        for folder in path.parent.parent.glob("*.libs"):  # libraries that a wheel keeps in a folder of its own
            beside |= {p.name.lower() for p in folder.glob("*.dll")}
        for folder in path.parent.glob("*.libs"):
            beside |= {p.name.lower() for p in folder.glob("*.dll")}
        shiboken = path.parent.parent / "shiboken6"
        if shiboken.is_dir():
            beside |= {p.name.lower() for p in shiboken.glob("*.dll")}
        if "plugins" in path.parts:  # Qt loads them after its own libraries
            beside |= {p.name.lower() for p in (program / "_internal" / "PySide6").glob("*.dll")}
        owner = "updater" if relative.startswith("updater/") else "program"
        shared = runtime if owner == "program" else {p.name.lower() for p in (program / "updater/_internal").glob("*.dll")}
        if relative.startswith("components/tesseract/"):
            shared = set()  # runs as a program of its own
        needed = _imports(image)
        image.close()
        missing = sorted(name for name in needed if name not in beside | shared and not _is_system(name))
        system = sorted(name for name in needed if name not in beside | shared and _is_system(name))
        lines.append(f"{relative}\n    from Windows: {', '.join(system) or '-'}")
        if missing:
            lines.append(f"    MISSING: {', '.join(missing)}")
            problems.append(f"{relative} needs {', '.join(missing)}")
    summary = f"{len(files)} executables and libraries checked, {len(problems)} problems\n"
    report.write_text(summary + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    if problems:
        raise SystemExit("The program folder is not complete:\n" + "\n".join(problems))
