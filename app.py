from __future__ import annotations

import datetime
import os
import shutil
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

from burner_imapi import (
    MediaInfo,
    OpticalDrive,
    burn_audio_cd_imapi2,
    burn_data_disc_imapi2,
    burn_iso_disc_imapi2,
    create_data_iso_imapi2,
    inspect_media,
    list_optical_drives,
)
from env_check import check_all_components, install_ffmpeg_winget
from font_loader import choose_ui_font
from media_tools import (
    CD_AUDIO_MAX_SECONDS,
    CD_DATA_MAX_BYTES,
    DVD_DATA_MAX_BYTES,
    MODE_AUDIO_CD,
    MODE_DATA_DISC,
    MODE_LABELS,
    MODE_MP3_CD,
    MODE_MZD_MOD,
    MediaItem,
    SUPPORTED_EXTENSIONS,
    VIDEO_RES_OPTIONS,
    check_ffmpeg_available,
    clear_cache,
    estimate_item_bytes,
    format_duration,
    format_size,
    get_cache_size_bytes,
    normalize_folder_path,
    prepare_media_for_mode,
    probe_media,
    resolve_item_folder,
)
from project_store import (
    PROJECT_EXT,
    default_session_path,
    load_project,
    save_project,
)

# Physical safety margins (ISO9660 + Joliet overhead + rounding)
DVD_SAFE_BYTES = int(4.25 * 1024 ** 3)
CD_SAFE_BYTES = 685 * 1024 * 1024

# Pro Studio Palette
C_BG = "#F1F5F9"         # App canvas
C_HEADER = "#0F172A"     # Deep slate header
C_HEADER_SUB = "#94A3B8"
C_ACCENT = "#E11D48"     # Mazda crimson badge
C_PRIMARY = "#2563EB"    # Primary action blue
C_PRIMARY_HOVER = "#1D4ED8"
C_DANGER = "#DC2626"
C_CARD = "#FFFFFF"
C_BORDER = "#CBD5E1"
C_TEXT = "#0F172A"
C_MUTED = "#475569"
C_OK = "#047857"
C_WARN = "#B45309"
C_CONSOLE_BG = "#0B1120"
C_CONSOLE_FG = "#E2E8F0"


class Mazda2DiscBurnerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.ui_font = choose_ui_font(root)
        self.root.title("Mazda 2 Disc Burner Pro — MZD Connect Mod Edition")
        self.root.geometry("1120x840")
        self.root.minsize(980, 760)
        self.root.configure(bg=C_BG)
        self._logo_img: Optional[tk.PhotoImage] = None
        self._apply_app_icon()

        self.items: List[MediaItem] = []
        self.drives: List[OpticalDrive] = []
        self.current_media: Optional[MediaInfo] = None
        self.current_project_path: Optional[Path] = None
        self.dirty = False
        self.speed_map: Dict[str, int] = {"Tự động (Ổ đĩa quyết định)": 0}
        self.busy = False
        self.cancel_event = threading.Event()
        self.log_lines: List[str] = []

        self.mode_var = tk.StringVar(value=MODE_MZD_MOD)
        self.bitrate_var = tk.IntVar(value=192)
        self.video_res_var = tk.StringVar(value=list(VIDEO_RES_OPTIONS.keys())[0])
        self.keep_mp4_var = tk.BooleanVar(value=False)
        self.keep_mp3_var = tk.BooleanVar(value=True)
        self.auto_sort_mzd_var = tk.BooleanVar(value=True)
        self.custom_folders: List[str] = ["Movies", "Music"]
        self.normalize_var = tk.BooleanVar(value=True)
        self.ascii_var = tk.BooleanVar(value=True)
        self.prefix_var = tk.BooleanVar(value=True)
        self.volume_label_var = tk.StringVar(value="MAZDA2_MEDIA")

        self.drive_var = tk.StringVar(value="")
        self.speed_var = tk.StringVar(value="Tự động (Ổ đĩa quyết định)")
        self.media_status_var = tk.StringVar(value="Chưa kiểm tra đĩa trong ổ. Bấm 'Kiểm tra đĩa' trước khi ghi!")
        self.verify_var = tk.BooleanVar(value=False)
        self.finalize_var = tk.BooleanVar(value=True)
        self.eject_var = tk.BooleanVar(value=True)

        self.stage_var = tk.StringVar(value="Trạng thái: Sẵn sàng")
        self.status_var = tk.StringVar(value="Sẵn sàng — Phiên làm việc sẽ được tự động lưu.")
        self.capacity_text_var = tk.StringVar(value="0 file | 00:00 | 0 MB / 700 MB")
        self.project_badge_var = tk.StringVar(value="Phiên chưa lưu")

        self._setup_style()
        self._build_ui()
        self._bind_shortcuts()
        self._refresh_drives()
        self._restore_last_session()
        self._update_capacity()
        self._log(f"Giao diện Pro đã sẵn sàng (Font Unicode: {self.ui_font}).")

        if not check_ffmpeg_available():
            self._log("Cảnh báo: Chưa tìm thấy FFmpeg. Bấm 'Kiểm tra / Cài đặt' trên thanh tiêu đề để tự động cài.")
            self.root.after(450, self._prompt_missing_components)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _asset_path(self, rel: str) -> Path:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS) / rel
        return Path(__file__).resolve().parent / rel

    def _apply_app_icon(self) -> None:
        try:
            ico = self._asset_path("assets/app_icon.ico")
            if ico.exists():
                self.root.iconbitmap(default=str(ico))
        except Exception:
            pass
        try:
            png = self._asset_path("assets/app_logo_40.png")
            if png.exists():
                self._logo_img = tk.PhotoImage(file=str(png))
        except Exception:
            self._logo_img = None

    def _f(self, size: int = 9, weight: str = "normal") -> tuple:
        if weight == "bold":
            return (self.ui_font, size, "bold")
        return (self.ui_font, size)

    def _setup_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(".", font=self._f(9), background=C_CARD, foreground=C_TEXT)
        style.configure("TFrame", background=C_CARD)
        style.configure("Canvas.TFrame", background=C_BG)
        style.configure("TLabel", background=C_CARD, foreground=C_TEXT, font=self._f(9))
        style.configure("Muted.TLabel", background=C_CARD, foreground=C_MUTED, font=self._f(8))
        style.configure("SectionTitle.TLabel", background=C_CARD, foreground=C_TEXT, font=self._f(10, "bold"))
        style.configure("Stage.TLabel", background=C_CARD, foreground=C_PRIMARY, font=self._f(9, "bold"))
        style.configure("MediaOk.TLabel", background=C_CARD, foreground=C_OK, font=self._f(9, "bold"))

        style.configure("TCheckbutton", background=C_CARD, foreground=C_TEXT, font=self._f(9))
        style.map("TCheckbutton", background=[("active", C_CARD)])

        style.configure(
            "TButton",
            font=self._f(9),
            padding=(10, 5),
            background="#F8FAFC",
            foreground=C_TEXT,
            bordercolor=C_BORDER,
            relief="flat",
        )
        style.map(
            "TButton",
            background=[("active", "#E2E8F0"), ("disabled", "#F1F5F9")],
            foreground=[("disabled", "#94A3B8")],
        )

        style.configure(
            "Primary.TButton",
            font=self._f(10, "bold"),
            padding=(16, 7),
            background=C_PRIMARY,
            foreground="#FFFFFF",
            bordercolor=C_PRIMARY,
        )
        style.map(
            "Primary.TButton",
            background=[("active", C_PRIMARY_HOVER), ("disabled", "#93C5FD")],
            foreground=[("disabled", "#FFFFFF")],
        )

        style.configure(
            "Danger.TButton",
            font=self._f(9, "bold"),
            padding=(10, 5),
            background="#FEF2F2",
            foreground=C_DANGER,
            bordercolor="#FECACA",
        )
        style.map(
            "Danger.TButton",
            background=[("active", "#FEE2E2"), ("disabled", "#F8FAFC")],
            foreground=[("disabled", "#94A3B8")],
        )

        style.configure(
            "Header.TButton",
            font=self._f(9),
            padding=(10, 5),
            background="#1E293B",
            foreground="#F8FAFC",
            bordercolor="#334155",
        )
        style.map(
            "Header.TButton",
            background=[("active", "#334155")],
            foreground=[("active", "#FFFFFF")],
        )

        style.configure(
            "Treeview",
            font=self._f(9),
            rowheight=26,
            background="#FFFFFF",
            fieldbackground="#FFFFFF",
            foreground=C_TEXT,
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            font=self._f(9, "bold"),
            background="#F1F5F9",
            foreground="#1E293B",
            padding=(6, 5),
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", "#DBEAFE")],
            foreground=[("selected", "#0F172A")],
        )

        style.configure(
            "Blue.Horizontal.TProgressbar",
            troughcolor="#E2E8F0",
            background=C_PRIMARY,
            borderwidth=0,
            thickness=10,
        )
        style.configure(
            "Cap.Horizontal.TProgressbar",
            troughcolor="#E2E8F0",
            background="#0D9488",
            borderwidth=0,
            thickness=12,
        )
        style.configure(
            "CapWarn.Horizontal.TProgressbar",
            troughcolor="#FEF3C7",
            background="#D97706",
            borderwidth=0,
            thickness=12,
        )
        style.configure(
            "CapDanger.Horizontal.TProgressbar",
            troughcolor="#FEE2E2",
            background="#DC2626",
            borderwidth=0,
            thickness=12,
        )

    def _card(self, parent, title: str, pack_side: str = "top", fill: str = "x", expand: bool = False) -> tk.Frame:
        outer = tk.Frame(parent, bg=C_CARD, highlightbackground=C_BORDER, highlightthickness=1, bd=0)
        outer.pack(side=pack_side, fill=fill, expand=expand, padx=14, pady=(6, 0))
        inner = ttk.Frame(outer, padding=(12, 8, 12, 10))
        inner.pack(fill="both", expand=True)
        ttk.Label(inner, text=title, style="SectionTitle.TLabel").pack(anchor="w", pady=(0, 6))
        return inner

    def _build_ui(self) -> None:
        # ---- TOP DARK STUDIO HEADER (2-row layout: NEVER clips on compact windows!) ----
        header = tk.Frame(self.root, bg=C_HEADER)
        header.pack(side="top", fill="x")

        h_top = tk.Frame(header, bg=C_HEADER)
        h_top.pack(side="top", fill="x", padx=14, pady=(9, 6))

        if self._logo_img is not None:
            tk.Label(h_top, image=self._logo_img, bg=C_HEADER, bd=0).pack(side="left", padx=(0, 10))

        h_left = tk.Frame(h_top, bg=C_HEADER)
        h_left.pack(side="left", fill="x", expand=True)

        title_row = tk.Frame(h_left, bg=C_HEADER)
        title_row.pack(anchor="w", fill="x")
        tk.Label(
            title_row,
            text="Mazda 2 Disc Burner Pro",
            bg=C_HEADER,
            fg="#FFFFFF",
            font=self._f(14, "bold"),
        ).pack(side="left")
        tk.Label(
            title_row,
            text=" MZD CONNECT MOD ",
            bg=C_ACCENT,
            fg="#FFFFFF",
            font=self._f(8, "bold"),
            padx=5,
            pady=1,
        ).pack(side="left", padx=(8, 0), pady=(2, 0))
        tk.Label(
            title_row,
            textvariable=self.project_badge_var,
            bg="#1E293B",
            fg="#CBD5E1",
            font=self._f(8),
            padx=7,
            pady=1,
        ).pack(side="left", padx=(8, 0), pady=(2, 0))
        tk.Label(
            title_row,
            text="v1.6.0",
            bg=C_HEADER,
            fg="#64748B",
            font=self._f(8, "bold"),
        ).pack(side="right", padx=(6, 0))

        tk.Label(
            h_left,
            text="Tối ưu MP3/MP4 • Cache chuyển đổi thông minh • Ghi CD/DVD trực tiếp từ danh sách, thư mục hoặc file .ISO • Nhật ký IMAPI2 thời gian thực",
            bg=C_HEADER,
            fg=C_HEADER_SUB,
            font=self._f(8),
        ).pack(anchor="w", pady=(1, 0))

        h_bar = tk.Frame(header, bg="#1E293B", pady=4)
        h_bar.pack(side="top", fill="x")
        bar_inner = tk.Frame(h_bar, bg="#1E293B")
        bar_inner.pack(side="left", padx=14)
        ttk.Button(bar_inner, text="📂 Mở dự án", style="Header.TButton", command=self._open_project).pack(side="left", padx=(0, 5))
        ttk.Button(bar_inner, text="💾 Lưu dự án (Ctrl+S)", style="Header.TButton", command=self._save_project_quick).pack(side="left", padx=(0, 5))
        ttk.Button(bar_inner, text="📝 Lưu thành...", style="Header.TButton", command=self._save_project_as).pack(side="left", padx=(0, 12))
        ttk.Button(bar_inner, text="🧹 Dọn cache", style="Header.TButton", command=self._clear_conversion_cache).pack(side="left", padx=(0, 12))
        ttk.Button(bar_inner, text="⚙ Kiểm tra / Cài đặt", style="Header.TButton", command=self._open_env_dialog).pack(side="left", padx=(0, 5))
        ttk.Button(bar_inner, text="? Hướng dẫn", style="Header.TButton", command=self._open_guide_dialog).pack(side="left")

        # ---- BOTTOM STATUS BAR ----
        status_bar = tk.Frame(self.root, bg="#E2E8F0", height=24)
        status_bar.pack(side="bottom", fill="x")
        tk.Label(
            status_bar,
            textvariable=self.status_var,
            bg="#E2E8F0",
            fg="#1E293B",
            font=self._f(8),
            anchor="w",
            padx=12,
            pady=3,
        ).pack(fill="x")

        # ---- BOTTOM CARD 4: LIVE PROGRESS & CONSOLE LOG (ALWAYS VISIBLE!) ----
        log_card = self._card(self.root, "4. Tiến trình thực hiện & Nhật ký chi tiết (Real-time Console)", pack_side="bottom")
        prog_hdr = ttk.Frame(log_card)
        prog_hdr.pack(fill="x", pady=(0, 4))
        ttk.Label(prog_hdr, textvariable=self.stage_var, style="Stage.TLabel").pack(side="left")
        ttk.Button(prog_hdr, text="Lưu nhật ký (.log)", command=self._save_log).pack(side="right", padx=(5, 0))
        ttk.Button(prog_hdr, text="Xóa log", width=8, command=self._clear_log).pack(side="right")

        self.job_progress = ttk.Progressbar(
            log_card,
            orient="horizontal",
            mode="determinate",
            maximum=100,
            style="Blue.Horizontal.TProgressbar",
        )
        self.job_progress.pack(fill="x", pady=(0, 5))

        log_inner = ttk.Frame(log_card)
        log_inner.pack(fill="x")
        self.log_text = tk.Text(
            log_inner,
            height=6,
            font=("Consolas", 9),
            state="disabled",
            bg=C_CONSOLE_BG,
            fg=C_CONSOLE_FG,
            relief="flat",
            padx=8,
            pady=6,
        )
        log_vsb = ttk.Scrollbar(log_inner, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_vsb.set)
        self.log_text.pack(side="left", fill="x", expand=True)
        log_vsb.pack(side="right", fill="y")

        # ---- BOTTOM CARD 3: DRIVE, SPEED, MEDIA INSPECTOR & ACTIONS ----
        action_card = self._card(self.root, "3. Ổ ghi đĩa, Tốc độ ghi, Kiểm tra đĩa & Thực thi", pack_side="bottom")

        drow = ttk.Frame(action_card)
        drow.pack(fill="x", pady=(0, 5))
        ttk.Label(drow, text="Ổ ghi quang:").pack(side="left")
        self.drive_combo = ttk.Combobox(drow, textvariable=self.drive_var, state="readonly", width=34)
        self.drive_combo.pack(side="left", padx=(6, 6))
        self.drive_combo.bind("<<ComboboxSelected>>", lambda e: self._clear_media_info())
        ttk.Button(drow, text="Quét lại ổ", command=self._refresh_drives).pack(side="left", padx=(0, 4))
        self.btn_inspect = ttk.Button(drow, text="🔍 Kiểm tra đĩa", command=self._inspect_current_disc)
        self.btn_inspect.pack(side="left", padx=(0, 14))

        ttk.Label(drow, text="Tốc độ ghi:").pack(side="left")
        self.speed_combo = ttk.Combobox(
            drow,
            textvariable=self.speed_var,
            values=list(self.speed_map.keys()),
            state="readonly",
            width=25,
        )
        self.speed_combo.pack(side="left", padx=(6, 0))
        self.speed_combo.bind("<<ComboboxSelected>>", lambda e: self._mark_dirty_and_autosave())

        mrow = ttk.Frame(action_card)
        mrow.pack(fill="x", pady=(0, 7))
        self.media_status_label = ttk.Label(mrow, textvariable=self.media_status_var, style="MediaOk.TLabel")
        self.media_status_label.pack(side="left")
        ttk.Checkbutton(mrow, text="Mở khay khi xong", variable=self.eject_var, command=self._mark_dirty_and_autosave).pack(side="right", padx=(10, 0))
        ttk.Checkbutton(mrow, text="Đóng đĩa (Finalize)", variable=self.finalize_var, command=self._mark_dirty_and_autosave).pack(side="right", padx=(10, 0))
        ttk.Checkbutton(mrow, text="Xác minh sau ghi (Verify)", variable=self.verify_var, command=self._mark_dirty_and_autosave).pack(side="right", padx=(10, 0))

        brow = ttk.Frame(action_card)
        brow.pack(fill="x")
        self.btn_stage = ttk.Button(brow, text="📁 Xuất thư mục (USB)", command=self._start_export_folder)
        self.btn_stage.pack(side="left", padx=(0, 5))
        self.btn_iso = ttk.Button(brow, text="💿 Tạo .ISO", command=self._start_create_iso)
        self.btn_iso.pack(side="left", padx=(0, 8))
        self.btn_burn_folder = ttk.Button(brow, text="Ghi từ thư mục sẵn", command=self._start_burn_existing_folder)
        self.btn_burn_folder.pack(side="left", padx=(0, 5))
        self.btn_burn_iso = ttk.Button(brow, text="Ghi từ file .ISO sẵn", command=self._start_burn_existing_iso)
        self.btn_burn_iso.pack(side="left", padx=(0, 8))
        self.btn_cancel = ttk.Button(brow, text="⏹ Hủy", style="Danger.TButton", state="disabled", command=self._request_cancel)
        self.btn_cancel.pack(side="left", padx=(0, 6))
        self.btn_burn = ttk.Button(brow, text="🔥 Ghi đĩa từ danh sách", style="Primary.TButton", command=self._start_burn_disc)
        self.btn_burn.pack(side="right")

        # ---- TOP CARD 1: MODE & ENCODING OPTIONS ----
        opts_card = self._card(self.root, "1. Chế độ đĩa & Tùy chọn tối ưu Mazda Connect", pack_side="top")

        row1 = ttk.Frame(opts_card)
        row1.pack(fill="x", pady=(0, 5))
        ttk.Label(row1, text="Chế độ:").pack(side="left")
        self.mode_combo = ttk.Combobox(
            row1,
            values=[
                MODE_LABELS[MODE_MZD_MOD],
                MODE_LABELS[MODE_MP3_CD],
                MODE_LABELS[MODE_AUDIO_CD],
                MODE_LABELS[MODE_DATA_DISC],
            ],
            state="readonly",
            width=45,
        )
        self.mode_combo.current(0)
        self.mode_combo.pack(side="left", padx=(6, 16))
        self.mode_combo.bind("<<ComboboxSelected>>", self._on_mode_change)

        ttk.Label(row1, text="Bitrate MP3:").pack(side="left")
        self.bitrate_combo = ttk.Combobox(
            row1,
            values=["128", "192", "256", "320"],
            state="readonly",
            width=5,
            textvariable=self.bitrate_var,
        )
        self.bitrate_combo.pack(side="left", padx=(4, 3))
        self.bitrate_combo.bind("<<ComboboxSelected>>", lambda e: (self._update_capacity(), self._mark_dirty_and_autosave()))
        ttk.Label(row1, text="kbps").pack(side="left")

        ttk.Label(row1, text="Nhãn đĩa:").pack(side="left", padx=(16, 4))
        lbl_entry = ttk.Entry(row1, textvariable=self.volume_label_var, width=16)
        lbl_entry.pack(side="left")
        lbl_entry.bind("<FocusOut>", lambda e: self._mark_dirty_and_autosave())

        row2 = ttk.Frame(opts_card)
        row2.pack(fill="x")
        ttk.Label(row2, text="Độ phân giải MP4:").pack(side="left")
        self.video_res_combo = ttk.Combobox(
            row2,
            textvariable=self.video_res_var,
            values=list(VIDEO_RES_OPTIONS.keys()),
            state="readonly",
            width=24,
        )
        self.video_res_combo.pack(side="left", padx=(6, 14))
        self.video_res_combo.bind("<<ComboboxSelected>>", lambda e: self._on_video_opt_change())

        self.chk_keep_mp4 = ttk.Checkbutton(
            row2,
            text="Giữ MP4 gốc (nhanh)",
            variable=self.keep_mp4_var,
            command=self._on_video_opt_change,
        )
        self.chk_keep_mp4.pack(side="left", padx=(0, 10))
        self.chk_keep_mp3 = ttk.Checkbutton(
            row2,
            text="Giữ MP3 gốc (nhanh)",
            variable=self.keep_mp3_var,
            command=self._on_video_opt_change,
        )
        self.chk_keep_mp3.pack(side="left", padx=(0, 10))
        ttk.Checkbutton(row2, text="Cân bằng âm lượng", variable=self.normalize_var, command=self._mark_dirty_and_autosave).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(row2, text="Bỏ dấu tên file", variable=self.ascii_var, command=self._mark_dirty_and_autosave).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(row2, text="Đánh số 01-, 02-", variable=self.prefix_var, command=self._mark_dirty_and_autosave).pack(side="left", padx=(0, 8))
        self.chk_auto_sort = ttk.Checkbutton(
            row2,
            text="Tự xếp Movies/Music",
            variable=self.auto_sort_mzd_var,
            command=self._on_video_opt_change,
        )
        self.chk_auto_sort.pack(side="left")

        # ---- MIDDLE EXPANDABLE CARD 2: PLAYLIST ----
        files_card = self._card(self.root, "2. Danh sách bài hát & video media", pack_side="top", fill="both", expand=True)

        toolbar = ttk.Frame(files_card)
        toolbar.pack(side="top", fill="x", pady=(0, 5))
        ttk.Button(toolbar, text="＋ Thêm file MP3/MP4", command=self._add_files).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="📁 Thêm thư mục", command=self._add_folder).pack(side="left", padx=4)
        ttk.Button(toolbar, text="🗂 Tạo / Gán thư mục", command=self._open_folder_dialog).pack(side="left", padx=(10, 4))
        ttk.Button(toolbar, text="⇄ Tự xếp Movies/Music", command=self._auto_sort_items).pack(side="left", padx=4)
        ttk.Button(toolbar, text="▲ Lên", width=7, command=lambda: self._move_item(-1)).pack(side="left", padx=(10, 2))
        ttk.Button(toolbar, text="▼ Xuống", width=8, command=lambda: self._move_item(1)).pack(side="left", padx=2)
        ttk.Button(toolbar, text="✕ Xóa chọn", command=self._remove_selected).pack(side="left", padx=(10, 4))
        ttk.Button(toolbar, text="Xóa hết", command=self._clear_all).pack(side="left", padx=4)

        # Pack capacity bar with side="bottom" BEFORE tree_container so it is ALWAYS VISIBLE!
        cap_row = ttk.Frame(files_card)
        cap_row.pack(side="bottom", fill="x", pady=(6, 0))
        ttk.Label(cap_row, text="Dung lượng đĩa:", style="Muted.TLabel").pack(side="left", padx=(0, 8))
        self.cap_progress = ttk.Progressbar(
            cap_row,
            orient="horizontal",
            mode="determinate",
            maximum=100,
            style="Cap.Horizontal.TProgressbar",
        )
        self.cap_progress.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.capacity_label = ttk.Label(cap_row, textvariable=self.capacity_text_var, font=self._f(9, "bold"))
        self.capacity_label.pack(side="right")

        tree_container = tk.Frame(files_card, bg=C_BORDER, bd=1, relief="flat")
        tree_container.pack(side="top", fill="both", expand=True)
        tree_inner = ttk.Frame(tree_container)
        tree_inner.pack(fill="both", expand=True, padx=1, pady=1)

        cols = ("idx", "folder", "name", "type", "duration", "est_size")
        self.tree = ttk.Treeview(tree_inner, columns=cols, show="headings", selectmode="extended", height=6)
        self.tree.tag_configure("odd", background="#FFFFFF")
        self.tree.tag_configure("even", background="#F8FAFC")
        self.tree.heading("idx", text="#")
        self.tree.heading("folder", text="Thư mục đích")
        self.tree.heading("name", text="Tên file / Bài hát / Video")
        self.tree.heading("type", text="Loại / Codec")
        self.tree.heading("duration", text="Thời lượng")
        self.tree.heading("est_size", text="Dung lượng ước tính")

        self.tree.column("idx", width=40, anchor="center", stretch=False)
        self.tree.column("folder", width=115, anchor="w", stretch=False)
        self.tree.column("name", width=445, anchor="w")
        self.tree.column("type", width=125, anchor="center", stretch=False)
        self.tree.column("duration", width=90, anchor="center", stretch=False)
        self.tree.column("est_size", width=135, anchor="e", stretch=False)

        vsb = ttk.Scrollbar(tree_inner, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-s>", lambda e: self._save_project_quick())
        self.root.bind("<Control-o>", lambda e: self._open_project())
        self.tree.bind("<Delete>", lambda e: self._remove_selected())

    # ---- Project / Session Persistence ----
    def _collect_settings(self) -> Dict[str, Any]:
        return {
            "mode": self.mode_var.get(),
            "bitrate_kbps": int(self.bitrate_var.get()),
            "video_res_label": self.video_res_var.get(),
            "keep_mp4_original": bool(self.keep_mp4_var.get()),
            "keep_mp3_original": bool(self.keep_mp3_var.get()),
            "auto_sort_mzd": bool(self.auto_sort_mzd_var.get()),
            "custom_folders": list(self.custom_folders),
            "normalize": bool(self.normalize_var.get()),
            "ascii_filenames": bool(self.ascii_var.get()),
            "prefix_track_number": bool(self.prefix_var.get()),
            "volume_label": self.volume_label_var.get().strip() or "MAZDA2_MEDIA",
            "verify": bool(self.verify_var.get()),
            "finalize": bool(self.finalize_var.get()),
            "eject": bool(self.eject_var.get()),
            "preferred_speed_label": self.speed_var.get(),
        }

    def _apply_settings(self, s: Dict[str, Any]) -> None:
        mode = str(s.get("mode") or MODE_MZD_MOD)
        if mode in MODE_LABELS:
            self.mode_var.set(mode)
            vals = list(self.mode_combo["values"])
            lbl = MODE_LABELS[mode]
            if lbl in vals:
                self.mode_combo.current(vals.index(lbl))
        if "bitrate_kbps" in s:
            self.bitrate_var.set(int(s["bitrate_kbps"]))
        if s.get("video_res_label") in VIDEO_RES_OPTIONS:
            self.video_res_var.set(str(s["video_res_label"]))
        if "keep_mp4_original" in s:
            self.keep_mp4_var.set(bool(s["keep_mp4_original"]))
        if "keep_mp3_original" in s:
            self.keep_mp3_var.set(bool(s["keep_mp3_original"]))
        if "auto_sort_mzd" in s:
            self.auto_sort_mzd_var.set(bool(s["auto_sort_mzd"]))
        if isinstance(s.get("custom_folders"), list):
            loaded_folders = [str(f).strip() for f in s["custom_folders"] if str(f).strip()]
            self.custom_folders = loaded_folders or ["Movies", "Music"]
        if "normalize" in s:
            self.normalize_var.set(bool(s["normalize"]))
        if "ascii_filenames" in s:
            self.ascii_var.set(bool(s["ascii_filenames"]))
        if "prefix_track_number" in s:
            self.prefix_var.set(bool(s["prefix_track_number"]))
        if s.get("volume_label"):
            self.volume_label_var.set(str(s["volume_label"]))
        if "verify" in s:
            self.verify_var.set(bool(s["verify"]))
        if "finalize" in s:
            self.finalize_var.set(bool(s["finalize"]))
        if "eject" in s:
            self.eject_var.set(bool(s["eject"]))
        self._sync_mode_widgets()

    def _update_project_badge(self) -> None:
        if self.current_project_path:
            star = " *" if self.dirty else ""
            self.project_badge_var.set(f"Dự án: {self.current_project_path.name}{star}")
        else:
            star = " *" if (self.dirty and self.items) else ""
            self.project_badge_var.set(f"Phiên làm việc tự động{star}")

    def _mark_dirty_and_autosave(self) -> None:
        self.dirty = True
        self._update_project_badge()
        try:
            save_project(default_session_path(), self.items, self._collect_settings())
        except Exception:
            pass

    def _restore_last_session(self) -> None:
        sp = default_session_path()
        if not sp.exists():
            return
        try:
            items, settings, missing = load_project(sp)
            self._apply_settings(settings)
            self.items = items
            self._refresh_tree()
            self._update_capacity()
            self.dirty = False
            self._update_project_badge()
            if items:
                self._log(f"Đã khôi phục phiên làm việc gần nhất ({len(items)} file).")
            if missing:
                self._log(f"Bỏ qua {len(missing)} file không còn tồn tại từ phiên trước.")
        except Exception as exc:
            self._log(f"Không thể khôi phục phiên cũ: {exc}")

    def _save_project_quick(self) -> None:
        if self.current_project_path is None:
            self._save_project_as()
            return
        try:
            save_project(self.current_project_path, self.items, self._collect_settings())
            self.dirty = False
            self._update_project_badge()
            self._log(f"Đã lưu dự án: {self.current_project_path}")
            self._set_status(f"Đã lưu dự án: {self.current_project_path.name}")
        except Exception as exc:
            messagebox.showerror("Lỗi lưu dự án", str(exc))

    def _save_project_as(self) -> None:
        default_name = f"{self.volume_label_var.get().strip() or 'mazda2_project'}{PROJECT_EXT}"
        target = filedialog.asksaveasfilename(
            title="Lưu dự án Mazda 2 Disc Burner",
            defaultextension=PROJECT_EXT,
            initialfile=default_name,
            filetypes=[("Mazda 2 Disc Burner Project", f"*{PROJECT_EXT}"), ("JSON", "*.json")],
        )
        if not target:
            return
        self.current_project_path = Path(target)
        self._save_project_quick()

    def _open_project(self) -> None:
        if self.busy:
            return
        target = filedialog.askopenfilename(
            title="Mở dự án đã lưu",
            filetypes=[("Mazda 2 Disc Burner Project", f"*{PROJECT_EXT}"), ("JSON", "*.json"), ("All files", "*.*")],
        )
        if not target:
            return
        try:
            items, settings, missing = load_project(Path(target))
            self.current_project_path = Path(target)
            self._apply_settings(settings)
            self.items = items
            self._refresh_tree()
            self._update_capacity()
            self.dirty = False
            self._update_project_badge()
            self._mark_dirty_and_autosave()
            self.dirty = False
            self._update_project_badge()
            self._log(f"Đã mở dự án: {target} ({len(items)} file).")
            if missing:
                messagebox.showwarning(
                    "Thiếu một số file",
                    f"Đã mở dự án với {len(items)} file.\nCó {len(missing)} file đã bị di chuyển hoặc xóa khỏi máy tính.",
                )
        except Exception as exc:
            messagebox.showerror("Lỗi mở dự án", str(exc))

    def _on_close(self) -> None:
        try:
            save_project(default_session_path(), self.items, self._collect_settings())
        except Exception:
            pass
        if self.busy:
            if not messagebox.askyesno("Đang xử lý", "Đang có tiến trình chạy. Bạn chắc chắn muốn thoát?"):
                return
        self.root.destroy()

    # ---- Logging & Progress Helpers ----
    def _log(self, message: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        self.log_lines.append(line)

        def append() -> None:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

        self.root.after(0, append)

    def _clear_log(self) -> None:
        self.log_lines.clear()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _save_log(self) -> None:
        if not self.log_lines:
            messagebox.showinfo("Trống", "Chưa có nhật ký để lưu.")
            return
        path = filedialog.asksaveasfilename(
            title="Lưu nhật ký ghi đĩa",
            defaultextension=".log",
            initialfile=f"mazda2_burn_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.log",
            filetypes=[("Log file", "*.log"), ("Text file", "*.txt")],
        )
        if path:
            Path(path).write_text("\n".join(self.log_lines), encoding="utf-8")
            self._log(f"Đã lưu nhật ký tại: {path}")

    def _set_status(self, message: str) -> None:
        self.root.after(0, lambda: self.status_var.set(message))

    def _set_stage(self, message: str) -> None:
        self.root.after(0, lambda: self.stage_var.set(message))

    def _set_progress(self, value: float, maximum: float = 100.0) -> None:
        pct = max(0.0, min(100.0, (value / maximum) * 100.0 if maximum > 0 else 0.0))
        self.root.after(0, lambda: self.job_progress.configure(value=pct))

    def _set_busy(self, is_busy: bool) -> None:
        self.busy = is_busy
        state = "disabled" if is_busy else "normal"
        cancel_state = "normal" if is_busy else "disabled"
        if not is_busy:
            self.cancel_event.clear()

        def apply() -> None:
            self.btn_stage.configure(state=state)
            self.btn_inspect.configure(state=state)
            self.btn_burn.configure(state=state)
            self.btn_burn_folder.configure(state=state)
            self.btn_burn_iso.configure(state=state)
            self.btn_cancel.configure(state=cancel_state)
            if self.mode_var.get() != MODE_AUDIO_CD:
                self.btn_iso.configure(state=state)

        self.root.after(0, apply)

    def _request_cancel(self) -> None:
        if not self.busy:
            return
        if messagebox.askyesno(
            "Xác nhận hủy",
            "Bạn chắc chắn muốn dừng tiến trình hiện tại?\n\n"
            "Lưu ý: Nếu tia laser đang ghi đĩa vật lý (DVD-R/CD-R), dừng giữa chừng sẽ làm hỏng đĩa đó.",
        ):
            self.cancel_event.set()
            self._log("Đã gửi yêu cầu HỦY tiến trình...")
            self._set_stage("Đang hủy tiến trình...")

    # ---- Env Check & User Guide Dialogs ----
    def _prompt_missing_components(self) -> None:
        if messagebox.askyesno(
            "Phát hiện thiếu thành phần",
            "Máy tính chưa cài đặt FFmpeg / FFprobe (cần để chuyển đổi MP3 và tối ưu video MP4).\n\n"
            "Mở trình Kiểm tra & Tự động cài đặt ngay?",
        ):
            self._open_env_dialog(auto_start_if_missing=True)

    def _open_env_dialog(self, auto_start_if_missing: bool = False) -> None:
        win = tk.Toplevel(self.root)
        win.title("Kiểm tra & Tự động cài đặt thành phần")
        win.geometry("700x460")
        win.configure(bg=C_CARD)
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text="Trạng thái các thành phần trên máy tính", font=self._f(12, "bold")).pack(
            anchor="w", padx=14, pady=(12, 6)
        )

        tree = ttk.Treeview(win, columns=("name", "status", "detail"), show="headings", height=5)
        tree.heading("name", text="Thành phần")
        tree.heading("status", text="Trạng thái")
        tree.heading("detail", text="Chi tiết")
        tree.column("name", width=260, anchor="w")
        tree.column("status", width=105, anchor="center", stretch=False)
        tree.column("detail", width=295, anchor="w")
        tree.pack(fill="x", padx=14, pady=4)

        log_box = tk.Text(win, height=11, font=("Consolas", 9), state="disabled", bg=C_CONSOLE_BG, fg=C_CONSOLE_FG, padx=8, pady=6)
        log_box.pack(fill="both", expand=True, padx=14, pady=(6, 8))

        def dlog(msg: str) -> None:
            def _a() -> None:
                log_box.configure(state="normal")
                log_box.insert("end", msg + "\n")
                log_box.see("end")
                log_box.configure(state="disabled")
            win.after(0, _a)

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=14, pady=(0, 12))
        btn_install = ttk.Button(btn_row, text="Tự động cài thành phần còn thiếu", style="Primary.TButton")
        btn_recheck = ttk.Button(btn_row, text="Kiểm tra lại")
        ttk.Button(btn_row, text="Đóng", command=win.destroy).pack(side="right")
        btn_install.pack(side="left", padx=(0, 8))
        btn_recheck.pack(side="left")

        state_holder = {"installing": False, "missing_ffmpeg": False}

        def refresh() -> None:
            tree.delete(*tree.get_children())
            statuses = check_all_components()
            missing_ff = False
            for st in statuses:
                badge = "Đã cài" if st.installed else "Thiếu"
                tree.insert("", "end", values=(st.name, badge, st.detail))
                if st.key in ("ffmpeg", "ffprobe") and not st.installed:
                    missing_ff = True
            state_holder["missing_ffmpeg"] = missing_ff
            if missing_ff:
                btn_install.configure(state="normal" if not state_holder["installing"] else "disabled")
                dlog("Phát hiện thiếu FFmpeg/FFprobe. Bấm nút xanh để tự động cài qua WinGet.")
            else:
                btn_install.configure(state="disabled")
                dlog("Tất cả thành phần cần thiết đã sẵn sàng!")

        def do_install() -> None:
            if state_holder["installing"]:
                return
            state_holder["installing"] = True
            btn_install.configure(state="disabled")
            btn_recheck.configure(state="disabled")
            dlog("=== Bắt đầu tự động cài FFmpeg qua WinGet ===")

            def worker() -> None:
                ok = install_ffmpeg_winget(log_cb=dlog)
                def finish() -> None:
                    state_holder["installing"] = False
                    btn_recheck.configure(state="normal")
                    refresh()
                    if ok:
                        self._log("Đã tự động cài đặt FFmpeg thành công!")
                        messagebox.showinfo("Hoàn tất", "Đã cài đặt FFmpeg/FFprobe thành công!", parent=win)
                win.after(0, finish)

            threading.Thread(target=worker, daemon=True).start()

        btn_install.configure(command=do_install)
        btn_recheck.configure(command=refresh)
        refresh()
        if auto_start_if_missing and state_holder["missing_ffmpeg"]:
            win.after(300, do_install)

    def _open_guide_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Hướng dẫn sử dụng — Mazda 2 Disc Burner Pro")
        win.geometry("780x580")
        win.configure(bg=C_CARD)
        win.transient(self.root)

        guide = tk.Text(win, wrap="word", font=self._f(10), padx=16, pady=14, bg=C_CARD, fg=C_TEXT, relief="flat")
        vsb = ttk.Scrollbar(win, orient="vertical", command=guide.yview)
        guide.configure(yscrollcommand=vsb.set)
        guide.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        content = (
            "HƯỚNG DẪN SỬ DỤNG — MAZDA 2 DISC BURNER PRO\n"
            "============================================================\n\n"
            "1. QUẢN LÝ DỰ ÁN / PHIÊN LÀM VIỆC (.m2proj)\n"
            "• App TỰ ĐỘNG lưu lại danh sách bài hát và toàn bộ thiết lập mỗi khi bạn thay đổi hoặc đóng app.\n"
            "• Bạn cũng có thể bấm 'Lưu dự án' (Ctrl+S) để xuất file .m2proj và 'Mở dự án' (Ctrl+O) để mở lại nhanh khi cần ghi thêm đĩa giống hệt.\n\n"
            "2. GHI ĐĨA AN TOÀN (TRÁNH HỎNG ĐĨA DVD-R / CD-R)\n"
            "• Luôn bấm 'Kiểm tra đĩa trong ổ' trước khi ghi để xác nhận đĩa còn TRỐNG, dung lượng trống thực tế và tốc độ ghi hỗ trợ.\n"
            "• Nên chọn tốc độ ghi 4x (hoặc 2x) cho đầu đọc ô tô — ổn định, ít kén đĩa.\n"
            "• Giữ dung lượng dưới ~4.25 GB với DVD-R 4.7GB (trừ hao header ISO9660/Joliet).\n"
            "• Bật 'Xác minh sau ghi (Verify)' và 'Đóng đĩa (Finalize)'.\n\n"
            "3. LƯU Ý CHO MAZDA 2 (2015) ĐÃ MOD MAZDA CONNECT\n"
            "• Chế độ mặc định tối ưu video MP4 sang H.264 Main L3.1 + yuv420p + AAC 44.1kHz + faststart (800x480 đúng màn 7\").\n"
            "• Ổ đĩa zin theo xe chỉ đọc CD-R/CD-RW (~700 MB). Muốn xem nhiều video MP4 dung lượng lớn mượt nhất: dùng 'Xuất thư mục chuẩn Mazda (USB)' rồi chép vào USB FAT32!\n"
        )
        guide.insert("1.0", content)
        guide.configure(state="disabled")

    # ---- Drives & Media Inspection ----
    def _clear_media_info(self) -> None:
        self.current_media = None
        self.media_status_var.set("Đã đổi ổ đĩa. Bấm 'Kiểm tra đĩa trong ổ' để đọc thông tin đĩa & tốc độ ghi.")
        self.speed_map = {"Tự động (Ổ đĩa quyết định)": 0}
        self.speed_combo["values"] = list(self.speed_map.keys())
        self.speed_combo.current(0)

    def _refresh_drives(self) -> None:
        self.drives = list_optical_drives()
        if not self.drives:
            self.drive_combo["values"] = ["(Không tìm thấy ổ ghi CD/DVD)"]
            self.drive_combo.current(0)
            self._log("Cảnh báo: Chưa phát hiện ổ ghi đĩa quang. Bạn vẫn có thể xuất thư mục (USB) hoặc tạo file .ISO.")
            return
        names = [d.display_name for d in self.drives]
        self.drive_combo["values"] = names
        preferred = 0
        for i, d in enumerate(self.drives):
            if not d.is_virtual_hint:
                preferred = i
                break
        self.drive_combo.current(preferred)
        self._log(f"Tìm thấy {len(self.drives)} ổ đĩa quang: " + ", ".join(names))
        self._clear_media_info()

    def _inspect_current_disc(self) -> None:
        if not self.drives:
            messagebox.showwarning("Không có ổ đĩa", "Không tìm thấy ổ ghi CD/DVD.")
            return
        drive = self.drives[max(0, self.drive_combo.current())]
        self._set_stage("Đang kiểm tra đĩa trong ổ...")
        self._log(f"Đang kiểm tra đĩa trong ổ {drive.display_name}...")
        self.btn_inspect.configure(state="disabled")

        def worker() -> None:
            info = inspect_media(drive.index)
            self.root.after(0, lambda: self._apply_media_info(drive, info))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_media_info(self, drive: OpticalDrive, info: MediaInfo) -> None:
        self.btn_inspect.configure(state="normal")
        self.current_media = info

        if not info.has_media:
            msg = info.error or "Không có đĩa hoặc đĩa không ghi được."
            self.media_status_var.set(f"CHƯA GHI ĐƯỢC: {msg}")
            self.media_status_label.configure(foreground=C_DANGER)
            self._log(f"Kết quả kiểm tra {drive.letter}: KHÔNG GHI ĐƯỢC — {msg}")
            self._set_stage("Trạng thái: Sẵn sàng")
            return

        status_txt = "TRỐNG (Ghi được)" if info.is_blank else ("GHI THÊM ĐƯỢC" if info.is_writable else "ĐÃ ĐÓNG / KHÔNG GHI ĐƯỢC")
        free_str = format_size(info.free_bytes)
        tot_str = format_size(info.total_bytes)
        speeds_str = ", ".join(info.supported_speeds_x) if info.supported_speeds_x else "Mặc định"

        self.media_status_label.configure(foreground=C_OK if info.is_writable else C_DANGER)
        self.media_status_var.set(
            f"Đĩa: {info.media_type_name} | {status_txt} | Trống: {free_str} / {tot_str} | Tốc độ: {speeds_str}"
        )
        self._log(
            f"Kiểm tra {drive.letter}: Loại={info.media_type_name}, Trạng thái={status_txt}, "
            f"Trống={free_str}/{tot_str}, Tốc độ={speeds_str}"
        )

        new_map = {"Tự động (Ổ đĩa quyết định)": 0}
        for label_x, sec_val in zip(info.supported_speeds_x, info.supported_speeds_sectors):
            note = " (Khuyên dùng)" if label_x in ("4x", "4.0x") else ""
            new_map[f"{label_x}{note} [{sec_val} sec/s]"] = sec_val
        self.speed_map = new_map
        vals = list(new_map.keys())
        self.speed_combo["values"] = vals
        pick = 0
        for idx, v in enumerate(vals):
            if "Khuyên dùng" in v:
                pick = idx
                break
        self.speed_combo.current(pick)
        self._set_stage("Trạng thái: Sẵn sàng")

    # ---- Mode & File List ----
    def _sync_mode_widgets(self) -> None:
        mode = self.mode_var.get()
        if mode == MODE_AUDIO_CD:
            self.bitrate_combo.configure(state="disabled")
            self.video_res_combo.configure(state="disabled")
            self.chk_keep_mp4.configure(state="disabled")
            self.chk_keep_mp3.configure(state="disabled")
            self.btn_iso.configure(state="disabled")
        elif mode == MODE_MZD_MOD:
            self.bitrate_combo.configure(state="readonly")
            self.video_res_combo.configure(state="readonly")
            self.chk_keep_mp4.configure(state="normal")
            self.chk_keep_mp3.configure(state="normal")
            if not self.busy:
                self.btn_iso.configure(state="normal")
        elif mode == MODE_MP3_CD:
            self.bitrate_combo.configure(state="readonly")
            self.video_res_combo.configure(state="disabled")
            self.chk_keep_mp4.configure(state="disabled")
            self.chk_keep_mp3.configure(state="normal")
            if not self.busy:
                self.btn_iso.configure(state="normal")
        else:
            self.bitrate_combo.configure(state="disabled")
            self.video_res_combo.configure(state="disabled")
            self.chk_keep_mp4.configure(state="disabled")
            self.chk_keep_mp3.configure(state="disabled")
            if not self.busy:
                self.btn_iso.configure(state="normal")

    def _on_video_opt_change(self) -> None:
        self._refresh_tree()
        self._update_capacity()
        self._mark_dirty_and_autosave()

    def _on_mode_change(self, _event=None) -> None:
        label = self.mode_combo.get()
        for key, val in MODE_LABELS.items():
            if val == label:
                self.mode_var.set(key)
                break
        self._sync_mode_widgets()
        self._refresh_tree()
        self._update_capacity()
        self._mark_dirty_and_autosave()

    def _add_files(self) -> None:
        if self.busy:
            return
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_EXTENSIONS))
        paths = filedialog.askopenfilenames(
            title="Chọn file nhạc / video",
            filetypes=[("Media files", exts), ("All files", "*.*")],
        )
        if paths:
            self._ingest_paths(list(paths))

    def _add_folder(self) -> None:
        if self.busy:
            return
        folder = filedialog.askdirectory(title="Chọn thư mục chứa nhạc / video")
        if not folder:
            return
        found = []
        for root, _, files in os.walk(folder):
            for fn in sorted(files):
                if Path(fn).suffix.lower() in SUPPORTED_EXTENSIONS:
                    found.append(os.path.join(root, fn))
        if not found:
            messagebox.showinfo("Thông báo", "Không tìm thấy file media hợp lệ trong thư mục này.")
            return
        self._ingest_paths(found)

    def _ingest_paths(self, paths: List[str]) -> None:
        self._set_stage(f"Đang đọc thông tin {len(paths)} file...")
        self._set_status(f"Đang phân tích {len(paths)} file bằng FFprobe...")
        existing = {i.path for i in self.items}

        def worker() -> None:
            added = 0
            for idx, p in enumerate(paths, start=1):
                if p in existing:
                    continue
                item = probe_media(p)
                self.items.append(item)
                added += 1
                self._set_progress(idx, len(paths))
            self.root.after(0, lambda: self._after_ingest(added))

        threading.Thread(target=worker, daemon=True).start()

    def _after_ingest(self, added: int) -> None:
        self._refresh_tree()
        self._update_capacity()
        self._set_progress(0, 100)
        self._set_stage("Trạng thái: Sẵn sàng")
        self._set_status(f"Đã thêm {added} file. Tổng: {len(self.items)} file.")
        self._log(f"Đã nạp thêm {added} file (tổng cộng {len(self.items)} file).")
        self._mark_dirty_and_autosave()

    def _open_folder_dialog(self) -> None:
        if self.busy:
            return
        sel = [int(x) for x in self.tree.selection()]
        win = tk.Toplevel(self.root)
        win.title("Tạo & Gán thư mục trên đĩa / USB")
        win.geometry("460x290")
        win.configure(bg=C_CARD)
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text="Quản lý thư mục đích (Mazda Connect Tweak)", font=self._f(11, "bold")).pack(
            anchor="w", padx=14, pady=(12, 4)
        )
        hint = (
            f"Đang chọn {len(sel)} file. "
            "Bản tweak Mazda 2 cần đặt MP4 trong thư mục 'Movies' và MP3 trong 'Music' "
            "(hoặc thư mục con như 'Music/Ballad')."
        )
        ttk.Label(win, text=hint, style="Muted.TLabel", wraplength=420, justify="left").pack(
            anchor="w", padx=14, pady=(0, 8)
        )

        form = ttk.Frame(win)
        form.pack(fill="x", padx=14, pady=4)
        ttk.Label(form, text="Tên thư mục:").pack(side="left")
        folder_var = tk.StringVar(value=self.custom_folders[0] if self.custom_folders else "Movies")
        combo = ttk.Combobox(form, textvariable=folder_var, values=self.custom_folders, width=30)
        combo.pack(side="left", padx=(8, 0), fill="x", expand=True)

        quick = ttk.Frame(win)
        quick.pack(fill="x", padx=14, pady=(4, 8))
        ttk.Label(quick, text="Chọn nhanh:", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        for qname in ("Movies", "Music", "Movies/MV", "Music/Ballad"):
            ttk.Button(quick, text=qname, width=11, command=lambda n=qname: folder_var.set(n)).pack(side="left", padx=(0, 4))

        scope_var = tk.StringVar(value="selected" if sel else "create_only")
        scope_frame = ttk.Frame(win)
        scope_frame.pack(fill="x", padx=14, pady=(2, 8))
        ttk.Radiobutton(scope_frame, text=f"Gán cho {len(sel)} file đang chọn", variable=scope_var, value="selected", state="normal" if sel else "disabled").pack(anchor="w")
        ttk.Radiobutton(scope_frame, text="Chỉ tạo thư mục (sẵn trên đĩa/USB)", variable=scope_var, value="create_only").pack(anchor="w")
        ttk.Radiobutton(scope_frame, text="Gán cho TẤT CẢ file Video (MP4)", variable=scope_var, value="all_video").pack(anchor="w")
        ttk.Radiobutton(scope_frame, text="Gán cho TẤT CẢ file Nhạc (MP3)", variable=scope_var, value="all_audio").pack(anchor="w")

        def apply_folder() -> None:
            raw = folder_var.get().strip()
            clean = normalize_folder_path(raw, ascii_only=self.ascii_var.get())
            if not clean:
                messagebox.showwarning("Tên không hợp lệ", "Vui lòng nhập tên thư mục hợp lệ.", parent=win)
                return
            if clean not in self.custom_folders:
                self.custom_folders.append(clean)

            sc = scope_var.get()
            count = 0
            if sc == "selected":
                for i in sel:
                    if 0 <= i < len(self.items):
                        self.items[i].target_folder = clean
                        count += 1
                self._log(f"Đã gán {count} file vào thư mục '{clean}/'.")
            elif sc == "all_video":
                for it in self.items:
                    if it.has_video or it.ext in (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv"):
                        it.target_folder = clean
                        count += 1
                self._log(f"Đã gán tất cả {count} file video vào '{clean}/'.")
            elif sc == "all_audio":
                for it in self.items:
                    if not (it.has_video or it.ext in (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv")):
                        it.target_folder = clean
                        count += 1
                self._log(f"Đã gán tất cả {count} file nhạc vào '{clean}/'.")
            else:
                self._log(f"Đã tạo thư mục '{clean}/' (sẽ được tạo sẵn khi xuất/ghi đĩa).")

            self._refresh_tree()
            self._mark_dirty_and_autosave()
            win.destroy()

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=14, pady=(6, 12))
        ttk.Button(btn_row, text="Áp dụng", style="Primary.TButton", command=apply_folder).pack(side="right")
        ttk.Button(btn_row, text="Hủy", command=win.destroy).pack(side="right", padx=(0, 8))

    def _auto_sort_items(self) -> None:
        if self.busy:
            return
        sel = [int(x) for x in self.tree.selection()]
        targets = [self.items[i] for i in sel if 0 <= i < len(self.items)] if sel else self.items
        for it in targets:
            it.target_folder = ""
        self.auto_sort_mzd_var.set(True)
        for req in ("Movies", "Music"):
            if req not in self.custom_folders:
                self.custom_folders.append(req)
        self._refresh_tree()
        self._mark_dirty_and_autosave()
        self._log(f"Đã tự động phân loại {len(targets)} file: MP4/Video -> 'Movies/', MP3/Audio -> 'Music/'.")

    def _refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        mode = self.mode_var.get()
        br = int(self.bitrate_var.get())
        vres = self.video_res_var.get()
        keep_mp4 = self.keep_mp4_var.get()
        keep_mp3 = self.keep_mp3_var.get()
        auto_sort = self.auto_sort_mzd_var.get()
        ascii_only = self.ascii_var.get()
        for idx, item in enumerate(self.items, start=1):
            kind = f"VIDEO ({item.ext})" if item.has_video else f"AUDIO ({item.codec or item.ext})"
            est = estimate_item_bytes(item, mode, br, vres, keep_mp4, keep_mp3)
            label = f"{item.title} — {item.artist}" if item.artist else item.title
            folder = resolve_item_folder(item, mode=mode, auto_sort_mzd=auto_sort, ascii_only=ascii_only)
            folder_display = f"/{folder}" if folder else "/ (Gốc)"
            tag = "even" if idx % 2 == 0 else "odd"
            self.tree.insert(
                "",
                "end",
                iid=str(idx - 1),
                tags=(tag,),
                values=(idx, folder_display, label, kind, format_duration(item.duration_sec), format_size(est)),
            )

    def _update_capacity(self) -> None:
        mode = self.mode_var.get()
        br = int(self.bitrate_var.get())
        vres = self.video_res_var.get()
        keep_mp4 = self.keep_mp4_var.get()
        keep_mp3 = self.keep_mp3_var.get()
        total_sec = sum(i.duration_sec for i in self.items)
        total_bytes = sum(estimate_item_bytes(i, mode, br, vres, keep_mp4, keep_mp3) for i in self.items)

        warn = ""
        if mode == MODE_AUDIO_CD:
            pct = min(100.0, (total_sec / CD_AUDIO_MAX_SECONDS) * 100.0)
            self.cap_progress.configure(value=pct)
            if total_sec > CD_AUDIO_MAX_SECONDS:
                warn = " [VƯỢT 80 PHÚT!]"
            self.capacity_text_var.set(
                f"{len(self.items)} bài | {format_duration(total_sec)} / 80:00 | {format_size(total_bytes)}{warn}"
            )
        elif mode == MODE_MP3_CD:
            pct = min(100.0, (total_bytes / CD_DATA_MAX_BYTES) * 100.0)
            self.cap_progress.configure(value=pct)
            if total_bytes > CD_SAFE_BYTES:
                warn = " [SÁT/VƯỢT TRẦN CD!]"
            self.capacity_text_var.set(
                f"{len(self.items)} bài | {format_duration(total_sec)} | {format_size(total_bytes)} / 700 MB (CD){warn}"
            )
        else:
            limit = DVD_DATA_MAX_BYTES if total_bytes > CD_DATA_MAX_BYTES else CD_DATA_MAX_BYTES
            label = "4.37 GB (DVD)" if limit == DVD_DATA_MAX_BYTES else "700 MB (CD)"
            pct = min(100.0, (total_bytes / limit) * 100.0)
            self.cap_progress.configure(value=pct)
            if limit == DVD_DATA_MAX_BYTES and total_bytes > DVD_DATA_MAX_BYTES:
                warn = f" [VƯỢT TRẦN DVD +{format_size(total_bytes - DVD_DATA_MAX_BYTES)}!]"
            elif limit == DVD_DATA_MAX_BYTES and total_bytes > DVD_SAFE_BYTES:
                warn = " [SÁT TRẦN DVD — NÊN BỚT FILE!]"
            elif limit == CD_DATA_MAX_BYTES and total_bytes > CD_SAFE_BYTES:
                warn = " [SÁT TRẦN CD!]"
            self.capacity_text_var.set(
                f"{len(self.items)} file | {format_duration(total_sec)} | {format_size(total_bytes)} / {label}{warn}"
            )

        self.capacity_label.configure(foreground=C_DANGER if warn else C_TEXT)
        if "VƯỢT" in warn:
            self.cap_progress.configure(style="CapDanger.Horizontal.TProgressbar")
        elif "SÁT" in warn:
            self.cap_progress.configure(style="CapWarn.Horizontal.TProgressbar")
        else:
            self.cap_progress.configure(style="Cap.Horizontal.TProgressbar")

    def _move_item(self, delta: int) -> None:
        sel = self.tree.selection()
        if len(sel) != 1:
            return
        idx = int(sel[0])
        new_idx = idx + delta
        if 0 <= new_idx < len(self.items):
            self.items[idx], self.items[new_idx] = self.items[new_idx], self.items[idx]
            self._refresh_tree()
            self.tree.selection_set(str(new_idx))
            self._mark_dirty_and_autosave()

    def _remove_selected(self) -> None:
        sel = sorted((int(x) for x in self.tree.selection()), reverse=True)
        if not sel:
            return
        for idx in sel:
            del self.items[idx]
        self._refresh_tree()
        self._update_capacity()
        self._mark_dirty_and_autosave()

    def _clear_all(self) -> None:
        if not self.items:
            return
        self.items.clear()
        self._refresh_tree()
        self._update_capacity()
        self._mark_dirty_and_autosave()

    # ---- Pre-flight checks ----
    def _check_before_run(self, for_burn: bool = False) -> bool:
        if not self.items:
            messagebox.showwarning("Thiếu dữ liệu", "Vui lòng thêm ít nhất 1 file nhạc/video trước.")
            return False
        mode = self.mode_var.get()
        if mode != MODE_DATA_DISC and not check_ffmpeg_available():
            messagebox.showerror(
                "Thiếu FFmpeg",
                "Không tìm thấy ffmpeg.exe trên máy.\nBấm 'Kiểm tra / Cài đặt' trên thanh tiêu đề để tự động cài.",
            )
            return False
        br = int(self.bitrate_var.get())
        vres = self.video_res_var.get()
        keep_mp4 = self.keep_mp4_var.get()
        keep_mp3 = self.keep_mp3_var.get()
        total_sec = sum(i.duration_sec for i in self.items)
        total_bytes = sum(estimate_item_bytes(i, mode, br, vres, keep_mp4, keep_mp3) for i in self.items)

        if mode == MODE_AUDIO_CD and total_sec > CD_AUDIO_MAX_SECONDS:
            return messagebox.askyesno(
                "Vượt quá 80 phút",
                f"Tổng thời lượng Audio CD là {format_duration(total_sec)} (> 80 phút). Vẫn tiếp tục?",
            )
        if for_burn and total_bytes > DVD_DATA_MAX_BYTES:
            over = format_size(total_bytes - DVD_DATA_MAX_BYTES)
            messagebox.showerror(
                "Vượt quá dung lượng đĩa DVD-R (4.38 GB)!",
                f"Tổng dung lượng thực tế hiện tại là {format_size(total_bytes)} — VƯỢT {over} so với giới hạn 4.38 GB của đĩa DVD-R!\n\n"
                "Cách khắc phục:\n"
                "• Bỏ bớt vài bài ở cuối danh sách cho xuống dưới 4.30 GB (rất nhanh, giữ nguyên chất lượng MP3 gốc), HOẶC\n"
                "• Bỏ tích 'Giữ MP3 gốc (nhanh)' để nén MP3 về 128 kbps cho vừa đĩa (nhưng sẽ mất thời gian chuyển đổi).",
            )
            return False
        if for_burn and total_bytes > DVD_SAFE_BYTES:
            return messagebox.askyesno(
                "Cảnh báo sát trần DVD-R (4.37 GB)",
                f"Dung lượng ước tính là {format_size(total_bytes)} (rất sát hoặc vượt trần 4.37 GB thực tế của DVD-R sau khi cộng header ISO9660/Joliet).\n\n"
                "Nên bỏ bớt 1–2 file để tránh hỏng đĩa! Vẫn tiếp tục?",
            )
        return True

    # ---- Actions ----
    def _clear_conversion_cache(self) -> None:
        if self.busy:
            return
        sz = get_cache_size_bytes()
        if sz == 0:
            messagebox.showinfo("Cache trống", "Hiện không có file tạm chuyển đổi nào trong cache.")
            return
        if messagebox.askyesno("Dọn cache chuyển đổi", f"Cache hiện chiếm {format_size(sz)}.\n\nXóa toàn bộ file đã chuyển đổi sẵn?"):
            n = clear_cache()
            self._log(f"Đã dọn cache chuyển đổi ({n} mục, giải phóng {format_size(sz)}).")

    def _start_burn_existing_folder(self) -> None:
        if self.busy:
            return
        if not self.drives:
            messagebox.showerror("Không có ổ đĩa", "Không tìm thấy ổ ghi CD/DVD.")
            return
        folder = filedialog.askdirectory(title="Chọn thư mục có sẵn để ghi thẳng ra đĩa")
        if not folder:
            return
        drive = self.drives[max(0, self.drive_combo.current())]
        if self.current_media is not None and not self.current_media.is_writable:
            messagebox.showerror("Đĩa không ghi được", "Hãy thay đĩa trống rồi bấm 'Kiểm tra đĩa trong ổ'!")
            return
        speed_label = self.speed_var.get()
        speed_sectors = self.speed_map.get(speed_label, 0)
        if not messagebox.askyesno(
            "Xác nhận ghi từ thư mục sẵn",
            f"Thư mục: {folder}\nỔ ghi: {drive.display_name}\nTốc độ: {speed_label}\n\nGhi thẳng (KHÔNG chuyển đổi lại)?",
        ):
            return
        self._set_busy(True)

        def worker() -> None:
            try:
                self._log(f"=== GHI THẲNG TỪ THƯ MỤC: {folder} ===")
                burn_data_disc_imapi2(
                    drive.index,
                    Path(folder),
                    volume_label=self.volume_label_var.get(),
                    write_speed_sectors=speed_sectors or None,
                    finalize=self.finalize_var.get(),
                    verify=self.verify_var.get(),
                    eject=self.eject_var.get(),
                    log_cb=self._log,
                    progress_cb=lambda pct, msg: (
                        self._set_progress(pct, 100),
                        self._set_stage(msg),
                        self._set_status(msg),
                    ),
                    cancel_event=self.cancel_event,
                )
                self._set_progress(100, 100)
                self._set_stage("HOÀN TẤT GHI ĐĨA TỪ THƯ MỤC!")
                self.root.after(0, lambda: messagebox.showinfo("Thành công", "Đã ghi đĩa từ thư mục thành công!"))
            except Exception as exc:
                self._set_stage("Ghi đĩa thất bại — xem nhật ký bên dưới.")
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi ghi đĩa", str(exc)))
            finally:
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()

    def _start_burn_existing_iso(self) -> None:
        if self.busy:
            return
        if not self.drives:
            messagebox.showerror("Không có ổ đĩa", "Không tìm thấy ổ ghi CD/DVD.")
            return
        iso_file = filedialog.askopenfilename(
            title="Chọn file .ISO để ghi thẳng ra đĩa",
            filetypes=[("ISO image", "*.iso"), ("All files", "*.*")],
        )
        if not iso_file:
            return
        drive = self.drives[max(0, self.drive_combo.current())]
        if self.current_media is not None and not self.current_media.is_writable:
            messagebox.showerror("Đĩa không ghi được", "Hãy thay đĩa trống rồi bấm 'Kiểm tra đĩa trong ổ'!")
            return
        speed_label = self.speed_var.get()
        speed_sectors = self.speed_map.get(speed_label, 0)
        if not messagebox.askyesno(
            "Xác nhận ghi file .ISO",
            f"File ISO: {iso_file}\nỔ ghi: {drive.display_name}\nTốc độ: {speed_label}\n\nGhi thẳng file ISO ra đĩa ngay?",
        ):
            return
        self._set_busy(True)

        def worker() -> None:
            try:
                self._log(f"=== GHI THẲNG TỪ FILE ISO: {iso_file} ===")
                burn_iso_disc_imapi2(
                    drive.index,
                    Path(iso_file),
                    write_speed_sectors=speed_sectors or None,
                    finalize=self.finalize_var.get(),
                    verify=self.verify_var.get(),
                    eject=self.eject_var.get(),
                    log_cb=self._log,
                    progress_cb=lambda pct, msg: (
                        self._set_progress(pct, 100),
                        self._set_stage(msg),
                        self._set_status(msg),
                    ),
                    cancel_event=self.cancel_event,
                )
                self._set_progress(100, 100)
                self._set_stage("HOÀN TẤT GHI FILE ISO!")
                self.root.after(0, lambda: messagebox.showinfo("Thành công", "Đã ghi file ISO ra đĩa thành công!"))
            except Exception as exc:
                self._set_stage("Ghi ISO thất bại — xem nhật ký bên dưới.")
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi ghi ISO", str(exc)))
            finally:
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()

    def _start_export_folder(self) -> None:
        if self.busy or not self._check_before_run(for_burn=False):
            return
        dest = filedialog.askdirectory(title="Chọn thư mục xuất file chuẩn Mazda Connect")
        if not dest:
            return
        out_dir = Path(dest) / (self.volume_label_var.get().strip() or "MAZDA2_MEDIA")
        self._set_busy(True)

        def worker() -> None:
            try:
                self._log(f"=== Bắt đầu xuất thư mục: {out_dir} ===")
                prepare_media_for_mode(
                    self.items,
                    out_dir,
                    mode=self.mode_var.get(),
                    bitrate_kbps=int(self.bitrate_var.get()),
                    normalize=self.normalize_var.get(),
                    ascii_filenames=self.ascii_var.get(),
                    prefix_track_number=self.prefix_var.get(),
                    video_res_label=self.video_res_var.get(),
                    keep_mp4_original=self.keep_mp4_var.get(),
                    keep_mp3_original=self.keep_mp3_var.get(),
                    auto_sort_mzd=self.auto_sort_mzd_var.get(),
                    extra_folders=self.custom_folders if self.auto_sort_mzd_var.get() else [f for f in self.custom_folders if f not in ("Movies", "Music")],
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (
                        self._set_progress(cur, tot),
                        self._set_stage(f"Bước 1/1 — {msg}"),
                        self._set_status(msg),
                    ),
                    cancel_event=self.cancel_event,
                )
                self._set_stage("Hoàn tất xuất thư mục!")
                self._log("=== XUẤT THƯ MỤC HOÀN TẤT ===")
                self.root.after(0, lambda: messagebox.showinfo("Hoàn tất", f"Đã xuất {len(self.items)} file vào:\n{out_dir}"))
            except Exception as exc:
                self._set_stage(f"Lỗi: {exc}")
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi", str(exc)))
            finally:
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()

    def _start_create_iso(self) -> None:
        if self.busy or not self._check_before_run(for_burn=False):
            return
        if self.mode_var.get() == MODE_AUDIO_CD:
            messagebox.showinfo("Không hỗ trợ ISO", "Audio CD chuẩn (CD-DA) không dùng ISO9660. Hãy ghi trực tiếp ra đĩa CD-R.")
            return
        iso_file = filedialog.asksaveasfilename(
            title="Lưu file ISO",
            defaultextension=".iso",
            initialfile=f"{self.volume_label_var.get().strip() or 'MAZDA2_MEDIA'}.iso",
            filetypes=[("ISO image", "*.iso")],
        )
        if not iso_file:
            return
        self._set_busy(True)

        def worker() -> None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="mazda2_iso_"))
            try:
                self._log(f"=== Bắt đầu tạo ISO: {iso_file} ===")
                prepare_media_for_mode(
                    self.items,
                    tmp_dir,
                    mode=self.mode_var.get(),
                    bitrate_kbps=int(self.bitrate_var.get()),
                    normalize=self.normalize_var.get(),
                    ascii_filenames=self.ascii_var.get(),
                    prefix_track_number=self.prefix_var.get(),
                    video_res_label=self.video_res_var.get(),
                    keep_mp4_original=self.keep_mp4_var.get(),
                    keep_mp3_original=self.keep_mp3_var.get(),
                    auto_sort_mzd=self.auto_sort_mzd_var.get(),
                    extra_folders=self.custom_folders if self.auto_sort_mzd_var.get() else [f for f in self.custom_folders if f not in ("Movies", "Music")],
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (
                        self._set_progress(cur, tot),
                        self._set_stage(f"Bước 1/2 — {msg}"),
                        self._set_status(msg),
                    ),
                    cancel_event=self.cancel_event,
                )
                create_data_iso_imapi2(
                    tmp_dir,
                    Path(iso_file),
                    self.volume_label_var.get(),
                    log_cb=self._log,
                    progress_cb=lambda pct, msg: (
                        self._set_progress(pct, 100),
                        self._set_stage(f"Bước 2/2 — {msg}"),
                        self._set_status(msg),
                    ),
                    cancel_event=self.cancel_event,
                )
                self._set_progress(100, 100)
                self._set_stage("Hoàn tất tạo file ISO!")
                self.root.after(0, lambda: messagebox.showinfo("Hoàn tất", f"Đã tạo file ISO thành công:\n{iso_file}"))
            except Exception as exc:
                self._set_stage("Tạo ISO thất bại.")
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi", str(exc)))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()

    def _start_burn_disc(self) -> None:
        if self.busy or not self._check_before_run(for_burn=True):
            return
        if not self.drives:
            messagebox.showerror(
                "Không có ổ ghi đĩa",
                "Không tìm thấy ổ ghi CD/DVD trên máy tính.\nHãy cắm ổ ghi USB rời hoặc dùng nút 'Tạo file .ISO'.",
            )
            return
        drive = self.drives[max(0, self.drive_combo.current())]
        if drive.is_virtual_hint:
            if not messagebox.askyesno(
                "Cảnh báo ổ đĩa ảo/USB Token",
                f"Ổ '{drive.display_name}' là ổ đĩa ảo/USB token. Vẫn tiếp tục?",
            ):
                return

        if self.current_media is None:
            if not messagebox.askyesno(
                "Chưa kiểm tra đĩa",
                "Bạn chưa bấm 'Kiểm tra đĩa trong ổ' để xác nhận đĩa còn trống và tốc độ ghi.\n\nVẫn muốn tiếp tục?",
            ):
                return
        elif not self.current_media.is_writable:
            messagebox.showerror(
                "Đĩa không thể ghi!",
                f"Đĩa trong ổ {drive.letter} KHÔNG THỂ GHI ĐƯỢC:\n"
                f"Loại: {self.current_media.media_type_name}\n"
                f"Trống: {format_size(self.current_media.free_bytes)}\n\n"
                "Hãy thay đĩa CD-R / DVD-R trắng khác rồi bấm 'Kiểm tra đĩa trong ổ'!",
            )
            return

        speed_label = self.speed_var.get()
        speed_sectors = self.speed_map.get(speed_label, 0)

        confirm = messagebox.askyesno(
            "Xác nhận ghi đĩa",
            f"Ổ ghi: {drive.display_name}\n"
            f"Chế độ: {MODE_LABELS[self.mode_var.get()]}\n"
            f"Số file: {len(self.items)}\n"
            f"Tốc độ ghi: {speed_label}\n"
            f"Xác minh sau ghi: {'Có' if self.verify_var.get() else 'Không'} | "
            f"Đóng đĩa: {'Có' if self.finalize_var.get() else 'Không'}\n\n"
            "Bắt đầu chuyển đổi và ghi đĩa ngay?",
        )
        if not confirm:
            return

        self._set_busy(True)

        def worker() -> None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="mazda2_burn_"))
            try:
                self._log(f"=== BẮT ĐẦU QUY TRÌNH GHI ĐĨA TRÊN {drive.display_name} ===")
                prepared = prepare_media_for_mode(
                    self.items,
                    tmp_dir,
                    mode=self.mode_var.get(),
                    bitrate_kbps=int(self.bitrate_var.get()),
                    normalize=self.normalize_var.get(),
                    ascii_filenames=self.ascii_var.get(),
                    prefix_track_number=self.prefix_var.get(),
                    video_res_label=self.video_res_var.get(),
                    keep_mp4_original=self.keep_mp4_var.get(),
                    keep_mp3_original=self.keep_mp3_var.get(),
                    auto_sort_mzd=self.auto_sort_mzd_var.get(),
                    extra_folders=self.custom_folders if self.auto_sort_mzd_var.get() else [f for f in self.custom_folders if f not in ("Movies", "Music")],
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (
                        self._set_progress(cur, tot),
                        self._set_stage(f"Bước 1/2 — Chuyển đổi media: {msg}"),
                        self._set_status(msg),
                    ),
                    cancel_event=self.cancel_event,
                )
                if self.cancel_event.is_set():
                    raise RuntimeError("Đã hủy trước khi ghi đĩa (đĩa chưa bị đụng đến!).")

                self._set_progress(0, 100)
                if self.mode_var.get() == MODE_AUDIO_CD:
                    burn_audio_cd_imapi2(
                        drive.index,
                        prepared,
                        write_speed_sectors=speed_sectors or None,
                        eject=self.eject_var.get(),
                        log_cb=self._log,
                        progress_cb=lambda pct, msg: (
                            self._set_progress(pct, 100),
                            self._set_stage(f"Bước 2/2 — {msg}"),
                            self._set_status(msg),
                        ),
                        cancel_event=self.cancel_event,
                    )
                else:
                    burn_data_disc_imapi2(
                        drive.index,
                        tmp_dir,
                        volume_label=self.volume_label_var.get(),
                        write_speed_sectors=speed_sectors or None,
                        finalize=self.finalize_var.get(),
                        verify=self.verify_var.get(),
                        eject=self.eject_var.get(),
                        log_cb=self._log,
                        progress_cb=lambda pct, msg: (
                            self._set_progress(pct, 100),
                            self._set_stage(f"Bước 2/2 — {msg}"),
                            self._set_status(msg),
                        ),
                        cancel_event=self.cancel_event,
                    )
                self._set_progress(100, 100)
                self._set_stage("HOÀN TẤT GHI ĐĨA!")
                self.root.after(0, lambda: messagebox.showinfo("Thành công", "Đã ghi đĩa thành công! Kiểm tra nhật ký để xem chi tiết."))
            except Exception as exc:
                self._set_stage("Ghi đĩa gặp lỗi — xem nhật ký bên dưới.")
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi ghi đĩa", str(exc)))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()


def main() -> None:
    root = tk.Tk()
    Mazda2DiscBurnerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
