# Dữ liệu mẫu kiểm thử thực tế — Hitech NDT (Real-World `.nde` Test Fixtures)

Thư mục này chứa các tệp dữ liệu siêu âm thực tế định dạng **`.nde` (NDE Open File Format)** dùng để kiểm thử khả năng đọc siêu dữ liệu (`/Properties`, `/Public/Setup`), tái tạo hiển thị `A/B/C/S-Scan`, chuẩn hóa lên **NDE v4.4.0** và **gộp/nối file mối hàn** trong **OpenNDE Studio (VISCO)**.

## Nguồn cung cấp dữ liệu mẫu (Data Attribution)

- **Đơn vị cung cấp**: **Công ty TNHH Dịch vụ Kiểm tra Không phá hủy Công nghệ cao (HITECH NDT)**
- **Website**: [https://hitechndt.vn/vi/trang-chu/](https://hitechndt.vn/vi/trang-chu/)
- **Mục đích sử dụng**: Dữ liệu mẫu phục vụ kiểm thử phần mềm và xác minh khả năng tương thích định dạng mở NDE Open File Format trong dự án OpenNDE Studio.

## Lưu ý

- Các tệp `.nde` trong thư mục `opennde_studio/tests/fixtures/` **chỉ dùng cho kiểm thử tự động (`pytest`)** và **không** được đóng gói vào bộ cài Windows `.exe` (`build_windows.spec`).
- Danh sách tệp và thông số kiểm thử chi tiết sẽ được cập nhật sau khi tải dữ liệu mẫu lên thư mục này.
