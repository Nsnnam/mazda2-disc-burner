from __future__ import annotations

import os
import shutil
import subprocess
import sys
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional


@dataclass
class ComponentStatus:
    key: str
    name: str
    installed: bool
    detail: str
    can_auto_install: bool = False


def refresh_windows_path() -> None:
    """Reload User and Machine PATH from Windows Registry into current process."""
    if os.name != "nt":
        return
    parts: List[str] = []
    for root, subkey in (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, r"Environment"),
    ):
        try:
            with winreg.OpenKey(root, subkey) as k:
                val, _ = winreg.QueryValueEx(k, "Path")
                if val:
                    parts.extend(p for p in val.split(";") if p.strip())
        except Exception:
            pass
    current = [p for p in os.environ.get("PATH", "").split(";") if p.strip()]
    seen = set()
    merged = []
    for p in parts + current:
        norm = os.path.expandvars(p).rstrip("\\").lower()
        if norm and norm not in seen:
            seen.add(norm)
            merged.append(os.path.expandvars(p))
    if merged:
        os.environ["PATH"] = ";".join(merged)


def _find_exe_in_winget(exe_name: str) -> Optional[str]:
    """Look for ffmpeg/ffprobe inside WinGet packages directory even before PATH refresh."""
    local_app = os.environ.get("LOCALAPPDATA", "")
    if not local_app:
        return None
    base = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
    if not base.exists():
        return None
    for p in base.rglob(exe_name):
        if p.is_file():
            return str(p)
    return None


def find_media_tool(name: str) -> Optional[str]:
    exe_name = f"{name}.exe" if os.name == "nt" else name
    if getattr(sys, "frozen", False):
        local = Path(sys.executable).resolve().parent / exe_name
        if local.exists():
            return str(local)
    script_local = Path(__file__).resolve().parent / exe_name
    if script_local.exists():
        return str(script_local)
    found = shutil.which(name)
    if found:
        return found
    wg = _find_exe_in_winget(exe_name)
    if wg:
        return wg
    return None


def check_imapi2_available() -> bool:
    ps = r"try { $null = New-Object -ComObject IMAPI2.MsftDiscMaster2; Write-Output 'OK' } catch { Write-Output 'FAIL' }"
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=10,
        )
        return "OK" in res.stdout
    except Exception:
        return False


def check_winget_available() -> bool:
    return shutil.which("winget") is not None


def check_all_components() -> List[ComponentStatus]:
    refresh_windows_path()
    ffmpeg = find_media_tool("ffmpeg")
    ffprobe = find_media_tool("ffprobe")
    ps_ok = shutil.which("powershell") is not None
    imapi_ok = check_imapi2_available() if ps_ok else False
    winget_ok = check_winget_available()

    return [
        ComponentStatus(
            key="ffmpeg",
            name="FFmpeg (chuyển đổi MP3 / tối ưu MP4)",
            installed=bool(ffmpeg),
            detail=ffmpeg if ffmpeg else "Chưa cài đặt",
            can_auto_install=winget_ok and not ffmpeg,
        ),
        ComponentStatus(
            key="ffprobe",
            name="FFprobe (đọc thông tin thời lượng & codec)",
            installed=bool(ffprobe),
            detail=ffprobe if ffprobe else "Chưa cài đặt (đi kèm gói FFmpeg)",
            can_auto_install=winget_ok and not ffprobe,
        ),
        ComponentStatus(
            key="imapi2",
            name="Windows IMAPI2 (ghi CD/DVD & tạo ISO)",
            installed=imapi_ok,
            detail="Sẵn sàng (tích hợp sẵn trên Windows)" if imapi_ok else "Không khả dụng hoặc PowerShell bị chặn",
            can_auto_install=False,
        ),
        ComponentStatus(
            key="winget",
            name="WinGet (trình cài đặt tự động của Windows)",
            installed=winget_ok,
            detail="Sẵn sàng" if winget_ok else "Không tìm thấy — có thể tải FFmpeg thủ công",
            can_auto_install=False,
        ),
    ]


def install_ffmpeg_winget(log_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Install Gyan.FFmpeg silently via WinGet and refresh PATH."""
    if not check_winget_available():
        if log_cb:
            log_cb("Lỗi: Máy tính chưa có WinGet. Vui lòng cài App Installer từ Microsoft Store hoặc tải FFmpeg thủ công.")
        return False

    cmd = [
        "winget", "install",
        "--id", "Gyan.FFmpeg",
        "-e",
        "--silent",
        "--accept-source-agreements",
        "--accept-package-agreements",
    ]
    if log_cb:
        log_cb("Đang chạy: " + " ".join(cmd))
        log_cb("Vui lòng chờ 1–3 phút tùy tốc độ mạng...")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = line.strip()
        if clean and log_cb:
            log_cb(clean)
    proc.wait()

    refresh_windows_path()
    ff = find_media_tool("ffmpeg")
    if ff:
        if log_cb:
            log_cb(f"Đã cài FFmpeg thành công: {ff}")
        return True
    if log_cb:
        log_cb(f"WinGet kết thúc với mã {proc.returncode}. Hãy bấm 'Kiểm tra lại' hoặc mở lại ứng dụng.")
    return proc.returncode == 0
