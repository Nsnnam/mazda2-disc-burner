# Mazda 2 (2015) Disc Burner — MZD Connect Mod Edition

Ứng dụng Windows gọn nhẹ giúp tối ưu & ghi file **MP3 + video MP4** lên **CD/DVD**, đóng gói **ISO (ISO9660 + Joliet)** hoặc xuất thư mục chép **USB** tương thích **Mazda Connect (MZD Connect đã mod Video Player)**.

## Tính năng chính
- **CD/DVD/USB MP3 + MP4 (Mazda Connect đã mod)** *(mặc định)*:
  - Video (`.mp4`, `.mkv`, `.avi`, `.mov`...): tự động tối ưu sang **H.264 Main L3.1 + yuv420p + AAC 44.1kHz + faststart** với độ phân giải `800×480` (đúng màn hình 7" MZD Connect) hoặc `1280×720`. Có tùy chọn giữ nguyên MP4 gốc.
  - Audio (`.mp3`, `.flac`, `.m4a`, `.wav`...): chuyển về **MP3 CBR 44.1kHz Stereo** kèm ID3v2.3.
- **Đĩa CD nhạc MP3**: chuyển toàn bộ audio/video sang MP3 chuẩn đầu CD.
- **Đĩa Audio CD (CD-DA)**: tạo đĩa nhạc CD chuẩn 44.1kHz 16-bit (tối đa 80 phút) bằng Windows IMAPI2 Track-At-Once.
- **Đĩa Data CD/DVD**: giữ nguyên toàn bộ file gốc.
- Tùy chọn **cân bằng âm lượng (`loudnorm`)**, **bỏ dấu tiếng Việt ở tên file**, **đánh số thứ tự (`01 -`, `02 -`)**.
- Dùng trực tiếp **Windows IMAPI2** để quét ổ đĩa quang, tạo `.ISO` và ghi đĩa (không cần cài driver/phần mềm ghi đĩa ngoài).

## Cách sử dụng
### Bản đóng gói sẵn (`.exe`)
Tải `Mazda2DiscBurner.exe` tại mục **Releases** trên GitHub và chạy trực tiếp.

> **Yêu cầu FFmpeg**: Để chuyển đổi/nén MP3 & MP4, máy cần có `ffmpeg` và `ffprobe` trong `PATH` (hoặc đặt cùng thư mục với file `.exe`).  
> Cài nhanh bằng PowerShell:
> ```powershell
> winget install Gyan.FFmpeg
> ```

### Chạy từ mã nguồn
```powershell
python app.py
```

## Đóng gói file EXE
```powershell
python -m PyInstaller --noconfirm --onefile --windowed --name Mazda2DiscBurner app.py
```
