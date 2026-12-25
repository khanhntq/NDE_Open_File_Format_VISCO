# OpenNDE Studio (Windows)

**OpenNDE Studio** là phần mềm phân tích dữ liệu kiểm tra không phá hủy (NDT) và **nối nhiều file dữ liệu quét mối hàn (`.nde`)** cho Windows 10/11 (64-bit), tuân thủ chuẩn mở **Evident NDE Open File Format v4.4.0** với giao diện trực quan theo phong cách **Evident OmniPC 6**.

## Tính năng chính (v1.1.0)

- **Thanh tra thông số chuẩn Evident NDE (`v3.0` – `v4.4.0`)**: Đọc trực tiếp `/Properties`, `/Public/Setup` (và tự động nhận diện file `3.x` cũ `/Domain/Setup`), quy đổi sang đơn vị thực hành NDT (`mm`, `°`, `MHz`, `m/s`, `dB`, `%`) kèm tab xem JSON gốc và kiểm định Schema `4.4.0`.
- **4 Khung nhìn Siêu âm Đồng bộ chuẩn OmniPC (`A-B-C-S`)**:
  - **A-Scan**: Dạng sóng thời gian thực kèm cổng `Gate A` / `Gate B` có thể chỉnh trực tiếp trên thanh Ribbon.
  - **S-Scan (Single & Dual-Sided `90° + 270°`)**: Tái tạo quạt tia siêu âm song tuyến tính tốc độ cao (`< 2 ms/frame`) kèm **lớp phủ biên dạng vát mép mối hàn (`V`/`U`)**, đường chân tia phản xạ (`1T`, `2T`), và chế độ xem **đồng thời 2 phía đối xứng (`90° + 270°`)** ngay trên cùng mặt cắt mối hàn.
  - **B-Scan**: Hỗ trợ chuyển đổi giữa tia đơn và **Merged B-Scan** (gộp cực đại mọi tia giống OmniScan X4 / OmniPC 6).
  - **C-Scan**: Bản đồ biên độ đỉnh hoặc thời gian bay (TOF) theo Gate A với con trỏ chữ thập đồng bộ toàn màn hình.
  - **Dải đo dọc bên phải**: Hiển thị `SCAN`, `A%`, `DA1`, `PA1`, `SA1`, `ANGLE`, `DATA STATUS` (`VALID` / `NO DATA` / `SATURATED`).
- **Gộp & Nối File Mối Hàn (`Weld File Merge Workspace`)**:
  - **Mặc định cùng điểm bắt đầu (`Scan Offset = 0.0 mm`)** cho bài toán quét mối hàn hai phía đối xứng (**Dual-Sided `90°` & `270°`**) hoặc gộp báo cáo hợp nhất nhiều file vào cùng 1 file `.nde`.
  - **Chỉnh trực tiếp `Skew (°)` và `Scan Offset (mm)` cho từng file** ngay trên bảng: đổi `Skew 90° ↔ 270°` tự động đảo dấu `vCoordinateOffset` qua tâm mối hàn; chỉnh `Scan Offset (mm)` (hoặc bấm `Chain End-to-End` / `Auto-Align`) để nối tiếp nhiều lần quét dọc chiều dài mối hàn.
  - Hỗ trợ 3 chiến lược gộp (`Auto: Dual-Sided by Skew`, `Separate Groups`, `Stitch Single Group`), **Đảo chiều trục quét (`Reverse Scan Axis`)**, 3 chế độ Overlap (`Cut Point`, `Valid Data Priority`, `Max Peak`), và điền khoảng trống chuẩn `hasData = 0`.
  - Ghi HDF5 theo từng khối (**Chunked Hyperslab Streaming**, tiêu thụ `< 256 MB` RAM) và **xác thực 100% qua JSON Schema Evident NDE `4.4.0`** trước khi xuất, kèm tùy chọn **Preserve `/Private` Group (OmniPC Mode)**.

## Chạy từ mã nguồn trên Windows (Python 3.12)

```powershell
cd opennde_studio
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
opennde-studio
```

## Chạy kiểm thử tự động

```powershell
cd opennde_studio
pytest -v
```

## Đóng gói bộ cài đặt Windows `.exe`

```powershell
cd opennde_studio
pyinstaller --clean --noconfirm build_windows.spec
# Tạo bộ cài đặt OpenNDE_Studio_Setup_v1.0.0_x64.exe bằng Inno Setup:
iscc installer\opennde_studio.iss
```
