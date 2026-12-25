# Dữ liệu mẫu kiểm thử thực tế — AlphaNDT (Real-World `.nde` Test Fixtures)

Thư mục này chứa các tệp dữ liệu siêu âm thực tế định dạng **`.nde` (NDE Open File Format)** dùng để kiểm thử khả năng mở tệp (bao gồm cả định dạng **NDE v3.3.0** của OmniScan X3 / MXU 5.x), đọc siêu dữ liệu (`/Domain/Setup`, HDF5 root attributes), tái tạo hiển thị `A/B/C/S-Scan`, chuẩn hóa lên **NDE v4.4.0** và kiểm thử hồi quy (regression testing) trong **OpenNDE Studio (VISCO)**.

## Nguồn cung cấp dữ liệu mẫu (Data Attribution)

- **Đơn vị cung cấp**: **ALPHA INSPECTION JSC (AlphaNDT)** (*Công ty Cổ phần Kiểm định Alpha*)
- **Website / Liên hệ**: [https://www.alpha-ndt.com/contact](https://www.alpha-ndt.com/contact)
- **Email**: `info@alpha-ndt.com`
- **Địa chỉ**: No. 37/7, Road C18, Bay Hien Ward, Ho Chi Minh City, Vietnam
- **Mục đích sử dụng**: Dữ liệu mẫu thực tế phục vụ kiểm thử tự động (`opennde_studio/tests/test_alpha_ndt_real_data.py`), chuẩn đoán lỗi tương thích định dạng mở NDE Open File Format v3.x và nâng cao độ ổn định hiển thị của phần mềm OpenNDE Studio.

## Danh sách tệp dữ liệu mẫu

| Tệp | Dung lượng | Phiên bản NDE & Thiết bị | Thông số quét thực tế | Ghi chú kiểm thử |
| :--- | :--- | :--- | :--- | :--- |
| `LDV DEMO 2IN5.54 PC SIDE A INDEX7 17-3-25.nde` | ~6.42 MB | NDE **`v3.3.0`** (`/Domain/Setup`, `/Domain/DataGroups/0/Datasets/0/{Amplitude,Status}`, `/Applications/MXU`), OmniScan X3 (`Freedom_32x128`), tạo bởi `MXU 5.17.1.1`, sửa bởi `MXU 5.18.1.0` | Ống thép 2 inch (`pipeGeometry`, `OD = 60.3 mm`, `T = 5.54 mm`, `V-Bevel` HotPass `30°`, Land `0.5 mm`), đầu dò `7.5CCEV35-16-A15` (`7.5 MHz`, 16 biến tử), nêm `SA15-N60S-IH` (`38.5°`, Index `-7.0 mm`, `Skew 90°`), 21 tia `55°–75°`, `221` bước quét (`0–220 mm`, Δ = `1.0 mm`), `624` mẫu A-Scan (`ultrasoundOffset = 5.38 µs`, `dataSampling 0..32767` → `0..800% FSH`), Gate I / Gate A (`6.16–14.80 µs`, `25%`) / Gate B | Kiểm thử hồi quy toàn diện cho cấu trúc **NDE v3.3.0** (`group.paut`, `group.dataset` số ít, `dataEncodings`, `dataSampling`, `Gate I/A/B`, `tcg.enabled`, `softwareProcess.thickness`), hiển thị 4 khung chuẩn OmniPC và chuẩn hóa/gộp lên **NDE v4.4.0** |

## Lưu ý

- Các tệp `.nde` trong thư mục `opennde_studio/tests/fixtures/` **chỉ dùng cho kiểm thử tự động (`pytest`)** và **không** được đóng gói vào bộ cài Windows `.exe` (`build_windows.spec`).
