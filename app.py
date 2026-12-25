from __future__ import annotations

import datetime
import os
import shutil
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import List, Optional

from burner_imapi import (
    MediaInfo,
    OpticalDrive,
    burn_audio_cd_imapi2,
    burn_data_disc_imapi2,
    create_data_iso_imapi2,
    inspect_media,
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

# Physical safety margins (ISO9660 + Joliet overhead + rounding)
DVD_SAFE_BYTES = int(4.25 * 1024 ** 3)
CD_SAFE_BYTES = 685 * 1024 * 1024


class Mazda2DiscBurnerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Mazda 2 (2015) Disc Burner — MP3 & MP4 (Mazda Connect Mod)")
        self.root.geometry("1080x820")
        self.root.minsize(920, 720)

        self.items: List[MediaItem] = []
        self.drives: List[OpticalDrive] = []
        self.current_media: Optional[MediaInfo] = None
        self.speed_map: dict[str, int] = {"Tự động (Ổ đĩa quyết định)": 0}
        self.busy = False
        self.cancel_event = threading.Event()
        self.log_lines: List[str] = []

        self.mode_var = tk.StringVar(value=MODE_MZD_MOD)
        self.bitrate_var = tk.IntVar(value=192)
        self.video_res_var = tk.StringVar(value=list(VIDEO_RES_OPTIONS.keys())[0])
        self.keep_mp4_var = tk.BooleanVar(value=False)
        self.normalize_var = tk.BooleanVar(value=True)
        self.ascii_var = tk.BooleanVar(value=True)
        self.prefix_var = tk.BooleanVar(value=True)
        self.volume_label_var = tk.StringVar(value="MAZDA2_MEDIA")

        self.drive_var = tk.StringVar(value="")
        self.speed_var = tk.StringVar(value="Tự động (Ổ đĩa quyết định)")
        self.media_status_var = tk.StringVar(value="Chưa kiểm tra đĩa trong ổ. Bấm 'Kiểm tra đĩa' trước khi ghi!")
        self.verify_var = tk.BooleanVar(value=True)
        self.finalize_var = tk.BooleanVar(value=True)
        self.eject_var = tk.BooleanVar(value=True)

        self.stage_var = tk.StringVar(value="Trạng thái: Sẵn sàng")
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
        style.configure("Header.TLabel", font=("Segoe UI", 13, "bold"), foreground="#0f172a")
        style.configure("Sub.TLabel", font=("Segoe UI", 9), foreground="#475569")
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"), padding=6)
        style.configure("Stage.TLabel", font=("Segoe UI", 9, "bold"), foreground="#1d4ed8")
        style.configure("MediaOk.TLabel", font=("Segoe UI", 9, "bold"), foreground="#047857")

    def _build_ui(self) -> None:
        # ---- TOP SECTION ----
        header = ttk.Frame(self.root, padding=(12, 8, 12, 2))
        header.pack(side="top", fill="x")

        header_left = ttk.Frame(header)
        header_left.pack(side="left", fill="x", expand=True)
        ttk.Label(header_left, text="Mazda 2 (2015) Disc Burner — MZD Connect Mod Edition", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            header_left,
            text="Tối ưu & ghi MP3 + MP4 (H.264/AAC) cho Mazda Connect đã mod — Tích hợp kiểm tra đĩa, chỉnh tốc độ ghi, xác minh & nhật ký thời gian thực",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(1, 0))

        header_right = ttk.Frame(header)
        header_right.pack(side="right", anchor="ne", pady=(2, 0))
        ttk.Button(header_right, text="Kiểm tra / Cài đặt", command=self._open_env_dialog).pack(side="left", padx=(0, 6))
        ttk.Button(header_right, text="Hướng dẫn sử dụng", command=self._open_guide_dialog).pack(side="left")

        opts = ttk.LabelFrame(self.root, text="1. Chế độ đĩa & Tùy chọn tối ưu Mazda Connect", padding=8)
        opts.pack(side="top", fill="x", padx=12, pady=3)

        row1 = ttk.Frame(opts)
        row1.pack(fill="x", pady=(0, 4))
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
        mode_combo.pack(side="left", padx=(6, 14))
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
        self.bitrate_combo.pack(side="left", padx=(4, 3))
        self.bitrate_combo.bind("<<ComboboxSelected>>", lambda e: self._update_capacity())
        ttk.Label(row1, text="kbps").pack(side="left")

        ttk.Label(row1, text="Nhãn đĩa:").pack(side="left", padx=(14, 4))
        ttk.Entry(row1, textvariable=self.volume_label_var, width=16).pack(side="left")

        row2 = ttk.Frame(opts)
        row2.pack(fill="x", pady=(0, 4))
        ttk.Label(row2, text="Độ phân giải MP4:").pack(side="left")
        self.video_res_combo = ttk.Combobox(
            row2,
            textvariable=self.video_res_var,
            values=list(VIDEO_RES_OPTIONS.keys()),
            state="readonly",
            width=25,
        )
        self.video_res_combo.pack(side="left", padx=(6, 14))
        self.video_res_combo.bind("<<ComboboxSelected>>", lambda e: self._on_video_opt_change())

        self.chk_keep_mp4 = ttk.Checkbutton(
            row2,
            text="Giữ nguyên MP4 gốc (nhanh)",
            variable=self.keep_mp4_var,
            command=self._on_video_opt_change,
        )
        self.chk_keep_mp4.pack(side="left", padx=(0, 14))

        ttk.Checkbutton(row2, text="Cân bằng âm lượng", variable=self.normalize_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(row2, text="Bỏ dấu tên file", variable=self.ascii_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(row2, text="Đánh số 01-, 02-", variable=self.prefix_var).pack(side="left")

        # ---- BOTTOM SECTIONS (packed BEFORE files_frame so ALWAYS VISIBLE!) ----
        ttk.Label(self.root, textvariable=self.status_var, relief="sunken", anchor="w", padding=(8, 2)).pack(
            side="bottom", fill="x"
        )

        # Log & Live Progress Panel — ALWAYS visible at bottom
        log_frame = ttk.LabelFrame(self.root, text="4. Tiến trình thực hiện & Nhật ký chi tiết (Real-time Log)", padding=6)
        log_frame.pack(side="bottom", fill="x", padx=12, pady=(2, 6))

        prog_header = ttk.Frame(log_frame)
        prog_header.pack(fill="x", pady=(0, 3))
        ttk.Label(prog_header, textvariable=self.stage_var, style="Stage.TLabel").pack(side="left")
        ttk.Button(prog_header, text="Lưu nhật ký (.log)", command=self._save_log).pack(side="right", padx=(4, 0))
        ttk.Button(prog_header, text="Xóa log", width=8, command=self._clear_log).pack(side="right")

        self.job_progress = ttk.Progressbar(log_frame, orient="horizontal", mode="determinate", maximum=100)
        self.job_progress.pack(fill="x", pady=(0, 4))

        log_inner = ttk.Frame(log_frame)
        log_inner.pack(fill="x")
        self.log_text = tk.Text(log_inner, height=7, font=("Consolas", 9), state="disabled", bg="#0f172a", fg="#e2e8f0")
        log_vsb = ttk.Scrollbar(log_inner, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_vsb.set)
        self.log_text.pack(side="left", fill="x", expand=True)
        log_vsb.pack(side="right", fill="y")

        # Drive, Speed, Media Info & Action Panel — ALWAYS visible
        action_frame = ttk.LabelFrame(self.root, text="3. Ổ ghi đĩa, Tốc độ ghi, Kiểm tra đĩa & Thực thi", padding=8)
        action_frame.pack(side="bottom", fill="x", padx=12, pady=3)

        drow = ttk.Frame(action_frame)
        drow.pack(fill="x", pady=(0, 4))
        ttk.Label(drow, text="Ổ ghi quang:").pack(side="left")
        self.drive_combo = ttk.Combobox(drow, textvariable=self.drive_var, state="readonly", width=36)
        self.drive_combo.pack(side="left", padx=(6, 6))
        self.drive_combo.bind("<<ComboboxSelected>>", lambda e: self._clear_media_info())
        ttk.Button(drow, text="Quét lại ổ", command=self._refresh_drives).pack(side="left", padx=(0, 4))
        self.btn_inspect = ttk.Button(drow, text="Kiểm tra đĩa trong ổ", command=self._inspect_current_disc)
        self.btn_inspect.pack(side="left", padx=(0, 12))

        ttk.Label(drow, text="Tốc độ ghi:").pack(side="left")
        self.speed_combo = ttk.Combobox(
            drow,
            textvariable=self.speed_var,
            values=list(self.speed_map.keys()),
            state="readonly",
            width=24,
        )
        self.speed_combo.pack(side="left", padx=(6, 0))

        mrow = ttk.Frame(action_frame)
        mrow.pack(fill="x", pady=(0, 6))
        self.media_status_label = ttk.Label(mrow, textvariable=self.media_status_var, style="MediaOk.TLabel")
        self.media_status_label.pack(side="left")

        ttk.Checkbutton(mrow, text="Mở khay khi xong", variable=self.eject_var).pack(side="right", padx=(10, 0))
        ttk.Checkbutton(mrow, text="Đóng đĩa (Finalize)", variable=self.finalize_var).pack(side="right", padx=(10, 0))
        ttk.Checkbutton(mrow, text="Xác minh sau ghi (Verify)", variable=self.verify_var).pack(side="right", padx=(10, 0))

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

        self.btn_cancel = ttk.Button(
            brow,
            text="Hủy / Dừng",
            state="disabled",
            command=self._request_cancel,
        )
        self.btn_cancel.pack(side="left", padx=(0, 8))

        self.btn_burn = ttk.Button(
            brow,
            text="Ghi trực tiếp ra đĩa CD/DVD",
            style="Primary.TButton",
            command=self._start_burn_disc,
        )
        self.btn_burn.pack(side="right")

        # ---- MIDDLE EXPANDABLE SECTION: File List ----
        files_frame = ttk.LabelFrame(self.root, text="2. Danh sách bài hát & video media", padding=6)
        files_frame.pack(side="top", fill="both", expand=True, padx=12, pady=3)

        toolbar = ttk.Frame(files_frame)
        toolbar.pack(fill="x", pady=(0, 4))
        ttk.Button(toolbar, text="+ Thêm file MP3/MP4", command=self._add_files).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="+ Thêm thư mục", command=self._add_folder).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Lên", width=6, command=lambda: self._move_item(-1)).pack(side="left", padx=(12, 2))
        ttk.Button(toolbar, text="Xuống", width=6, command=lambda: self._move_item(1)).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Xóa chọn", command=self._remove_selected).pack(side="left", padx=(12, 4))
        ttk.Button(toolbar, text="Xóa hết", command=self._clear_all).pack(side="left", padx=4)

        tree_container = ttk.Frame(files_frame)
        tree_container.pack(fill="both", expand=True)

        cols = ("idx", "name", "type", "duration", "est_size")
        self.tree = ttk.Treeview(tree_container, columns=cols, show="headings", selectmode="extended", height=8)
        self.tree.heading("idx", text="#")
        self.tree.heading("name", text="Tên file / Bài hát / Video")
        self.tree.heading("type", text="Loại / Codec")
        self.tree.heading("duration", text="Thời lượng")
        self.tree.heading("est_size", text="Dung lượng ước tính")

        self.tree.column("idx", width=40, anchor="center", stretch=False)
        self.tree.column("name", width=520, anchor="w")
        self.tree.column("type", width=130, anchor="center", stretch=False)
        self.tree.column("duration", width=95, anchor="center", stretch=False)
        self.tree.column("est_size", width=140, anchor="e", stretch=False)

        vsb = ttk.Scrollbar(tree_container, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        cap_row = ttk.Frame(files_frame)
        cap_row.pack(fill="x", pady=(4, 0))
        self.cap_progress = ttk.Progressbar(cap_row, orient="horizontal", mode="determinate", maximum=100)
        self.cap_progress.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.capacity_label = ttk.Label(cap_row, textvariable=self.capacity_text_var, font=("Segoe UI", 9, "bold"))
        self.capacity_label.pack(side="right")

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

        ttk.Label(win, text="Trạng thái các thành phần trên máy tính", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=12, pady=(12, 4)
        )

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
        win.title("Hướng dẫn sử dụng — Mazda 2 (2015) Disc Burner")
        win.geometry("760x560")
        win.transient(self.root)

        guide = tk.Text(win, wrap="word", font=("Segoe UI", 10), padx=14, pady=12, bg="#ffffff")
        vsb = ttk.Scrollbar(win, orient="vertical", command=guide.yview)
        guide.configure(yscrollcommand=vsb.set)
        guide.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        content = (
            "HƯỚNG DẪN GHI ĐĨA AN TOÀN (TRÁNH HỎNG ĐĨA DVD-R / CD-R)\n"
            "============================================================\n\n"
            "1. LUÔN BẤM 'KIỂM TRA ĐĨA TRONG Ổ' TRƯỚC KHI GHI\n"
            "• App sẽ đọc trực tiếp từ ổ ghi: loại đĩa (DVD-R, DVD+R, DVD-RW, CD-R...), trạng thái (TRỐNG / ĐÃ ĐÓNG), dung lượng trống thực tế và các tốc độ ghi hỗ trợ.\n"
            "• Lưu ý về đĩa DVD-R 4.7GB Data: là đĩa GHI MỘT LẦN (Write-Once). Nếu lần ghi trước bị lỗi giữa chừng hoặc đã đóng đĩa (Finalized), đĩa đó KHÔNG dùng lại được nữa.\n"
            "• Nếu lần trước bị lỗi TRƯỚC khi tia laser bắt đầu ghi, đĩa vẫn còn TRỐNG và dùng lại bình thường — hãy bấm 'Kiểm tra đĩa trong ổ' để xác nhận!\n\n"
            "2. CHỌN TỐC ĐỘ GHI & DUNG LƯỢNG AN TOÀN\n"
            "• Nên chọn tốc độ 4x (hoặc 2x) cho đĩa nghe/xem trên ô tô — ổn định, ít lỗi đọc hơn ghi tốc độ tối đa.\n"
            "• Không nên ghi sát trần dung lượng: với DVD-R 4.7GB (= 4.37 GiB thực tế), nên giữ dưới ~4.25 GB để trừ hao dung lượng ISO9660/Joliet.\n"
            "• Nên bật 'Xác minh sau ghi (Verify)' và 'Đóng đĩa (Finalize)'.\n\n"
            "3. CÁC CHẾ ĐỘ ĐĨA / MEDIA\n"
            "• CD/DVD/USB MP3 + MP4 (Mazda Connect đã mod): Video tối ưu H.264 Main L3.1 + yuv420p + AAC 44.1kHz + faststart (800x480 chuẩn màn 7\"); nhạc chuyển MP3 CBR 44.1kHz.\n"
            "• Đĩa CD nhạc MP3: chuyển toàn bộ file thành nhạc MP3 chuẩn đầu CD xe.\n"
            "• Đĩa Audio CD chuẩn (CD-DA, tối đa 80 phút): ghi Track-At-Once bằng Windows IMAPI2.\n"
            "• Đĩa Data CD/DVD: sao chép nguyên file gốc không nén lại.\n\n"
            "4. MẸO CHO MAZDA 2 (2015)\n"
            "• Ổ đĩa zin theo xe chỉ đọc CD-R/CD-RW (~700 MB). Nếu muốn xem nhiều video MP4 dung lượng lớn trên MZD Connect đã mod, cách mượt và không tốn đĩa nhất là bấm 'Xuất thư mục chuẩn Mazda (USB/Chép tay)' rồi chép vào USB FAT32!\n"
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
        # Auto-select first real (non-virtual) drive if present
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
            self.media_status_label.configure(foreground="#b91c1c")
            self._log(f"Kết quả kiểm tra {drive.letter}: KHÔNG GHI ĐƯỢC — {msg}")
            self._set_stage("Trạng thái: Sẵn sàng")
            return

        status_txt = "TRỐNG (Ghi được)" if info.is_blank else ("GHI THÊM ĐƯỢC" if info.is_writable else "ĐÃ ĐÓNG / KHÔNG GHI ĐƯỢC")
        free_str = format_size(info.free_bytes)
        tot_str = format_size(info.total_bytes)
        speeds_str = ", ".join(info.supported_speeds_x) if info.supported_speeds_x else "Mặc định"

        if info.is_writable:
            self.media_status_label.configure(foreground="#047857")
        else:
            self.media_status_label.configure(foreground="#b91c1c")

        self.media_status_var.set(
            f"Đĩa: {info.media_type_name} | {status_txt} | Trống: {free_str} / {tot_str} | Tốc độ hỗ trợ: {speeds_str}"
        )
        self._log(
            f"Kiểm tra {drive.letter}: Loại={info.media_type_name}, Trạng thái={status_txt}, "
            f"Trống={free_str}/{tot_str}, Tốc độ={speeds_str}"
        )

        # Populate write speed dropdown
        new_map = {"Tự động (Ổ đĩa quyết định)": 0}
        for label_x, sec_val in zip(info.supported_speeds_x, info.supported_speeds_sectors):
            note = " (Khuyên dùng)" if label_x in ("4x", "4.0x") else ""
            new_map[f"{label_x}{note} [{sec_val} sec/s]"] = sec_val
        self.speed_map = new_map
        vals = list(new_map.keys())
        self.speed_combo["values"] = vals
        # Prefer 4x if available
        pick = 0
        for idx, v in enumerate(vals):
            if "Khuyên dùng" in v:
                pick = idx
                break
        self.speed_combo.current(pick)
        self._set_stage("Trạng thái: Sẵn sàng")

    # ---- Mode & File List ----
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
            if limit == DVD_DATA_MAX_BYTES and total_bytes > DVD_SAFE_BYTES:
                warn = " [SÁT TRẦN DVD — NÊN BỚT FILE!]"
            elif limit == CD_DATA_MAX_BYTES and total_bytes > CD_SAFE_BYTES:
                warn = " [SÁT TRẦN CD!]"
            self.capacity_text_var.set(
                f"{len(self.items)} file | {format_duration(total_sec)} | {format_size(total_bytes)} / {label}{warn}"
            )

        self.capacity_label.configure(foreground="#b91c1c" if warn else "#0f172a")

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

    # ---- Pre-flight checks ----
    def _check_before_run(self, for_burn: bool = False) -> bool:
        if not self.items:
            messagebox.showwarning("Thiếu dữ liệu", "Vui lòng thêm ít nhất 1 file nhạc/video trước.")
            return False
        mode = self.mode_var.get()
        if mode != MODE_DATA_DISC and not check_ffmpeg_available():
            messagebox.showerror(
                "Thiếu FFmpeg",
                "Không tìm thấy ffmpeg.exe trên máy.\nBấm 'Kiểm tra / Cài đặt' ở góc trên phải để tự động cài.",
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
        if for_burn and total_bytes > DVD_SAFE_BYTES:
            return messagebox.askyesno(
                "Cảnh báo sát trần DVD-R (4.37 GB)",
                f"Dung lượng ước tính là {format_size(total_bytes)} (rất sát hoặc vượt trần thực tế 4.37 GB của đĩa DVD-R sau khi cộng header ISO9660/Joliet).\n\n"
                "Nên bỏ bớt 1–2 file để tránh lãng phí đĩa! Vẫn muốn tiếp tục?",
            )
        return True

    # ---- Actions ----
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
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (
                        self._set_progress(cur, tot),
                        self._set_stage(f"Bước 1/1 — {msg}"),
                        self._set_status(msg),
                    ),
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
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (
                        self._set_progress(cur, tot),
                        self._set_stage(f"Bước 1/2 — {msg}"),
                        self._set_status(msg),
                    ),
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
                "Bạn chưa bấm 'Kiểm tra đĩa trong ổ' để xác nhận đĩa còn trống và tốc độ ghi.\n\nVẫn muốn tiếp tục ghi luôn?",
            ):
                return
        elif not self.current_media.is_writable:
            messagebox.showerror(
                "Đĩa không thể ghi!",
                f"Kết quả kiểm tra cho thấy đĩa trong ổ {drive.letter} KHÔNG THỂ GHI ĐƯỢC:\n"
                f"Loại: {self.current_media.media_type_name}\n"
                f"Trống: {format_size(self.current_media.free_bytes)}\n\n"
                "Hãy thay một đĩa CD-R / DVD-R trắng khác rồi bấm 'Kiểm tra đĩa trong ổ'!",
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
                    log_cb=self._log,
                    progress_cb=lambda cur, tot, msg: (
                        self._set_progress(cur, tot),
                        self._set_stage(f"Bước 1/2 — Chuyển đổi media: {msg}"),
                        self._set_status(msg),
                    ),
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
