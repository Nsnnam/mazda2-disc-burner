# Mazda 2 (2015) Disc Burner — MZD Connect Mod Edition

Ứng dụng Windows gọn nhẹ giúp tối ưu & ghi file **MP3 + video MP4** lên **CD/DVD**, đóng gói **ISO (ISO9660 + Joliet)** hoặc xuất thư mục chép **USB** tương thích **Mazda Connect (MZD Connect đã mod Video Player)**.

## Tính năng chính
- **Tự động kiểm tra & cài đặt thành phần còn thiếu**:
  - Khi mở ứng dụng lần đầu (hoặc bấm nút **`Kiểm tra / Cài đặt`**), app tự động kiểm tra **FFmpeg**, **FFprobe**, **Windows IMAPI2**, **WinGet** và hỗ trợ **1-click tự động cài FFmpeg** qua WinGet rồi tự cập nhật `PATH` ngay không cần khởi động lại máy.
  - Đi kèm file **`Setup_Mazda2DiscBurner.bat`** để tự động kiểm tra/cài đặt trước khi mở ứng dụng.
- **Hướng dẫn sử dụng tích hợp sẵn**: Bấm nút **`Hướng dẫn sử dụng`** ở góc trên phải trong ứng dụng.
- **CD/DVD/USB MP3 + MP4 (Mazda Connect đã mod)** *(mặc định)*:
  - Video (`.mp4`, `.mkv`, `.avi`, `.mov`...): tự động tối ưu sang **H.264 Main L3.1 + `yuv420p` + AAC 44.1kHz + `faststart`** với độ phân giải `800×480` (đúng màn hình 7" MZD Connect) hoặc `1280×720`. Có tùy chọn giữ nguyên MP4 gốc.
  - Audio (`.mp3`, `.flac`, `.m4a`, `.wav`...): chuyển về **MP3 CBR 44.1kHz Stereo** kèm ID3v2.3.
- **Đĩa CD nhạc MP3**: chuyển toàn bộ audio/video sang MP3 chuẩn đầu CD.
- **Đĩa Audio CD (CD-DA)**: tạo đĩa nhạc CD chuẩn 44.1kHz 16-bit (tối đa 80 phút) bằng Windows IMAPI2 Track-At-Once.
- **Đĩa Data CD/DVD**: giữ nguyên toàn bộ file gốc.
- Tùy chọn **cân bằng âm lượng (`loudnorm`)**, **bỏ dấu tiếng Việt ở tên file**, **đánh số thứ tự (`01 -`, `02 -`)**.
- Dùng trực tiếp **Windows IMAPI2** để quét ổ đĩa quang, tạo `.ISO` và ghi đĩa.

## Cài đặt & sử dụng nhanh
1. Vào mục **[Releases](https://github.com/Nsnnam/mazda2-disc-burner/releases)** tải:
   - `Mazda2DiscBurner.exe` (bản chạy ngay)
   - *(Khuyên dùng cho máy mới)* tải thêm `Setup_Mazda2DiscBurner.bat` để tự động kiểm tra và cài FFmpeg trước khi mở app.
2. Nhấp đúp **`Setup_Mazda2DiscBurner.bat`** (hoặc chạy thẳng **`Mazda2DiscBurner.exe`** — app sẽ tự nhắc cài nếu thiếu FFmpeg).
3. Trong giao diện chính:
   - Thêm file MP3/MP4 hoặc cả thư mục.
   - Chọn chế độ **CD/DVD/USB MP3 + MP4 (Mazda Connect đã mod)** (độ phân giải `800×480` khuyến nghị).
   - Chọn đầu ra: **Ghi trực tiếp ra đĩa CD/DVD**, **Tạo file .ISO**, hoặc **Xuất thư mục chuẩn Mazda (USB/Chép tay)**.

## Lưu ý cho Mazda 2 đời 2015
- Ổ đĩa zin theo xe chỉ đọc **CD-R / CD-RW (~700 MB)**.
- Nếu muốn chép nhiều video MP4 dung lượng lớn:
  - Dùng nút **`Xuất thư mục chuẩn Mazda (USB/Chép tay)`** rồi chép vào USB FAT32 cắm vào xe (cách mượt và tiện nhất cho MZD Connect đã mod).
  - Hoặc ghi lên đĩa **DVD-R (~4.37 GB)** nếu xe đã độ đầu DVD.

## Chạy từ mã nguồn & build EXE
```powershell
python app.py
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Mazda2DiscBurner app.py
```
