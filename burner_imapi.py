from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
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
    media_type: str = "Unknown"
    is_virtual_hint: bool = False

    @property
    def display_name(self) -> str:
        name = f"{self.vendor} {self.product}".strip() or "Optical Drive"
        tag = " [Ảo/USB Token]" if self.is_virtual_hint else ""
        return f"{self.letter} - {name}{tag}"


def _run_ps(script: str, timeout: int = 300) -> subprocess.CompletedProcess:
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


def list_optical_drives() -> List[OpticalDrive]:
    """Enumerate optical drives via Windows IMAPI2 COM API (no extra dependencies)."""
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


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def create_data_iso_imapi2(
    staging_dir: Path,
    iso_path: Path,
    volume_label: str = "MAZDA2_MP3",
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Create an ISO9660 + Joliet ISO image using Windows built-in IMAPI2FS."""
    label = (volume_label or "MAZDA2_MP3").strip().upper()[:16]
    iso_path.parent.mkdir(parents=True, exist_ok=True)
    if log_cb:
        log_cb(f"Đang đóng gói file ISO9660+Joliet: {iso_path} ...")

    # Use C# Add-Type inside PowerShell to copy COM IStream directly to a file cleanly.
    ps = f"""
$ErrorActionPreference = 'Stop'
$srcDir = {_ps_quote(str(staging_dir))}
$outIso = {_ps_quote(str(iso_path))}
$label  = {_ps_quote(label)}

$fsi = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
$fsi.FileSystemsToCreate = 3  # FsiFileSystemISO9660 (1) + FsiFileSystemJoliet (2)
$fsi.VolumeName = $label
$fsi.Root.AddTree($srcDir, $false)
$result = $fsi.CreateResultImage()
$stream = $result.ImageStream

$code = @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

public static class IsoWriter {{
    public static long WriteStreamToFile(object comStream, string filePath) {{
        IStream stream = (IStream)comStream;
        byte[] buffer = new byte[65536];
        long total = 0;
        IntPtr readPtr = Marshal.AllocHGlobal(sizeof(int));
        try {{
            using (FileStream fs = new FileStream(filePath, FileMode.Create, FileAccess.Write, FileShare.None)) {{
                while (true) {{
                    stream.Read(buffer, buffer.Length, readPtr);
                    int bytesRead = Marshal.ReadInt32(readPtr);
                    if (bytesRead <= 0) break;
                    fs.Write(buffer, 0, bytesRead);
                    total += bytesRead;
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
$written = [IsoWriter]::WriteStreamToFile($stream, $outIso)
[System.Runtime.InteropServices.Marshal]::ReleaseComObject($stream) | Out-Null
Write-Output "ISO_OK:$written"
"""
    res = _run_ps(ps, timeout=600)
    if res.returncode != 0 or "ISO_OK:" not in res.stdout:
        raise RuntimeError(f"Tạo ISO thất bại:\n{res.stderr.strip() or res.stdout.strip()}")
    if log_cb:
        log_cb(f"Đã tạo ISO thành công: {iso_path}")
    return iso_path


def burn_data_disc_imapi2(
    drive_index: int,
    staging_dir: Path,
    volume_label: str = "MAZDA2_MP3",
    finalize: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
) -> None:
    """Burn a Data CD/DVD (ISO9660 + Joliet) using Windows IMAPI2."""
    label = (volume_label or "MAZDA2_MP3").strip().upper()[:16]
    if log_cb:
        log_cb(f"Bắt đầu ghi đĩa Data (nhãn: {label}) trên ổ đĩa #{drive_index} ...")

    ps = f"""
$ErrorActionPreference = 'Stop'
$dm = New-Object -ComObject IMAPI2.MsftDiscMaster2
if ({drive_index} -ge $dm.Count) {{ throw "Không tìm thấy ổ đĩa index {drive_index}" }}
$rec = New-Object -ComObject IMAPI2.MsftDiscRecorder2
$rec.InitializeDiscRecorder($dm.Item({drive_index}))

$writer = New-Object -ComObject IMAPI2.MsftDiscFormat2Data
$writer.Recorder = $rec
$writer.ClientName = 'Mazda2DiscBurner'
if (-not $writer.IsCurrentMediaSupported($rec)) {{
    throw "Đĩa trong ổ không được hỗ trợ ghi Data hoặc chưa bỏ đĩa trắng vào!"
}}
$writer.ForceMediaToBeClosed = ${str(finalize).lower()}

$fsi = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
$fsi.ChooseImageDefaults($rec)
$fsi.FileSystemsToCreate = 3  # ISO9660 + Joliet (đọc tốt trên đầu xe ô tô)
$fsi.VolumeName = {_ps_quote(label)}
$fsi.Root.AddTree({_ps_quote(str(staging_dir))}, $false)
$result = $fsi.CreateResultImage()
$stream = $result.ImageStream

$writer.Write($stream)
$rec.EjectMedia()
Write-Output "BURN_DATA_OK"
"""
    res = _run_ps(ps, timeout=1800)
    if res.returncode != 0 or "BURN_DATA_OK" not in res.stdout:
        raise RuntimeError(f"Ghi đĩa Data thất bại:\n{res.stderr.strip() or res.stdout.strip()}")
    if log_cb:
        log_cb("Ghi đĩa Data hoàn tất! Khay đĩa đã tự động mở.")


def burn_audio_cd_imapi2(
    drive_index: int,
    wav_files: List[Path],
    log_cb: Optional[Callable[[str], None]] = None,
) -> None:
    """Burn a standard Audio CD (CD-DA) via IMAPI2 Track-At-Once."""
    if not wav_files:
        raise ValueError("Không có file WAV nào để ghi Audio CD.")
    if log_cb:
        log_cb(f"Bắt đầu ghi Audio CD ({len(wav_files)} bài) trên ổ đĩa #{drive_index} ...")

    list_json = json.dumps([str(p) for p in wav_files], ensure_ascii=False)
    ps = f"""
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

$tao.PrepareMedia()
try {{
    $idx = 0
    foreach ($wav in $files) {{
        $idx++
        Write-Output "TRACK:$idx/$($files.Count):$wav"
        $fs = New-Object -ComObject ADODB.Stream
        $fs.Type = 1  # Binary
        $fs.Open()
        $fs.LoadFromFile($wav)
        # Skip 44-byte WAV header for raw 44.1kHz 16-bit stereo PCM
        if ($fs.Size -gt 44) {{ $fs.Position = 44 }}
        $tao.AddAudioTrack($fs)
        $fs.Close()
    }}
}} finally {{
    $tao.ReleaseMedia()
}}
$rec.EjectMedia()
Write-Output "BURN_AUDIO_OK"
"""
    res = _run_ps(ps, timeout=1800)
    if res.returncode != 0 or "BURN_AUDIO_OK" not in res.stdout:
        raise RuntimeError(f"Ghi Audio CD thất bại:\n{res.stderr.strip() or res.stdout.strip()}")
    if log_cb:
        log_cb("Ghi Audio CD hoàn tất! Khay đĩa đã tự động mở.")
