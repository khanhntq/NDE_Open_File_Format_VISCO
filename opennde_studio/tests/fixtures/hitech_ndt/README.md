# Dữ liệu mẫu kiểm thử thực tế — Hitech NDT (Real-World `.nde` Test Fixtures)

Thư mục này chứa các tệp dữ liệu siêu âm thực tế định dạng **`.nde` (NDE Open File Format)** dùng để kiểm thử khả năng đọc siêu dữ liệu (`/Properties`, `/Public/Setup`), tái tạo hiển thị `A/B/C/S-Scan`, chuẩn hóa lên **NDE v4.4.0** và **gộp/nối file mối hàn** trong **OpenNDE Studio (VISCO)**.

## Nguồn cung cấp dữ liệu mẫu (Data Attribution)

- **Đơn vị cung cấp**: **Công ty TNHH Dịch vụ Kiểm tra Không phá hủy Công nghệ cao (HITECH NDT)**
- **Website**: [https://hitechndt.vn/vi/trang-chu/](https://hitechndt.vn/vi/trang-chu/)
- **Mục đích sử dụng**: Dữ liệu mẫu phục vụ kiểm thử phần mềm (`opennde_studio/tests/test_hitech_ndt_real_data.py`) và xác minh khả năng tương thích định dạng mở NDE Open File Format trong dự án OpenNDE Studio.

## Danh sách tệp dữ liệu mẫu

| Tệp | Dung lượng | Phiên bản NDE & Thiết bị | Thông số quét thực tế | Ghi chú kiểm thử |
| :--- | :--- | :--- | :--- | :--- |
| `W09-J01-OCR431.nde` | ~6.48 MB | NDE `v4.0.0`, OmniScan X3 `32:128PR` (chỉnh sửa bởi OmniPC `6.0.2.2`, kèm `/Private/MXU`) | Mối hàn thép tấm dày `2.6 mm` (V-Bevel, HotPass `30°`), đầu dò `7.5CCEV35-16-A15` (`7.5 MHz`, 16 biến tử), nêm `SA15-N60S-IH` (`38.5°`), 31 tia `45°–75°`, `151` bước quét (`0–150 mm`, Δ = `1.0 mm`), `568` mẫu A-Scan (`ultrasoundOffset = 5.54 µs`), Gate A `TrueDepth` theo từng tia | Quét phía A (`Skew 90°`, `vCoordinateOffset = -7.0 mm` tại nêm) |
| `W09-J04-OCS431_sk270.nde` | ~6.48 MB | NDE `v4.0.0`, OmniScan X3 `32:128PR` (chỉnh sửa bởi OmniPC `6.0.2.2`, kèm `/Private/MXU`) | Cùng cấu hình đầu dò, nêm, 31 tia `45°–75°`, `151` bước quét (`0–150 mm`) | Quét phía đối diện (được gắn nhãn `_sk270` ở tên file trong khi metadata trong file vẫn để `90°`); dùng kiểm thử tính năng gợi ý/chỉnh **Skew `90° ↔ 270°`** và gộp **Dual-Sided Same-Start** |

## Lưu ý

- Các tệp `.nde` trong thư mục `opennde_studio/tests/fixtures/` **chỉ dùng cho kiểm thử tự động (`pytest`)** và **không** được đóng gói vào bộ cài Windows `.exe` (`build_windows.spec`).
