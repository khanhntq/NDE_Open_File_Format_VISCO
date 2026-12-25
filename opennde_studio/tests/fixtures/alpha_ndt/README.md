# Dữ liệu mẫu kiểm thử thực tế — AlphaNDT (Real-World `.nde` Test Fixtures)

Thư mục này chứa các tệp dữ liệu siêu âm thực tế định dạng **`.nde` (NDE Open File Format)** dùng để kiểm thử khả năng mở tệp, đọc siêu dữ liệu (`/Properties`, `/Public/Setup` hoặc `/Domain/Setup`), tái tạo hiển thị `A/B/C/S-Scan`, chuẩn hóa lên **NDE v4.4.0** và kiểm thử hồi quy (regression testing) trong **OpenNDE Studio (VISCO)**.

## Nguồn cung cấp dữ liệu mẫu (Data Attribution)

- **Đơn vị cung cấp**: **ALPHA INSPECTION JSC (AlphaNDT)** (*Công ty Cổ phần Kiểm định Alpha*)
- **Website / Liên hệ**: [https://www.alpha-ndt.com/contact](https://www.alpha-ndt.com/contact)
- **Email**: `info@alpha-ndt.com`
- **Địa chỉ**: No. 37/7, Road C18, Bay Hien Ward, Ho Chi Minh City, Vietnam
- **Mục đích sử dụng**: Dữ liệu mẫu thực tế phục vụ kiểm thử tự động (`opennde_studio/tests/test_alpha_ndt_real_data.py`), chuẩn đoán lỗi tương thích định dạng mở NDE Open File Format và nâng cao độ ổn định hiển thị của phần mềm OpenNDE Studio.

## Danh sách tệp dữ liệu mẫu

| Tệp | Dung lượng | Phiên bản NDE & Thiết bị | Thông số quét thực tế | Ghi chú kiểm thử |
| :--- | :--- | :--- | :--- | :--- |
| *(Chờ tải tệp `.nde` từ AlphaNDT vào thư mục này)* | — | — | — | Dùng để tái hiện và khắc phục lỗi không hiển thị dữ liệu khi mở tệp trong OpenNDE Studio |

## Lưu ý

- Các tệp `.nde` trong thư mục `opennde_studio/tests/fixtures/` **chỉ dùng cho kiểm thử tự động (`pytest`)** và **không** được đóng gói vào bộ cài Windows `.exe` (`build_windows.spec`).
