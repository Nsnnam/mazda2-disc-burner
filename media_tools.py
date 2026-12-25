from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

SUPPORTED_EXTENSIONS = {
    ".mp3", ".mp4", ".m4a", ".aac", ".wma", ".wav", ".flac", ".ogg", ".opus",
    ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv",
}

CD_DATA_MAX_BYTES = 700 * 1024 * 1024       # 700 MB
CD_AUDIO_MAX_SECONDS = 80 * 60              # 80 minutes
DVD_DATA_MAX_BYTES = 4480 * 1024 * 1024     # ~4.37 GB (DVD-R / DVD+R)

MODE_MZD_MOD = "mzd_mod"
MODE_MP3_CD = "mp3_cd"
MODE_AUDIO_CD = "audio_cd"
MODE_DATA_DISC = "data_disc"

MODE_LABELS = {
    MODE_MZD_MOD: "CD/DVD/USB MP3 + MP4 (Mazda Connect đã mod)",
    MODE_MP3_CD: "Đĩa CD nhạc MP3 (chuyển tất cả sang MP3)",
    MODE_AUDIO_CD: "Đĩa Audio CD chuẩn (CD-DA, tối đa 80 phút)",
    MODE_DATA_DISC: "Đĩa Data CD/DVD (giữ nguyên toàn bộ file gốc)",
}

VIDEO_RES_OPTIONS = {
    "800x480 (MZD 7\" chuẩn)": (800, 480, 1500),
    "1280x720 (HD 720p)": (1280, 720, 2800),
}


def get_cache_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache")
    folder = base / "Mazda2DiscBurner" / "cache"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def get_cache_size_bytes() -> int:
    total = 0
    try:
        for p in get_cache_dir().rglob("*"):
            if p.is_file():
                total += p.stat().st_size
    except Exception:
        pass
    return total


def clear_cache() -> int:
    removed = 0
    cdir = get_cache_dir()
    for p in list(cdir.iterdir()):
        try:
            if p.is_file():
                p.unlink()
                removed += 1
            elif p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
                removed += 1
        except Exception:
            pass
    return removed


def find_tool(name: str) -> str:
    try:
        from env_check import find_media_tool
        found = find_media_tool(name)
        if found:
            return found
    except Exception:
        pass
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
    return name


def check_ffmpeg_available() -> bool:
    try:
        res = subprocess.run(
            [find_tool("ffmpeg"), "-version"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=10,
        )
        return res.returncode == 0
    except Exception:
        return False


@dataclass
class MediaItem:
    path: str
    title: str
    artist: str = ""
    duration_sec: float = 0.0
    size_bytes: int = 0
    has_video: bool = False
    codec: str = ""
    target_folder: str = ""

    @property
    def filename(self) -> str:
        return Path(self.path).name

    @property
    def ext(self) -> str:
        return Path(self.path).suffix.lower()


VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv"}


def normalize_folder_path(folder: str, ascii_only: bool = False) -> str:
    """Normalize a relative folder path for ISO9660/Joliet and FAT32 safety."""
    raw = (folder or "").strip().replace("\\", "/")
    parts = []
    for seg in raw.split("/"):
        seg = seg.strip()
        if not seg or seg in (".", ".."):
            continue
        clean = sanitize_filename(seg, ascii_only=ascii_only)
        if clean:
            parts.append(clean)
    return "/".join(parts)


def resolve_item_folder(
    item: MediaItem,
    mode: str,
    auto_sort_mzd: bool = True,
    movies_folder: str = "Movies",
    music_folder: str = "Music",
    ascii_only: bool = False,
) -> str:
    """Determine the target subfolder on disc/USB for a MediaItem."""
    if mode == MODE_AUDIO_CD:
        return ""
    if item.target_folder.strip():
        return normalize_folder_path(item.target_folder, ascii_only=ascii_only)
    if auto_sort_mzd:
        if item.has_video or item.ext in VIDEO_EXTENSIONS:
            return normalize_folder_path(movies_folder, ascii_only=ascii_only) or "Movies"
        return normalize_folder_path(music_folder, ascii_only=ascii_only) or "Music"
    return ""


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    m, s = divmod(total, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 ** 2:
        return f"{num_bytes / 1024:.1f} KB"
    if num_bytes < 1024 ** 3:
        return f"{num_bytes / (1024 ** 2):.1f} MB"
    return f"{num_bytes / (1024 ** 3):.2f} GB"


def sanitize_filename(name: str, ascii_only: bool = False) -> str:
    if ascii_only:
        name = name.replace("đ", "d").replace("Đ", "D")
        name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" ._")
    if len(name) > 58:
        name = name[:58].rstrip(" ._")
    return name or "track"


def probe_media(file_path: str) -> MediaItem:
    p = Path(file_path)
    size = p.stat().st_size if p.exists() else 0
    item = MediaItem(path=str(p), title=p.stem, size_bytes=size)

    try:
        cmd = [
            find_tool("ffprobe"),
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(p),
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            timeout=20,
        )
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            fmt = data.get("format", {})
            item.duration_sec = float(fmt.get("duration") or 0.0)
            tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
            if tags.get("title"):
                item.title = str(tags["title"]).strip()
            if tags.get("artist"):
                item.artist = str(tags["artist"]).strip()

            codecs = []
            for st in data.get("streams", []):
                stype = st.get("codec_type")
                cname = st.get("codec_name", "")
                if stype == "video":
                    disp = st.get("disposition") or {}
                    if not disp.get("attached_pic"):
                        item.has_video = True
                elif stype == "audio" and cname:
                    codecs.append(cname)
            item.codec = codecs[0] if codecs else ""
    except Exception:
        pass

    return item


def estimate_item_bytes(
    item: MediaItem,
    mode: str,
    bitrate_kbps: int = 192,
    video_res_label: str = "800x480 (MZD 7\" chuẩn)",
    keep_mp4_original: bool = False,
    keep_mp3_original: bool = False,
) -> int:
    if mode == MODE_MZD_MOD:
        if item.has_video:
            if keep_mp4_original and item.ext == ".mp4":
                return item.size_bytes
            _, _, est_v_kbps = VIDEO_RES_OPTIONS.get(video_res_label, (800, 480, 1500))
            if item.duration_sec > 0:
                return int(item.duration_sec * ((est_v_kbps + 160) * 1000 / 8))
            return item.size_bytes
        if keep_mp3_original and item.ext == ".mp3":
            return item.size_bytes
        if item.duration_sec > 0:
            return int(item.duration_sec * (bitrate_kbps * 1000 / 8)) + 32768
        return item.size_bytes
    if mode == MODE_MP3_CD:
        if keep_mp3_original and item.ext == ".mp3":
            return item.size_bytes
        if item.duration_sec > 0:
            return int(item.duration_sec * (bitrate_kbps * 1000 / 8)) + 32768
        return item.size_bytes
    if mode == MODE_AUDIO_CD:
        return int(item.duration_sec * 176400) if item.duration_sec > 0 else item.size_bytes
    return item.size_bytes


def _cache_key(item: MediaItem, kind: str, params: str) -> str:
    try:
        st = Path(item.path).stat()
        sig = f"{item.path}|{st.st_size}|{int(st.st_mtime)}|{kind}|{params}"
    except Exception:
        sig = f"{item.path}|{item.size_bytes}|{kind}|{params}"
    return hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:20]


def convert_to_mp3(
    item: MediaItem,
    out_path: Path,
    bitrate_kbps: int = 192,
    normalize: bool = True,
    track_no: int = 1,
    total_tracks: int = 1,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    cmd = [
        find_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
        "-i", item.path,
        "-vn",
        "-ar", "44100",
        "-ac", "2",
        "-c:a", "libmp3lame",
        "-b:a", f"{bitrate_kbps}k",
        "-write_id3v2", "1",
        "-id3v2_version", "3",
        "-metadata", f"title={item.title}",
        "-metadata", f"track={track_no}/{total_tracks}",
    ]
    if item.artist:
        cmd += ["-metadata", f"artist={item.artist}"]
    if normalize:
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    cmd.append(str(out_path))

    if log_cb:
        log_cb(f"Chuyển sang MP3 ({bitrate_kbps}k CBR, 44.1kHz): {item.filename} -> {out_path.name}")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg lỗi khi chuyển '{item.filename}': {proc.stderr.strip()}")
    return out_path


def convert_to_mzd_mp4(
    item: MediaItem,
    out_path: Path,
    video_res_label: str = "800x480 (MZD 7\" chuẩn)",
    normalize: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    width, height, max_v_kbps = VIDEO_RES_OPTIONS.get(video_res_label, (800, 480, 1500))
    vf = (
        f"scale='min({width},iw)':'min({height},ih)':force_original_aspect_ratio=decrease,"
        "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    )
    cmd = [
        find_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
        "-i", item.path,
        "-vf", vf,
        "-c:v", "libx264",
        "-profile:v", "main",
        "-level", "3.1",
        "-pix_fmt", "yuv420p",
        "-preset", "veryfast",
        "-crf", "23",
        "-maxrate", f"{max_v_kbps}k",
        "-bufsize", f"{max_v_kbps * 2}k",
        "-c:a", "aac",
        "-ar", "44100",
        "-ac", "2",
        "-b:a", "160k",
        "-movflags", "+faststart",
    ]
    if normalize:
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    cmd.append(str(out_path))

    if log_cb:
        log_cb(f"Tối ưu MP4 Mazda Connect ({width}x{height}, H.264+AAC): {item.filename} -> {out_path.name}")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg lỗi khi tối ưu MP4 '{item.filename}': {proc.stderr.strip()}")
    return out_path


def convert_to_audio_cd_wav(
    item: MediaItem,
    out_path: Path,
    normalize: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    cmd = [
        find_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
        "-i", item.path,
        "-vn",
        "-ar", "44100",
        "-ac", "2",
        "-c:a", "pcm_s16le",
    ]
    if normalize:
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    cmd.append(str(out_path))

    if log_cb:
        log_cb(f"Chuyển sang WAV Audio CD (44.1kHz/16-bit): {item.filename} -> {out_path.name}")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg lỗi khi chuyển '{item.filename}': {proc.stderr.strip()}")
    return out_path


def _copy_or_link(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except Exception:
        shutil.copy2(src, dst)


def prepare_media_for_mode(
    items: List[MediaItem],
    staging_dir: Path,
    mode: str,
    bitrate_kbps: int = 192,
    normalize: bool = True,
    ascii_filenames: bool = True,
    prefix_track_number: bool = True,
    video_res_label: str = "800x480 (MZD 7\" chuẩn)",
    keep_mp4_original: bool = False,
    keep_mp3_original: bool = True,
    auto_sort_mzd: bool = True,
    movies_folder: str = "Movies",
    music_folder: str = "Music",
    extra_folders: Optional[List[str]] = None,
    use_cache: bool = True,
    log_cb: Optional[Callable[[str], None]] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> List[Path]:
    staging_dir.mkdir(parents=True, exist_ok=True)
    if mode != MODE_AUDIO_CD and extra_folders:
        for f in extra_folders:
            nf = normalize_folder_path(f, ascii_only=ascii_filenames)
            if nf:
                (staging_dir / Path(*nf.split("/"))).mkdir(parents=True, exist_ok=True)

    cache_dir = get_cache_dir() if use_cache else None
    outputs: List[Path] = []
    total = len(items)
    folder_counters: dict[str, int] = {}

    for idx, item in enumerate(items, start=1):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Đã hủy trong quá trình chuẩn bị file.")
        if progress_cb:
            progress_cb(idx - 1, total, f"Đang xử lý ({idx}/{total}): {item.filename}")

        base = sanitize_filename(Path(item.path).stem, ascii_only=ascii_filenames)
        rel_folder = resolve_item_folder(
            item,
            mode=mode,
            auto_sort_mzd=auto_sort_mzd,
            movies_folder=movies_folder,
            music_folder=music_folder,
            ascii_only=ascii_filenames,
        )
        dest_dir = (staging_dir / Path(*rel_folder.split("/"))) if rel_folder else staging_dir
        dest_dir.mkdir(parents=True, exist_ok=True)

        folder_counters[rel_folder] = folder_counters.get(rel_folder, 0) + 1
        seq = folder_counters[rel_folder]
        prefix = f"{seq:02d} - " if prefix_track_number else ""
        display_rel = f"{rel_folder}/" if rel_folder else ""

        if mode == MODE_MZD_MOD:
            if item.has_video:
                out_file = dest_dir / f"{prefix}{base}.mp4"
                if keep_mp4_original and item.ext == ".mp4":
                    if log_cb:
                        log_cb(f"Giữ nguyên MP4 gốc (nhanh): {item.filename} -> {display_rel}{out_file.name}")
                    _copy_or_link(Path(item.path), out_file)
                else:
                    cached = cache_dir / f"{_cache_key(item, 'mp4', f'{video_res_label}|{normalize}')}.mp4" if cache_dir else None
                    if cached and cached.exists() and cached.stat().st_size > 0:
                        if log_cb:
                            log_cb(f"[CACHE] Dùng lại MP4 đã chuyển sẵn: {item.filename} -> {display_rel}{out_file.name}")
                        _copy_or_link(cached, out_file)
                    else:
                        convert_to_mzd_mp4(item, out_file, video_res_label=video_res_label, normalize=normalize, log_cb=log_cb)
                        if cached:
                            _copy_or_link(out_file, cached)
                outputs.append(out_file)
            else:
                out_file = dest_dir / f"{prefix}{base}.mp3"
                if keep_mp3_original and item.ext == ".mp3":
                    if log_cb:
                        log_cb(f"Giữ nguyên MP3 gốc (nhanh): {item.filename} -> {display_rel}{out_file.name}")
                    _copy_or_link(Path(item.path), out_file)
                else:
                    cached = cache_dir / f"{_cache_key(item, 'mp3', f'{bitrate_kbps}|{normalize}')}.mp3" if cache_dir else None
                    if cached and cached.exists() and cached.stat().st_size > 0:
                        if log_cb:
                            log_cb(f"[CACHE] Dùng lại MP3 đã chuyển sẵn: {item.filename} -> {display_rel}{out_file.name}")
                        _copy_or_link(cached, out_file)
                    else:
                        convert_to_mp3(
                            item,
                            out_file,
                            bitrate_kbps=bitrate_kbps,
                            normalize=normalize,
                            track_no=seq,
                            total_tracks=total,
                            log_cb=log_cb,
                        )
                        if cached:
                            _copy_or_link(out_file, cached)
                outputs.append(out_file)
        elif mode == MODE_MP3_CD:
            out_file = dest_dir / f"{prefix}{base}.mp3"
            if keep_mp3_original and item.ext == ".mp3":
                if log_cb:
                    log_cb(f"Giữ nguyên MP3 gốc (nhanh): {item.filename} -> {display_rel}{out_file.name}")
                _copy_or_link(Path(item.path), out_file)
            else:
                cached = cache_dir / f"{_cache_key(item, 'mp3', f'{bitrate_kbps}|{normalize}')}.mp3" if cache_dir else None
                if cached and cached.exists() and cached.stat().st_size > 0:
                    if log_cb:
                        log_cb(f"[CACHE] Dùng lại MP3 đã chuyển sẵn: {item.filename} -> {display_rel}{out_file.name}")
                    _copy_or_link(cached, out_file)
                else:
                    convert_to_mp3(
                        item,
                        out_file,
                        bitrate_kbps=bitrate_kbps,
                        normalize=normalize,
                        track_no=seq,
                        total_tracks=total,
                        log_cb=log_cb,
                    )
                    if cached:
                        _copy_or_link(out_file, cached)
            outputs.append(out_file)
        elif mode == MODE_AUDIO_CD:
            out_file = staging_dir / f"{idx:02d}_{base}.wav"
            cached = cache_dir / f"{_cache_key(item, 'wav', f'{normalize}')}.wav" if cache_dir else None
            if cached and cached.exists() and cached.stat().st_size > 44:
                if log_cb:
                    log_cb(f"[CACHE] Dùng lại WAV đã chuyển sẵn: {item.filename} -> {out_file.name}")
                _copy_or_link(cached, out_file)
            else:
                convert_to_audio_cd_wav(item, out_file, normalize=normalize, log_cb=log_cb)
                if cached:
                    _copy_or_link(out_file, cached)
            outputs.append(out_file)
        else:
            out_file = dest_dir / f"{prefix}{base}{item.ext}"
            if log_cb:
                log_cb(f"Sao chép file gốc: {item.filename} -> {display_rel}{out_file.name}")
            _copy_or_link(Path(item.path), out_file)
            outputs.append(out_file)

    if progress_cb:
        progress_cb(total, total, "Hoàn tất chuẩn bị file!")
    return outputs
