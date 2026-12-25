from __future__ import annotations

import os
import shutil
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import List

from burner_imapi import (
    OpticalDrive,
    burn_audio_cd_imapi2,
    burn_data_disc_imapi2,
    create_data_iso_imapi2,
    list_optical_drives,
)
from env_check import check_all_components, install_ffmpeg_winget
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
    estimate_item_bytes,
    format_duration,
    format_size,
    prepare_media_for_mode,
    probe_media,
)


class Mazda2DiscBurnerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Mazda 2 (2015) Disc Burner — MP3 & MP4 (Mazda Connect Mod)")
        self.root.geometry("1020x740")
        self.root.minsize(900, 650)

        self.items: List[MediaItem] = []
        self.drives: List[OpticalDrive] = []
        self.busy = False

        self.mode_var = tk.StringVar(value=MODE_MZD_MOD)
        self.bitrate_var = tk.IntVar(value=192)
        self.video_res_var = tk.StringVar(value=list(VIDEO_RES_OPTIONS.keys())[0])
        self.keep_mp4_var = tk.BooleanVar(value=False)
        self.normalize_var = tk.BooleanVar(value=True)
        self.ascii_var = tk.BooleanVar(value=True)
        self.prefix_var = tk.BooleanVar(value=True)
        self.volume_label_var = tk.StringVar(value="MAZDA2_MEDIA")
        self.drive_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Sẵn sàng. Hãy thêm file MP3/MP4 vào danh sách.")
        self.capacity_text_var = tk.StringVar(value="0 file | 00:00 | 0 MB / 700 MB")

        self._setup_style()
        self._build_ui()
        self._refresh_drives()
        self._update_capacity()

        if not check_ffmpeg_available():
            self._log("Cảnh báo: Chưa tìm thấy FFmpeg. Bấm nút 'Kiểm tra / Cài đặt' ở góc trên phải để tự động cài đặt.")
            self.root.after(450, self._prompt_missing_components)

    def _setup_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Header.TLabel", font=("Segoe UI", 14, "bold"), foreground="#0f172a")
        style.configure("Sub.TLabel", font=("Segoe UI", 9), foreground="#475569")
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"), padding=6)

    def _build_ui(self) -> None:
        # Header
        header = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        header.pack(fill="x")
        header_left = ttk.Frame(header)
        header_left.pack(side="left", fill="x", expand=True)
        ttk.Label(header_left, text="Mazda 2 (2015) Disc Burner — MZD Connect Mod Edition", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            header_left,
            text="Tối ưu & ghi MP3 + video MP4 cho Mazda Connect đã mod (Video Player) — Hỗ trợ CD-R/RW, DVD-R/RW, file .ISO và xuất USB",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        header_right = ttk.Frame(header)
        header_right.pack(side="right", anchor="ne", pady=(2, 0))
        ttk.Button(
            header_right,
            text="Kiểm tra / Cài đặt",
            command=self._open_env_dialog,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            header_right,
            text="Hướng dẫn sử dụng",
            command=self._open_guide_dialog,
        ).pack(side="left")

        # Tip banner
        tip_frame = tk.Frame(self.root, bg="#ecfdf5", bd=1, relief="solid", highlightbackground="#10b981")
        tip_frame.pack(fill="x", padx=12, pady=(4, 6))
        tip_msg = (
            "Chế độ Mazda Connect đã mod: Tự động giữ nguyên nhạc MP3 (chuẩn hóa 44.1kHz CBR) và tối ưu video MP4 "
            "sang H.264 Main L3.1 + yuv420p + AAC + faststart (khuyến nghị 800×480 đúng độ phân giải màn hình 7\" MZD Connect). "
            "Lưu ý phần cứng: ổ zin Mazda 2 chỉ đọc CD (tối đa ~700MB); nếu ghi file lớn hơn hoặc đã độ ổ DVD thì chọn DVD-R (~4.37GB) "
            "hoặc bấm 'Xuất thư mục chuẩn Mazda' để chép vào USB."
        )
        tk.Label(
            tip_frame,
            text=tip_msg,
            bg="#ecfdf5",
            fg="#065f46",
            font=("Segoe UI", 9),
            justify="left",
            wraplength=960,
            padx=10,
            pady=6,
        ).pack(anchor="w")

        # Mode & options card
        opts = ttk.LabelFrame(self.root, text="1. Chế độ đĩa & Tùy chọn tối ưu Mazda Connect", padding=10)
        opts.pack(fill="x", padx=12, pady=4)

        row1 = ttk.Frame(opts)
        row1.pack(fill="x", pady=(0, 6))
        ttk.Label(row1, text="Chế độ:").pack(side="left")
        mode_combo = ttk.Combobox(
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
        mode_combo.current(0)
        mode_combo.pack(side="left", padx=(8, 16))
        mode_combo.bind("<<ComboboxSelected>>", self._on_mode_change)
        self.mode_combo = mode_combo

        ttk.Label(row1, text="Bitrate MP3:").pack(side="left")
        self.bitrate_combo = ttk.Combobox(
            row1,
            values=["128", "192", "256", "320"],
            state="readonly",
            width=5,
            textvariable=self.bitrate_var,
        )
        self.bitrate_combo.pack(side="left", padx=(6, 4))
        self.bitrate_combo.bind("<<ComboboxSelected>>", lambda e: self._update_capacity())
        ttk.Label(row1, text="kbps").pack(side="left")

        ttk.Label(row1, text="Nhãn đĩa:").pack(side="left", padx=(16, 4))
        ttk.Entry(row1, textvariable=self.volume_label_var, width=15).pack(side="left")

        row2 = ttk.Frame(opts)
        row2.pack(fill="x", pady=(0, 6))
        ttk.Label(row2, text="Độ phân giải MP4:").pack(side="left")
        self.video_res_combo = ttk.Combobox(
            row2,
            textvariable=self.video_res_var,
            values=list(VIDEO_RES_OPTIONS.keys()),
            state="readonly",
            width=26,
        )
        self.video_res_combo.pack(side="left", padx=(8, 18))
        self.video_res_combo.bind("<<ComboboxSelected>>", lambda e: self._on_video_opt_change())

        self.chk_keep_mp4 = ttk.Checkbutton(
            row2,
            text="Giữ nguyên file .MP4 gốc (không nén lại — chạy nhanh hơn)",
            variable=self.keep_mp4_var,
            command=self._on_video_opt_change,
        )
        self.chk_keep_mp4.pack(side="left")

        row3 = ttk.Frame(opts)
        row3.pack(fill="x")
        ttk.Checkbutton(
            row3,
            text="Cân bằng âm lượng (loudnorm)",
            variable=self.normalize_var,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            row3,
            text="Bỏ dấu tiếng Việt ở tên file (chống lỗi font đầu xe)",
            variable=self.ascii_var,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            row3,
            text="Đánh số thứ tự (01 -, 02 -)",
            variable=self.prefix_var,
        ).pack(side="left")

        # File list section
        files_frame = ttk.LabelFrame(self.root, text="2. Danh sách bài hát & video media", padding=8)
        files_frame.pack(fill="both", expand=True, padx=12, pady=4)

        toolbar = ttk.Frame(files_frame)
        toolbar.pack(fill="x", pady=(0, 6))
        ttk.Button(toolbar, text="+ Thêm file MP3/MP4", command=self._add_files).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="+ Thêm thư mục", command=self._add_folder).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Lên", width=6, command=lambda: self._move_item(-1)).pack(side="left", padx=(12, 2))
        ttk.Button(toolbar, text="Xuống", width=6, command=lambda: self._move_item(1)).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Xóa chọn", command=self._remove_selected).pack(side="left", padx=(12, 4))
        ttk.Button(toolbar, text="Xóa hết", command=self._clear_all).pack(side="left", padx=4)

        tree_container = ttk.Frame(files_frame)
        tree_container.pack(fill="both", expand=True)

        cols = ("idx", "name", "type", "duration", "est_size")
        self.tree = ttk.Treeview(tree_container, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("idx", text="#")
        self.tree.heading("name", text="Tên file / Bài hát / Video")
        self.tree.heading("type", text="Loại / Codec")
        self.tree.heading("duration", text="Thời lượng")
        self.tree.heading("est_size", text="Dung lượng ước tính")

        self.tree.column("idx", width=40, anchor="center", stretch=False)
        self.tree.column("name", width=500, anchor="w")
        self.tree.column("type", width=135, anchor="center", stretch=False)
        self.tree.column("duration", width=95, anchor="center", stretch=False)
        self.tree.column("est_size", width=140, anchor="e", stretch=False)

        vsb = ttk.Scrollbar(tree_container, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        # Capacity bar
        cap_row = ttk.Frame(files_frame)
        cap_row.pack(fill="x", pady=(6, 0))
        self.cap_progress = ttk.Progressbar(cap_row, orient="horizontal", mode="determinate", maximum=100)
        self.cap_progress.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ttk.Label(cap_row, textvariable=self.capacity_text_var, font=("Segoe UI", 9, "bold")).pack(side="right")

        # Drive & action section
        action_frame = ttk.LabelFrame(self.root, text="3. Ổ ghi đĩa & Thực thi", padding=10)
        action_frame.pack(fill="x", padx=12, pady=4)

        drow = ttk.Frame(action_frame)
        drow.pack(fill="x", pady=(0, 8))
        ttk.Label(drow, text="Ổ ghi quang:").pack(side="left")
        self.drive_combo = ttk.Combobox(drow, textvariable=self.drive_var, state="readonly", width=48)
        self.drive_combo.pack(side="left", padx=(8, 6))
        ttk.Button(drow, text="Quét lại ổ đĩa", command=self._refresh_drives).pack(side="left")

        brow = ttk.Frame(action_frame)
        brow.pack(fill="x")
        self.btn_stage = ttk.Button(
            brow,
            text="Xuất thư mục chuẩn Mazda (USB/Chép tay)",
            command=self._start_export_folder,
        )
        self.btn_stage.pack(side="left", padx=(0, 8))

        self.btn_iso = ttk.Button(
            brow,
            text="Tạo file .ISO",
            command=self._start_create_iso,
        )
        self.btn_iso.pack(side="left", padx=(0, 8))

        self.btn_burn = ttk.Button(
            brow,
            text="Ghi trực tiếp ra đĩa CD/DVD",
            style="Primary.TButton",
            command=self._start_burn_disc,
        )
        self.btn_burn.pack(side="right")

        # Log area
        log_frame = ttk.LabelFrame(self.root, text="Nhật ký tiến trình", padding=6)
        log_frame.pack(fill="x", padx=12, pady=(2, 10))

        self.job_progress = ttk.Progressbar(log_frame, orient="horizontal", mode="determinate", maximum=100)
        self.job_progress.pack(fill="x", pady=(0, 4))

        self.log_text = tk.Text(log_frame, height=6, font=("Consolas", 9), state="disabled", bg="#f8fafc")
        self.log_text.pack(fill="x")

        ttk.Label(self.root, textvariable=self.status_var, relief="sunken", anchor="w", padding=(8, 2)).pack(
            fill="x", side="bottom"
        )

    def _log(self, message: str) -> None:
        def append() -> None:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", message + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.root.after(0, append)

    def _set_status(self, message: str) -> None:
        self.root.after(0, lambda: self.status_var.set(message))

    def _set_progress(self, value: int, maximum: int = 100) -> None:
        pct = int((value / maximum) * 100) if maximum > 0 else 0
        self.root.after(0, lambda: self.job_progress.configure(value=pct))

    def _set_busy(self, is_busy: bool) -> None:
        self.busy = is_busy
        state = "disabled" if is_busy else "normal"
        def apply() -> None:
            self.btn_stage.configure(state=state)
            if self.mode_var.get() != MODE_AUDIO_CD:
                self.btn_iso.configure(state=state)
            self.btn_burn.configure(state=state)
        self.root.after(0, apply)

    def _on_video_opt_change(self) -> None:
        self._refresh_tree()
        self._update_capacity()

    def _on_mode_change(self, _event=None) -> None:
        label = self.mode_combo.get()
        for key, val in MODE_LABELS.items():
            if val == label:
                self.mode_var.set(key)
                break
        mode = self.mode_var.get()
        if mode == MODE_AUDIO_CD:
            self.bitrate_combo.configure(state="disabled")
            self.video_res_combo.configure(state="disabled")
            self.chk_keep_mp4.configure(state="disabled")
            self.btn_iso.configure(state="disabled")
        elif mode == MODE_MZD_MOD:
            self.bitrate_combo.configure(state="readonly")
            self.video_res_combo.configure(state="readonly")
            self.chk_keep_mp4.configure(state="normal")
            if not self.busy:
                self.btn_iso.configure(state="normal")
        elif mode == MODE_MP3_CD:
            self.bitrate_combo.configure(state="readonly")
            self.video_res_combo.configure(state="disabled")
            self.chk_keep_mp4.configure(state="disabled")
            if not self.busy:
                self.btn_iso.configure(state="normal")
        else:
            self.bitrate_combo.configure(state="disabled")
            self.video_res_combo.configure(state="disabled")
            self.chk_keep_mp4.configure(state="disabled")
            if not self.busy:
                self.btn_iso.configure(state="normal")
        self._refresh_tree()
        self._update_capacity()

    def _prompt_missing_components(self) -> None:
        ans = messagebox.askyesno(
            "Phát hiện thiếu thành phần",
            "Máy tính chưa cài đặt FFmpeg / FFprobe (cần thiết để chuyển đổi MP3 và tối ưu video MP4 cho Mazda Connect).\n\n"
            "Bạn có muốn mở trình Kiểm tra & Tự động cài đặt ngay bây giờ không?",
        )
        if ans:
            self._open_env_dialog(auto_start_if_missing=True)

    def _open_env_dialog(self, auto_start_if_missing: bool = False) -> None:
        win = tk.Toplevel(self.root)
        win.title("Kiểm tra & Tự động cài đặt thành phần")
        win.geometry("680x440")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(
            win,
            text="Trạng thái các thành phần trên máy tính",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 4))

        tree = ttk.Treeview(win, columns=("name", "status", "detail"), show="headings", height=5)
        tree.heading("name", text="Thành phần")
        tree.heading("status", text="Trạng thái")
        tree.heading("detail", text="Chi tiết")
        tree.column("name", width=250, anchor="w")
        tree.column("status", width=105, anchor="center", stretch=False)
        tree.column("detail", width=290, anchor="w")
        tree.pack(fill="x", padx=12, pady=4)

        log_box = tk.Text(win, height=11, font=("Consolas", 9), state="disabled", bg="#f8fafc")
        log_box.pack(fill="both", expand=True, padx=12, pady=(6, 6))

        def dlog(msg: str) -> None:
            def _a() -> None:
                log_box.configure(state="normal")
                log_box.insert("end", msg + "\n")
                log_box.see("end")
                log_box.configure(state="disabled")
            win.after(0, _a)

        btn_row = ttk.Frame(win)
        btn_row.pack(fill="x", padx=12, pady=(0, 12))

        btn_install = ttk.Button(btn_row, text="Tự động cài thành phần còn thiếu", style="Primary.TButton")
        btn_recheck = ttk.Button(btn_row, text="Kiểm tra lại")
        btn_close = ttk.Button(btn_row, text="Đóng", command=win.destroy)
        btn_install.pack(side="left", padx=(0, 8))
        btn_recheck.pack(side="left")
        btn_close.pack(side="right")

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
                dlog("Phát hiện thiếu FFmpeg/FFprobe. Bấm 'Tự động cài thành phần còn thiếu' để cài qua WinGet.")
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
                        messagebox.showinfo("Hoàn tất", "Đã cài đặt FFmpeg/FFprobe thành công! Bạn có thể sử dụng ngay.", parent=win)
                win.after(0, finish)

            threading.Thread(target=worker, daemon=True).start()

        btn_install.configure(command=do_install)
        btn_recheck.configure(command=refresh)
        refresh()
        if auto_start_if_missing and state_holder["missing_ffmpeg"]:
            win.after(300, do_install)

    def _open_guide_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Hướng dẫn sử dụng — Mazda 2 (2015) Disc Burner")
        win.geometry("760x560")
        win.transient(self.root)

        guide = tk.Text(win, wrap="word", font=("Segoe UI", 10), padx=14, pady=12, bg="#ffffff")
        vsb = ttk.Scrollbar(win, orient="vertical", command=guide.yview)
        guide.configure(yscrollcommand=vsb.set)
        guide.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        content = (
            "HƯỚNG DẪN SỬ DỤNG NHANH\n"
            "============================================================\n\n"
            "1. CÁC CHẾ ĐỘ ĐĨA / MEDIA\n"
            "• CD/DVD/USB MP3 + MP4 (Mazda Connect đã mod) [Mặc định]:\n"
            "  - Video (.mp4, .mkv, .avi, .mov...) được tối ưu về H.264 Main L3.1 + yuv420p + AAC 44.1kHz + faststart.\n"
            "  - Nên chọn độ phân giải 800x480 (đúng màn hình 7\" MZD Connect) để chạy mượt, không giật hình.\n"
            "  - Nhạc (.mp3, .flac, .m4a, .wav...) chuyển về MP3 CBR 44.1kHz Stereo kèm ID3v2.3.\n"
            "  - Tích chọn 'Giữ nguyên file .MP4 gốc' nếu video đã chuẩn sẵn để xuất nhanh hơn.\n\n"
            "• Đĩa CD nhạc MP3:\n"
            "  - Chuyển toàn bộ file (kể cả video MP4) thành nhạc MP3 chuẩn đầu CD xe.\n\n"
            "• Đĩa Audio CD chuẩn (CD-DA, tối đa 80 phút):\n"
            "  - Ghi theo chuẩn Track-At-Once bằng Windows IMAPI2, mọi đầu CD ô tô đều đọc được.\n\n"
            "• Đĩa Data CD/DVD (giữ nguyên file gốc):\n"
            "  - Sao chép nguyên trạng file không chuyển đổi.\n\n"
            "2. LƯU Ý PHẦN CỨNG XE MAZDA 2 (2015)\n"
            "• Ổ đĩa zin theo xe chỉ đọc được CD-R / CD-RW (~700 MB).\n"
            "• Nếu muốn chứa nhiều video MP4 dung lượng lớn:\n"
            "  - Cách 1 (khuyên dùng cho MZD Connect đã mod): Bấm 'Xuất thư mục chuẩn Mazda (USB/Chép tay)' rồi chép vào USB FAT32 cắm vào xe.\n"
            "  - Cách 2: Nếu xe đã nâng cấp đầu DVD, chọn đĩa trắng DVD-R (~4.37 GB) rồi bấm 'Ghi trực tiếp ra đĩa CD/DVD'.\n\n"
            "3. KHI MÁY TÍNH CHƯA CÓ Ổ GHI ĐĨA HOẶC CHƯA CÓ FFMPEG\n"
            "• Bấm 'Kiểm tra / Cài đặt' ở góc trên phải để app tự kiểm tra và tự động cài FFmpeg/FFprobe qua WinGet.\n"
            "• Nếu máy không có ổ ghi CD/DVD vật lý, hãy dùng nút 'Tạo file .ISO' rồi mang sang máy có ổ ghi (nhấp chuột phải file .ISO -> Burn disc image).\n\n"
            "4. MẸO ĐỂ ĐẦU XE HIỂN THỊ ĐẸP & ỔN ĐỊNH\n"
            "• Nên bật 'Cân bằng âm lượng (loudnorm)' để các bài hát to/nhỏ đồng đều khi lái xe.\n"
            "• Nên bật 'Bỏ dấu tiếng Việt ở tên file' để tránh lỗi ký tự lạ trên đầu đĩa.\n"
            "• Nên bật 'Đánh số thứ tự (01 -, 02 -)' để giữ đúng thứ tự phát nhạc/video.\n"
        )
        guide.insert("1.0", content)
        guide.configure(state="disabled")

    def _refresh_drives(self) -> None:
        self.drives = list_optical_drives()
        if not self.drives:
            self.drive_combo["values"] = ["(Không tìm thấy ổ ghi CD/DVD)"]
            self.drive_combo.current(0)
            self._log("Cảnh báo: Chưa phát hiện ổ ghi đĩa quang. Bạn vẫn có thể xuất thư mục (USB) hoặc tạo file .ISO.")
            return
        names = [d.display_name for d in self.drives]
        self.drive_combo["values"] = names
        self.drive_combo.current(0)
        self._log(f"Tìm thấy {len(self.drives)} ổ đĩa quang: " + ", ".join(names))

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
        self._set_status(f"Đang đọc thông tin {len(paths)} file...")
        existing = {i.path for i in self.items}

        def worker() -> None:
            added = 0
            for p in paths:
                if p in existing:
                    continue
                item = probe_media(p)
                self.items.append(item)
                added += 1
            self.root.after(0, lambda: self._after_ingest(added))

        threading.Thread(target=worker, daemon=True).start()

    def _after_ingest(self, added: int) -> None:
        self._refresh_tree()
        self._update_capacity()
        self._set_status(f"Đã thêm {added} file. Tổng: {len(self.items)} file.")

    def _refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        mode = self.mode_var.get()
        br = int(self.bitrate_var.get())
        vres = self.video_res_var.get()
        keep_mp4 = self.keep_mp4_var.get()
        for idx, item in enumerate(self.items, start=1):
            kind = f"VIDEO ({item.ext})" if item.has_video else f"AUDIO ({item.codec or item.ext})"
            est = estimate_item_bytes(item, mode, br, vres, keep_mp4)
            label = f"{item.title} — {item.artist}" if item.artist else item.title
            self.tree.insert(
                "",
                "end",
                iid=str(idx - 1),
                values=(idx, label, kind, format_duration(item.duration_sec), format_size(est)),
            )

    def _update_capacity(self) -> None:
        mode = self.mode_var.get()
        br = int(self.bitrate_var.get())
        vres = self.video_res_var.get()
        keep_mp4 = self.keep_mp4_var.get()
        total_sec = sum(i.duration_sec for i in self.items)
        total_bytes = sum(estimate_item_bytes(i, mode, br, vres, keep_mp4) for i in self.items)

        if mode == MODE_AUDIO_CD:
            pct = min(100.0, (total_sec / CD_AUDIO_MAX_SECONDS) * 100.0)
            self.cap_progress.configure(value=pct)
            self.capacity_text_var.set(
                f"{len(self.items)} bài | {format_duration(total_sec)} / 80:00 | {format_size(total_bytes)}"
            )
        elif mode == MODE_MP3_CD:
            pct = min(100.0, (total_bytes / CD_DATA_MAX_BYTES) * 100.0)
            self.cap_progress.configure(value=pct)
            self.capacity_text_var.set(
                f"{len(self.items)} bài | {format_duration(total_sec)} | {format_size(total_bytes)} / 700 MB (CD)"
            )
        else:
            limit = DVD_DATA_MAX_BYTES if total_bytes > CD_DATA_MAX_BYTES else CD_DATA_MAX_BYTES
            label = "4.37 GB (DVD)" if limit == DVD_DATA_MAX_BYTES else "700 MB (CD)"
            pct = min(100.0, (total_bytes / limit) * 100.0)
            self.cap_progress.configure(value=pct)
            self.capacity_text_var.set(
                f"{len(self.items)} file | {format_duration(total_sec)} | {format_size(total_bytes)} / {label}"
            )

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

    def _remove_selected(self) -> None:
        sel = sorted((int(x) for x in self.tree.selection()), reverse=True)
        for idx in sel:
            del self.items[idx]
        self._refresh_tree()
        self._update_capacity()

    def _clear_all(self) -> None:
        self.items.clear()
        self._refresh_tree()
        self._update_capacity()

    def _check_before_run(self) -> bool:
        if not self.items:
            messagebox.showwarning("Thiếu dữ liệu", "Vui lòng thêm ít nhất 1 file nhạc/video trước.")
            return False
        mode = self.mode_var.get()
        if mode != MODE_DATA_DISC and not check_ffmpeg_available():
            messagebox.showerror(
                "Thiếu FFmpeg",
                "Không tìm thấy ffmpeg.exe trên máy.\n\n"
                "Cài nhanh bằng lệnh PowerShell:\nwinget install Gyan.FFmpeg\n\n"
                "Hoặc đặt ffmpeg.exe + ffprobe.exe cùng thư mục với app.",
            )
            return False
        br = int(self.bitrate_var.get())
        vres = self.video_res_var.get()
        keep_mp4 = self.keep_mp4_var.get()
        total_sec = sum(i.duration_sec for i in self.items)
        total_bytes = sum(estimate_item_bytes(i, mode, br, vres, keep_mp4) for i in self.items)
        if mode == MODE_AUDIO_CD and total_sec > CD_AUDIO_MAX_SECONDS:
            return messagebox.askyesno(
                "Vượt quá 80 phút",
                f"Tổng thời lượng Audio CD là {format_duration(total_sec)} (> 80 phút). Vẫn tiếp tục?",
            )
        if mode == MODE_MP3_CD and total_bytes > CD_DATA_MAX_BYTES:
            return messagebox.askyesno(
                "Vượt quá 700 MB",
                f"Dung lượng ước tính là {format_size(total_bytes)} (> 700 MB CD-R). Vẫn tiếp tục?",
            )
        return True

    def _start_export_folder(self) -> None:
        if self.busy or not self._check_before_run():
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
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (self._set_progress(cur, tot), self._set_status(msg)),
                )
                self._log("=== XUẤT THƯ MỤC HOÀN TẤT ===")
                self.root.after(0, lambda: messagebox.showinfo("Hoàn tất", f"Đã xuất {len(self.items)} file vào:\n{out_dir}"))
            except Exception as exc:
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi", str(exc)))
            finally:
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()

    def _start_create_iso(self) -> None:
        if self.busy or not self._check_before_run():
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
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (self._set_progress(cur, tot), self._set_status(msg)),
                )
                self._set_status("Đang tạo file ISO9660+Joliet bằng IMAPI2...")
                create_data_iso_imapi2(tmp_dir, Path(iso_file), self.volume_label_var.get(), log_cb=self._log)
                self._set_progress(100, 100)
                self.root.after(0, lambda: messagebox.showinfo("Hoàn tất", f"Đã tạo file ISO thành công:\n{iso_file}"))
            except Exception as exc:
                self._log(f"LỖI: {exc}")
                self.root.after(0, lambda: messagebox.showerror("Lỗi", str(exc)))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                self._set_busy(False)
                self._set_status("Sẵn sàng.")

        threading.Thread(target=worker, daemon=True).start()

    def _start_burn_disc(self) -> None:
        if self.busy or not self._check_before_run():
            return
        if not self.drives:
            messagebox.showerror(
                "Không có ổ ghi đĩa",
                "Không tìm thấy ổ ghi CD/DVD trên máy tính.\n\nBạn có thể cắm ổ ghi USB rời hoặc dùng nút 'Tạo file .ISO' / 'Xuất thư mục chuẩn Mazda'.",
            )
            return
        sel_idx = max(0, self.drive_combo.current())
        drive = self.drives[sel_idx]
        if drive.is_virtual_hint:
            proceed = messagebox.askyesno(
                "Cảnh báo ổ đĩa ảo/USB Token",
                f"Ổ '{drive.display_name}' có vẻ là ổ đĩa ảo hoặc USB token (không ghi đĩa thật được).\n\nBạn có chắc vẫn muốn thử ghi không?",
            )
            if not proceed:
                return

        confirm = messagebox.askyesno(
            "Xác nhận ghi đĩa",
            f"Ổ ghi: {drive.display_name}\n"
            f"Chế độ: {MODE_LABELS[self.mode_var.get()]}\n"
            f"Số file: {len(self.items)}\n\n"
            "Hãy chắc chắn bạn đã cho đĩa trắng (CD-R/CD-RW hoặc DVD-R) vào ổ. Bắt đầu ghi ngay?",
        )
        if not confirm:
            return

        self._set_busy(True)

        def worker() -> None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="mazda2_burn_"))
            try:
                self._log(f"=== Bắt đầu chuẩn bị & ghi đĩa trên {drive.display_name} ===")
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
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (self._set_progress(cur, tot), self._set_status(msg)),
                )
                self._set_status("Đang ghi đĩa qua Windows IMAPI2... Vui lòng không tắt máy hoặc rút ổ.")
                if self.mode_var.get() == MODE_AUDIO_CD:
                    burn_audio_cd_imapi2(drive.index, prepared, log_cb=self._log)
                else:
                    burn_data_disc_imapi2(
                        drive.index,
                        tmp_dir,
                        volume_label=self.volume_label_var.get(),
                        finalize=True,
                        log_cb=self._log,
                    )
                self._set_progress(100, 100)
                self.root.after(0, lambda: messagebox.showinfo("Thành công", "Đã ghi đĩa xong và tự động mở khay đĩa!"))
            except Exception as exc:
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
