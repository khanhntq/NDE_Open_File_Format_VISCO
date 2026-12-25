# NDE Open File Format — VISCO Fork & OpenNDE Studio

> **Thông báo bản Fork (Fork Notice):**
> Kho mã nguồn này (`khanhntq/NDE_Open_File_Format_VISCO`) là **bản fork độc lập** từ kho mã nguồn chính thức [**Evident-Industrial/NDE_Open_File_Format**](https://github.com/Evident-Industrial/NDE_Open_File_Format) (giấy phép **MIT License**, `Copyright (c) 2025 Evident`), được duy trì bởi **Công ty TNHH Giải pháp Kiểm định Việt Nam (VISCO)** ([visco.com.vn](https://visco.com.vn)).
>
> Ngoài toàn bộ tài liệu đặc tả (`site/`) và bộ JSON Schema chính thức (`schemas/`) kế thừa từ Evident, bản fork này phát triển thêm phần mềm nguồn mở **[OpenNDE Studio](opennde_studio/README.md)** chạy trên Windows để đọc thông số, hiển thị siêu âm `A/B/C/S-Scan` và gộp/nối nhiều file dữ liệu mối hàn `.nde` chuẩn **NDE Open File Format v4.4.0**.

---

## Cấu trúc Kho Mã Nguồn (Upstream vs. Bản Fork VISCO)

| Thư mục / Tệp | Nguồn gốc | Bản quyền & Giấy phép |
| :--- | :--- | :--- |
| `schemas/` | Kế thừa từ [Evident-Industrial/NDE_Open_File_Format](https://github.com/Evident-Industrial/NDE_Open_File_Format) | `Copyright (c) 2025 Evident` — **MIT License** |
| `site/` | Tài liệu đặc tả chính thức của định dạng `.nde` ([ndeformat.com](https://ndeformat.com/)) | `Copyright (c) 2025 Evident` — **MIT License** (kèm `shortcodes.py` Copyright Martin Donath, MIT) |
| `opennde_studio/` | Phần mềm desktop **OpenNDE Studio** (Windows) do **VISCO** phát triển | `Copyright (c) 2026 VISCO` — **MIT License** (xem thêm `opennde_studio/THIRD_PARTY_LICENSES.md`) |

---

## Phần mềm OpenNDE Studio (Phát triển bởi VISCO)

**[OpenNDE Studio](opennde_studio/README.md)** là phần mềm máy tính mã nguồn mở chạy trên Windows 10/11 (64-bit) giúp kỹ thuật viên NDT khai thác trực tiếp định dạng mở `.nde`:
- Đọc & thanh tra thông số kỹ thuật `/Properties` và `/Public/Setup` (hỗ trợ NDE `v3.0` – `v4.4.0`) theo đơn vị thực hành NDT (`mm`, `°`, `MHz`, `m/s`, `dB`, `%`).
- Hiển thị đồng bộ 4 khung nhìn siêu âm **`A-Scan`, `B-Scan` (gồm `Merged B-Scan`), `C-Scan` và `S-Scan`** kèm lớp phủ biên dạng mối hàn (`V`/`U`) và chế độ xem **hai phía đồng thời (`90° + 270°`)**.
- **Gộp & nối nhiều file `.nde` mối hàn** (mặc định cùng điểm bắt đầu cho quét đối xứng `90°` & `270°`, chỉnh trực tiếp `Skew (°)` và `Scan Offset (mm)` từng file, hỗ trợ đảo chiều trục quét, nối tiếp nhiều đoạn và kiểm định 100% chuẩn **NDE Open File Format v4.4.0**).
- Tải bộ cài đặt Windows x64 (`.exe` / Portable `.zip`) tại trang [**GitHub Releases**](https://github.com/khanhntq/NDE_Open_File_Format_VISCO/releases) và xem [**Chính sách Ký số & Xác thực Bộ cài (Code Signing Policy)**](CODE_SIGNING.md).

---

## Về Định dạng Mở NDE (NDE Open File Format — Upstream Evident)

<img src="site/docs/assets/images/home/nde_concept.png" width="50%" alt="NDE Concept">

**NDE Open File Format** đề cập đến mọi tệp dữ liệu lưu trữ bằng thư viện container [HDF5](https://www.hdfgroup.org/) và định dạng văn bản [JSON](https://www.json.org/) tuân theo cấu trúc HDF5 và yêu cầu siêu dữ liệu JSON được mô tả chi tiết trong [tài liệu chính thức tại ndeformat.com](https://ndeformat.com/). Các tệp này sử dụng phần mở rộng **`.nde`**.

Định dạng NDE Open File Format được thiết kế để lưu trữ dữ liệu kiểm tra không phá hủy (NDT) độc lập nền tảng và đa phương pháp, hỗ trợ Siêu âm (UT/PAUT/TOFD/TFM) và Dòng điện xoáy (ET/ECT/ECA).

- **Kho mã nguồn gốc (Upstream)**: [https://github.com/Evident-Industrial/NDE_Open_File_Format](https://github.com/Evident-Industrial/NDE_Open_File_Format)
- **Tài liệu chính thức**: [https://ndeformat.com/](https://ndeformat.com/)
- **Liên hệ về đặc tả chuẩn gốc với Evident**: `nde_support@evidentscientific.com`

---

## Giới thiệu về VISCO ([visco.com.vn](https://visco.com.vn))

**Công ty TNHH Giải pháp Kiểm định Việt Nam (VISCO)** — *Vietnam Inspection Solutions Co., Ltd.* — được thành lập từ năm **2000**, là một trong những doanh nghiệp tiên phong và dẫn đầu tại Việt Nam chuyên cung cấp thiết bị, công nghệ, dịch vụ kỹ thuật và giải pháp tổng thể về **Kiểm tra không phá hủy (NDT)**, kiểm tra phá hủy (DT), nội soi công nghiệp (RVI) và phân tích vật liệu (XRF/XRD).

Với phương châm *"Logo trái tim, tư vấn có tâm, giải pháp xứng tầm!"*, VISCO đồng hành cùng các đơn vị trong ngành Dầu khí, Năng lượng, Hàng không và Công nghiệp nặng tại Việt Nam thông qua:
- **Giải pháp công nghệ NDT tiên tiến**: Siêu âm truyền thống (UT), Siêu âm mảng pha (PAUT), TOFD, FMC/TFM, Dòng điện xoáy (ECT/ECA), Nội soi công nghiệp (RVI), XRF/XRD từ các hãng công nghệ hàng đầu thế giới.
- **Phòng thí nghiệm hiệu chuẩn đạt chuẩn ISO/IEC 17025 (VILAS-431)**: Cung cấp dịch vụ kiểm định, hiệu chuẩn và bảo trì thiết bị NDT chuyên nghiệp tại Việt Nam.
- **Đào tạo & Chuyển giao công nghệ**: Tổ chức các khóa đào tạo chuyên sâu về NDT/PAUT, hội thảo kỹ thuật và phát triển công cụ phần mềm hỗ trợ cộng đồng kỹ sư kiểm định.

- **Website**: [https://visco.com.vn](https://visco.com.vn)
- **Email**: `info@visco.com.vn`
- **Trụ sở chính**: Số 60 phố Võng Thị, quận Tây Hồ, TP. Hà Nội, Việt Nam

---

## Bản quyền, Giấy phép & Quyền Nhãn hiệu (License & Trademarks)

1. **Giấy phép MIT (MIT License)**: Toàn bộ đặc tả gốc của Evident và mã nguồn OpenNDE Studio của VISCO đều được phân phối theo **MIT License** — xem nguyên văn tại [LICENSE](LICENSE). Thông báo bản quyền gốc `Copyright (c) 2025 Evident` được giữ nguyên vẹn trên mọi bản sao và gói phân phối.
2. **Tuyên bố Độc lập & Quyền Nhãn hiệu**:
   - **OpenNDE Studio** là phần mềm nguồn mở độc lập do **VISCO** phát triển dựa trên đặc tả công khai cấp phép MIT của NDE Open File Format; **không phải sản phẩm chính thức của Evident** và không chịu sự bảo trợ hay xác nhận từ Evident Corporation.
   - `Evident®`, `OmniScan™`, `OmniPC™`, `WeldSight™`, `MXU™`, `PipeWIZARD™`, `AeroView™`, `NORTEC™`, và `UNIS™` là các nhãn hiệu thương mại thuộc sở hữu của **Evident Corporation** (hoặc các công ty liên kết), chỉ được nhắc tới nhằm mô tả tính tương thích định dạng dữ liệu.
3. **Thư viện mã nguồn mở bên thứ ba**: Xem đầy đủ thông báo bản quyền tại [NOTICE](NOTICE) và danh mục giấy phép chi tiết (bao gồm tuân thủ **GNU LGPL v3** cho Qt/PySide6 và giấy phép BSD/MIT cho HDF5, h5py, NumPy, SciPy, PyQtGraph) tại [opennde_studio/THIRD_PARTY_LICENSES.md](opennde_studio/THIRD_PARTY_LICENSES.md).
