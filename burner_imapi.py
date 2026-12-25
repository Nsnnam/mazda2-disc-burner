from __future__ import annotations

import json
import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional


@dataclass
class OpticalDrive:
    index: int
    letter: str
    vendor: str
    product: str
    unique_id: str
    supported_profiles: str = ""
    is_virtual_hint: bool = False

    @property
    def display_name(self) -> str:
        name = f"{self.vendor} {self.product}".strip() or "Optical Drive"
        tag = " [Ảo/USB Token]" if self.is_virtual_hint else ""
        return f"{self.letter} - {name}{tag}"


@dataclass
class MediaInfo:
    has_media: bool = False
    media_type_name: str = "Không có đĩa"
    is_blank: bool = False
    is_writable: bool = False
    is_closed: bool = False
    is_overwritable: bool = False
    total_bytes: int = 0
    free_bytes: int = 0
    used_bytes: int = 0
    supported_speeds_x: List[str] = field(default_factory=list)
    supported_speeds_sectors: List[int] = field(default_factory=list)
    sector_size: int = 2048
    error: str = ""


# IMAPI2 physical media type mapping
IMAPI_MEDIA_TYPES = {
    0: "Unknown",
    1: "CD-ROM",
    2: "CD-R",
    3: "CD-RW",
    4: "DVD-ROM",
    5: "DVD-RAM",
    6: "DVD+R",
    7: "DVD+RW",
    8: "DVD+R Dual Layer",
    9: "DVD-R",
    10: "DVD-RW",
    11: "DVD-RW (Sequential)",
    12: "DVD-R Dual Layer",
    13: "HD DVD-ROM",
    14: "HD DVD-R",
    15: "HD DVD-RAM",
    16: "BD-ROM",
    17: "BD-R",
    18: "BD-RE",
}

# Approximate 1x speeds in bytes/sec for sector rate conversion
DVD_1X_BYTES_PER_SEC = 1385000.0
CD_1X_BYTES_PER_SEC = 153600.0


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _run_ps(script: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-Command", script,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        timeout=timeout,
    )


def _stream_ps(
    script: str,
    on_line: Callable[[str], None],
    cancel_event: Optional[threading.Event] = None,
) -> tuple[int, str]:
    """Run a PowerShell script and stream stdout+stderr line-by-line."""
    proc = subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-Command", script,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    lines: List[str] = []
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if line:
                lines.append(line)
                on_line(line)
            if cancel_event is not None and cancel_event.is_set():
                try:
                    proc.terminate()
                except Exception:
                    pass
                break
    finally:
        proc.wait()
    return proc.returncode, "\n".join(lines)


def list_optical_drives() -> List[OpticalDrive]:
    """Enumerate optical drives via Windows IMAPI2 COM API."""
    ps = r"""
$ErrorActionPreference = 'Stop'
$dm = New-Object -ComObject IMAPI2.MsftDiscMaster2
$drives = @()
for ($i = 0; $i -lt $dm.Count; $i++) {
    $id = $dm.Item($i)
    $rec = New-Object -ComObject IMAPI2.MsftDiscRecorder2
    $rec.InitializeDiscRecorder($id)
    $paths = @($rec.VolumePathNames)
    $letter = if ($paths.Count -gt 0) { ($paths[0] -replace '\\$','') } else { "Drive $i" }
    $vendor = "$($rec.VendorId)".Trim()
    $product = "$($rec.ProductId)".Trim()
    $profiles = (@($rec.SupportedProfiles) -join ',')
    $drives += [PSCustomObject]@{
        index = $i
        letter = $letter
        vendor = $vendor
        product = $product
        unique_id = $id
        supported_profiles = $profiles
    }
}
ConvertTo-Json -InputObject $drives -Compress
"""
    drives: List[OpticalDrive] = []
    try:
        res = _run_ps(ps, timeout=20)
        raw = res.stdout.strip()
        if res.returncode == 0 and raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                parsed = [parsed]
            for d in parsed:
                vendor = str(d.get("vendor", ""))
                product = str(d.get("product", ""))
                combined = f"{vendor} {product}".lower()
                is_virt = any(k in combined for k in ("epass", "virtual", "daemon", "alcohol", "iso"))
                drives.append(
                    OpticalDrive(
                        index=int(d.get("index", 0)),
                        letter=str(d.get("letter", "")),
                        vendor=vendor,
                        product=product,
                        unique_id=str(d.get("unique_id", "")),
                        supported_profiles=str(d.get("supported_profiles", "")),
                        is_virtual_hint=is_virt,
                    )
                )
    except Exception:
        pass
    return drives


def inspect_media(drive_index: int) -> MediaInfo:
    """Inspect disc currently inserted in optical drive via IMAPI2."""
    ps = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$dm = New-Object -ComObject IMAPI2.MsftDiscMaster2
if ({drive_index} -ge $dm.Count) {{ throw "Không tìm thấy ổ đĩa index {drive_index}" }}
$rec = New-Object -ComObject IMAPI2.MsftDiscRecorder2
$rec.InitializeDiscRecorder($dm.Item({drive_index}))

$writer = New-Object -ComObject IMAPI2.MsftDiscFormat2Data
$writer.Recorder = $rec
$writer.ClientName = 'Mazda2DiscBurner'

$supported = $false
try {{ $supported = [bool]$writer.IsCurrentMediaSupported($rec) }} catch {{ $supported = $false }}

if (-not $supported) {{
    $out = [PSCustomObject]@{{
        has_media = $false
        media_type = 0
        is_blank = $false
        is_writable = $false
        is_closed = $false
        is_overwritable = $false
        total_sectors = 0
        free_sectors = 0
        speeds = @()
        error = 'No disc in drive, or disc is not writable (already closed/damaged).'
    }}
    ConvertTo-Json -InputObject $out -Compress
    exit 0
}}

$mtype = [int]$writer.CurrentPhysicalMediaType
$isBlank = [bool]$writer.MediaPhysicallyBlank
$isClosed = [bool]$writer.MediaHeuristicallyBlank
$totalSec = [long]$writer.TotalSectorsOnMedia
$freeSec = [long]$writer.FreeSectorsOnMedia
$state = [int]$writer.CurrentMediaStatus
# IMAPI_FORMAT2_DATA_MEDIA_STATE_OVERWRITE_ONLY = 0x1, RANDOMLY_WRITABLE = 0x2, BLANK = 0x4, APPENDABLE = 0x8, FINAL_SESSION = 0x10
$isFinal = ($state -band 0x10) -ne 0
$isOver = ($state -band 0x01) -ne 0 -or ($state -band 0x02) -ne 0
$canWrite = ($freeSec -gt 0) -and (-not $isFinal)

$speeds = @()
try {{
    foreach ($s in $writer.SupportedWriteSpeeds) {{
        $speeds += [int]$s
    }}
}} catch {{}}

$out = [PSCustomObject]@{{
    has_media = $true
    media_type = $mtype
    is_blank = ($isBlank -or $isClosed)
    is_writable = $canWrite
    is_closed = $isFinal
    is_overwritable = $isOver
    total_sectors = $totalSec
    free_sectors = $freeSec
    speeds = $speeds
    error = ''
}}
ConvertTo-Json -InputObject $out -Compress
"""
    info = MediaInfo()
    try:
        res = _run_ps(ps, timeout=25)
        raw = res.stdout.strip()
        if res.returncode != 0 or not raw:
            info.error = res.stderr.strip() or raw or "Không thể kiểm tra đĩa trong ổ."
            return info
        # Find last JSON line in case of any noise
        json_line = raw.splitlines()[-1].strip()
        d = json.loads(json_line)
        info.has_media = bool(d.get("has_media"))
        mtype = int(d.get("media_type") or 0)
        info.media_type_name = IMAPI_MEDIA_TYPES.get(mtype, f"Type {mtype}")
        info.is_blank = bool(d.get("is_blank"))
        info.is_writable = bool(d.get("is_writable"))
        info.is_closed = bool(d.get("is_closed"))
        info.is_overwritable = bool(d.get("is_overwritable"))
        total_sec = int(d.get("total_sectors") or 0)
        free_sec = int(d.get("free_sectors") or 0)
        info.total_bytes = total_sec * 2048
        info.free_bytes = free_sec * 2048
        info.used_bytes = max(0, info.total_bytes - info.free_bytes)
        info.error = str(d.get("error") or "")

        is_cd = mtype in (1, 2, 3)
        base_bps = CD_1X_BYTES_PER_SEC if is_cd else DVD_1X_BYTES_PER_SEC
        raw_speeds = sorted({int(x) for x in (d.get("speeds") or []) if int(x) > 0})
        info.supported_speeds_sectors = raw_speeds
        info.supported_speeds_x = [f"{round((s * 2048) / base_bps, 1):g}x" for s in raw_speeds]
    except Exception as exc:
        info.error = str(exc)
    return info


def create_data_iso_imapi2(
    staging_dir: Path,
    iso_path: Path,
    volume_label: str = "MAZDA2_MEDIA",
    log_cb: Optional[Callable[[str], None]] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    """Create an ISO9660 + Joliet ISO image using Windows IMAPI2FS with live progress."""
    label = (volume_label or "MAZDA2_MEDIA").strip().upper()[:16]
    iso_path.parent.mkdir(parents=True, exist_ok=True)
    if log_cb:
        log_cb(f"Đang đóng gói file ISO9660+Joliet: {iso_path} ...")

    ps = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$srcDir = {_ps_quote(str(staging_dir))}
$outIso = {_ps_quote(str(iso_path))}
$label  = {_ps_quote(label)}

$fsi = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
$fsi.FileSystemsToCreate = 3
$fsi.VolumeName = $label
Write-Output "LOG:Dang quet cay thu muc de dong goi ISO..."
$fsi.Root.AddTree($srcDir, $false)
$result = $fsi.CreateResultImage()
$stream = $result.ImageStream
$totalBytes = [long]$result.TotalBlocks * [long]$result.BlockSize
Write-Output "LOG:Tong dung luong anh ISO: $([math]::Round($totalBytes / 1MB, 1)) MB ($($result.TotalBlocks) blocks)"

$code = @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

public static class IsoWriterProgress {{
    public static long WriteStreamToFile(object comStream, string filePath, long totalBytes) {{
        IStream stream = (IStream)comStream;
        byte[] buffer = new byte[262144];
        long total = 0;
        int lastPct = -1;
        IntPtr readPtr = Marshal.AllocHGlobal(sizeof(int));
        try {{
            using (FileStream fs = new FileStream(filePath, FileMode.Create, FileAccess.Write, FileShare.None)) {{
                while (true) {{
                    stream.Read(buffer, buffer.Length, readPtr);
                    int bytesRead = Marshal.ReadInt32(readPtr);
                    if (bytesRead <= 0) break;
                    fs.Write(buffer, 0, bytesRead);
                    total += bytesRead;
                    if (totalBytes > 0) {{
                        int pct = (int)Math.Min(100, (total * 100L) / totalBytes);
                        if (pct != lastPct) {{
                            lastPct = pct;
                            Console.WriteLine("ISOPROG:" + pct + "|" + total + "|" + totalBytes);
                            Console.Out.Flush();
                        }}
                    }}
                }}
            }}
        }} finally {{
            Marshal.FreeHGlobal(readPtr);
        }}
        return total;
    }}
}}
'@
Add-Type -TypeDefinition $code
$written = [IsoWriterProgress]::WriteStreamToFile($stream, $outIso, $totalBytes)
[System.Runtime.InteropServices.Marshal]::ReleaseComObject($stream) | Out-Null
Write-Output "ISO_OK:$written"
"""

    def handle_line(line: str) -> None:
        if line.startswith("ISOPROG:"):
            parts = line[8:].split("|")
            if len(parts) == 3 and progress_cb:
                pct = float(parts[0])
                cur_mb = int(parts[1]) / (1024 * 1024)
                tot_mb = int(parts[2]) / (1024 * 1024)
                progress_cb(pct, f"Đóng gói ISO: {pct:.0f}% ({cur_mb:.1f} / {tot_mb:.1f} MB)")
        elif line.startswith("LOG:"):
            if log_cb:
                log_cb(line[4:])
        elif not line.startswith("ISO_OK:") and log_cb:
            log_cb(line)

    rc, out = _stream_ps(ps, handle_line, cancel_event=cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Đã hủy quá trình tạo ISO.")
    if rc != 0 or "ISO_OK:" not in out:
        raise RuntimeError(f"Tạo ISO thất bại:\n{out}")
    if log_cb:
        log_cb(f"Đã tạo ISO thành công: {iso_path}")
    return iso_path


def burn_data_disc_imapi2(
    drive_index: int,
    staging_dir: Path,
    volume_label: str = "MAZDA2_MEDIA",
    write_speed_sectors: Optional[int] = None,
    finalize: bool = True,
    verify: bool = False,
    eject: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """Burn a Data CD/DVD (ISO9660 + Joliet) using IMAPI2 with real-time progress, speed control & verify."""
    label = (volume_label or "MAZDA2_MEDIA").strip().upper()[:16]
    speed_val = int(write_speed_sectors) if write_speed_sectors and write_speed_sectors > 0 else 0
    if log_cb:
        log_cb(
            f"Chuẩn bị ghi đĩa Data (nhãn: {label}, tốc độ: "
            f"{f'{speed_val} sectors/s' if speed_val else 'Tự động'}, "
            f"finalize={finalize}, verify={verify}) ..."
        )

    ps = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$dm = New-Object -ComObject IMAPI2.MsftDiscMaster2
if ({drive_index} -ge $dm.Count) {{ throw "Không tìm thấy ổ đĩa index {drive_index}" }}
$rec = New-Object -ComObject IMAPI2.MsftDiscRecorder2
$rec.InitializeDiscRecorder($dm.Item({drive_index}))

$writer = New-Object -ComObject IMAPI2.MsftDiscFormat2Data
$writer.Recorder = $rec
$writer.ClientName = 'Mazda2DiscBurner'

if (-not $writer.IsCurrentMediaSupported($rec)) {{
    throw "Đĩa trong ổ không được hỗ trợ ghi Data (hoặc đĩa đã hỏng / đã đóng / chưa bỏ đĩa trắng)."
}}

$writer.ForceMediaToBeClosed = ${str(finalize).lower()}

if ({speed_val} -gt 0) {{
    try {{
        $writer.SetWriteSpeed({speed_val}, $false)
        Write-Output "LOG:Da dat toc do ghi: {speed_val} sectors/s"
    }} catch {{
        Write-Output "LOG:Canh bao khong dat duoc toc do yeu cau, dung toc do mac dinh: $($_.Exception.Message)"
    }}
}} else {{
    Write-Output "LOG:Dung toc do ghi tu dong cua o dia."
}}

if (${str(verify).lower()}) {{
    try {{
        # IMAPI_BURN_VERIFICATION_QUICK = 1
        $writer.BurnVerificationLevel = 1
        Write-Output "LOG:Da bat che do Xac minh nhanh sau khi ghi (BurnVerificationLevel=Quick)."
    }} catch {{
        Write-Output "LOG:O dia khong ho tro BurnVerificationLevel: $($_.Exception.Message)"
    }}
}}

$fsi = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
$fsi.ChooseImageDefaults($rec)
$fsi.FileSystemsToCreate = 3
$fsi.VolumeName = {_ps_quote(label)}
Write-Output "LOG:Dang xay dung cau truc he thong file ISO9660 + Joliet..."
$fsi.Root.AddTree({_ps_quote(str(staging_dir))}, $false)
$result = $fsi.CreateResultImage()
$totalBlocks = [long]$result.TotalBlocks
$freeBlocks = [long]$writer.FreeSectorsOnMedia
$imageMB = [math]::Round(($totalBlocks * 2048) / 1MB, 1)
$freeMB = [math]::Round(($freeBlocks * 2048) / 1MB, 1)
Write-Output "LOG:Dung luong du lieu: $imageMB MB ($totalBlocks sectors) | Cho trong tren dia: $freeMB MB ($freeBlocks sectors)"

if ($freeBlocks -gt 0 -and $totalBlocks -gt $freeBlocks) {{
    throw "KHONG DU DUNG LUONG TREN DIA! Du lieu can $imageMB MB nhung dia chi con $freeMB MB. Da dung truoc khi ghi de khong lam hong dia!"
}}

$stream = $result.ImageStream

# Subscribe to IMAPI2 Update event for real-time progress
$script:burnStart = Get-Date
$script:lastPct = -1
$script:lastAction = -1
$actionNames = @{{
    0 = 'ValidatingMedia'
    1 = 'FormattingMedia'
    2 = 'InitializingHardware'
    3 = 'CalibratingPower'
    4 = 'WritingData'
    5 = 'Finalizing'
    6 = 'Completed'
    7 = 'Verifying'
}}

$evt = Register-ObjectEvent -InputObject $writer -EventName Update -Action {{
    $prog = $EventArgs
    $act = [int]$prog.CurrentAction
    $actName = if ($actionNames.ContainsKey($act)) {{ $actionNames[$act] }} else {{ "Action$act" }}
    if ($act -eq 4) {{
        $total = [long]$prog.SectorCount
        $lastWritten = [long]$prog.LastWrittenLba
        $startLba = [long]$prog.StartLba
        $done = [math]::Max(0, $lastWritten - $startLba)
        $pct = if ($total -gt 0) {{ [math]::Min(100, [math]::Round(($done * 100.0) / $total, 1)) }} else {{ 0 }}
        $elapsed = [math]::Max(0.1, ((Get-Date) - $script:burnStart).TotalSeconds)
        $bytesDone = $done * 2048.0
        $speedBps = $bytesDone / $elapsed
        Write-Host "BURNPROG:$actName|$pct|$done|$total|$([math]::Round($speedBps, 0))|$([math]::Round($elapsed, 1))"
    }} else {{
        Write-Host "BURNPROG:$actName|0|0|0|0|0"
    }}
}}

try {{
    Write-Output "LOG:BAT DAU GHI DIA... Vui long KHONG rut cap USB o ghi hay tat may!"
    $writer.Write($stream)
}} finally {{
    if ($evt) {{ Unregister-Event -SourceIdentifier $evt.Name -ErrorAction SilentlyContinue }}
    if ($stream) {{ [System.Runtime.InteropServices.Marshal]::ReleaseComObject($stream) | Out-Null }}
}}

if (${str(eject).lower()}) {{
    try {{ $rec.EjectMedia() }} catch {{}}
}}
Write-Output "BURN_DATA_OK"
"""

    def handle_line(line: str) -> None:
        if line.startswith("BURNPROG:"):
            parts = line[9:].split("|")
            if len(parts) >= 6:
                act = parts[0]
                pct = float(parts[1])
                done_sec = int(parts[2])
                tot_sec = int(parts[3])
                speed_bps = float(parts[4])
                elapsed = float(parts[5])
                if act == "WritingData":
                    cur_mb = (done_sec * 2048) / (1024 * 1024)
                    tot_mb = (tot_sec * 2048) / (1024 * 1024)
                    spd_mb = speed_bps / (1024 * 1024)
                    spd_x = speed_bps / (CD_1X_BYTES_PER_SEC if tot_mb <= 750 else DVD_1X_BYTES_PER_SEC)
                    eta = ((tot_sec - done_sec) * 2048 / speed_bps) if speed_bps > 10000 else 0
                    msg = (
                        f"Đang ghi đĩa: {pct:.1f}% ({cur_mb:.1f}/{tot_mb:.1f} MB) | "
                        f"Tốc độ TB: {spd_mb:.2f} MB/s (~{spd_x:.1f}x) | "
                        f"Còn lại: {int(eta // 60):02d}:{int(eta % 60):02d}"
                    )
                    if progress_cb:
                        progress_cb(pct, msg)
                    if log_cb and (int(pct) % 5 == 0):
                        log_cb(msg)
                else:
                    friendly = {
                        "ValidatingMedia": "Đang kiểm tra tính hợp lệ của đĩa...",
                        "FormattingMedia": "Đang định dạng đĩa...",
                        "InitializingHardware": "Đang khởi tạo đầu laser & ổ ghi...",
                        "CalibratingPower": "Đang cân chỉnh công suất tia laser (OPC)...",
                        "Finalizing": "Đang đóng phiên ghi (Finalizing) — KHÔNG rút điện...",
                        "Verifying": "Đang đọc lại để xác minh dữ liệu trên đĩa...",
                        "Completed": "Hoàn tất ghi đĩa!",
                    }.get(act, act)
                    if progress_cb:
                        progress_cb(100 if act in ("Completed", "Verifying") else 0, friendly)
                    if log_cb:
                        log_cb(friendly)
        elif line.startswith("LOG:"):
            if log_cb:
                log_cb(line[4:])
        elif not line.startswith("BURN_DATA_OK") and log_cb:
            log_cb(line)

    rc, out = _stream_ps(ps, handle_line, cancel_event=cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Người dùng đã gửi lệnh hủy (lưu ý: nếu tia laser đã bắt đầu ghi, đĩa có thể không dùng lại được).")
    if rc != 0 or "BURN_DATA_OK" not in out:
        raise RuntimeError(f"Ghi đĩa Data thất bại:\n{out}")
    if log_cb:
        log_cb("Ghi đĩa Data hoàn tất thành công!")


def burn_audio_cd_imapi2(
    drive_index: int,
    wav_files: List[Path],
    write_speed_sectors: Optional[int] = None,
    eject: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """Burn a standard Audio CD (CD-DA) via IMAPI2 Track-At-Once with live track progress."""
    if not wav_files:
        raise ValueError("Không có file WAV nào để ghi Audio CD.")
    speed_val = int(write_speed_sectors) if write_speed_sectors and write_speed_sectors > 0 else 0
    if log_cb:
        log_cb(f"Bắt đầu ghi Audio CD ({len(wav_files)} bài) trên ổ đĩa #{drive_index} ...")

    list_json = json.dumps([str(p) for p in wav_files], ensure_ascii=False)
    ps = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$files = ConvertFrom-Json {_ps_quote(list_json)}

$dm = New-Object -ComObject IMAPI2.MsftDiscMaster2
if ({drive_index} -ge $dm.Count) {{ throw "Không tìm thấy ổ đĩa index {drive_index}" }}
$rec = New-Object -ComObject IMAPI2.MsftDiscRecorder2
$rec.InitializeDiscRecorder($dm.Item({drive_index}))

$tao = New-Object -ComObject IMAPI2.MsftDiscFormat2TrackAtOnce
$tao.Recorder = $rec
$tao.ClientName = 'Mazda2DiscBurner'
if (-not $tao.IsCurrentMediaSupported($rec)) {{
    throw "Đĩa trong ổ không phải CD-R/CD-RW trắng hoặc không hỗ trợ ghi Audio CD!"
}}
if ({speed_val} -gt 0) {{
    try {{ $tao.SetWriteSpeed({speed_val}, $false) }} catch {{}}
}}

$tao.PrepareMedia()
try {{
    $idx = 0
    foreach ($wav in $files) {{
        $idx++
        Write-Output "TRACK:$idx|$($files.Count)|$wav"
        $fs = New-Object -ComObject ADODB.Stream
        $fs.Type = 1
        $fs.Open()
        $fs.LoadFromFile($wav)
        if ($fs.Size -gt 44) {{ $fs.Position = 44 }}
        $tao.AddAudioTrack($fs)
        $fs.Close()
    }}
}} finally {{
    $tao.ReleaseMedia()
}}
if (${str(eject).lower()}) {{
    try {{ $rec.EjectMedia() }} catch {{}}
}}
Write-Output "BURN_AUDIO_OK"
"""

    def handle_line(line: str) -> None:
        if line.startswith("TRACK:"):
            parts = line[6:].split("|", 2)
            if len(parts) == 3:
                cur, tot, name = int(parts[0]), int(parts[1]), Path(parts[2]).name
                pct = ((cur - 1) / tot) * 100.0
                msg = f"Đang ghi Audio CD: bài {cur}/{tot} — {name}"
                if progress_cb:
                    progress_cb(pct, msg)
                if log_cb:
                    log_cb(msg)
        elif not line.startswith("BURN_AUDIO_OK") and log_cb:
            log_cb(line)

    rc, out = _stream_ps(ps, handle_line, cancel_event=cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Người dùng đã hủy ghi Audio CD.")
    if rc != 0 or "BURN_AUDIO_OK" not in out:
        raise RuntimeError(f"Ghi Audio CD thất bại:\n{out}")
    if log_cb:
        log_cb("Ghi Audio CD hoàn tất!")
