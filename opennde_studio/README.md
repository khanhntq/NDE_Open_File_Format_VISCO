# OpenNDE Studio (Windows) — Phát triển bởi VISCO

> **Thông báo nguồn gốc & Bản quyền:**
> **OpenNDE Studio** là phần mềm nguồn mở độc lập do **Công ty TNHH Giải pháp Kiểm định Việt Nam (VISCO)** ([visco.com.vn](https://visco.com.vn)) phát triển trong bản **fork** từ kho mã nguồn chính thức [**Evident-Industrial/NDE_Open_File_Format**](https://github.com/Evident-Industrial/NDE_Open_File_Format) (`Copyright (c) 2025 Evident`, **MIT License**).
>
> OpenNDE Studio sử dụng công khai bộ đặc tả và JSON Schema v4.4.0 theo giấy phép MIT, **không phải phần mềm chính thức của Evident**. Các nhãn hiệu `Evident®`, `OmniScan™`, `OmniPC™`, `WeldSight™`, `MXU™` thuộc sở hữu của Evident Corporation.

**OpenNDE Studio** là phần mềm phân tích dữ liệu kiểm tra không phá hủy (NDT) và **gộp/nối nhiều file dữ liệu quét mối hàn (`.nde`)** cho Windows 10/11 (64-bit), tuân thủ chuẩn mở **NDE Open File Format v4.4.0** với giao diện trực quan lấy cảm hứng từ phong cách phân tích siêu âm công nghiệp hiện đại.

## Tính năng chính (v1.10.0)

- **Biểu diễn Gate A trên S-Scan, chỉ số `A% (Gate A)` theo con trỏ A-Scan & Nhãn con trỏ theo màu trục**:
  - Vẽ trực tiếp khung **Gate A** trên **S-Scan** theo tọa độ vật lý `(Index V, TrueDepth W)` bằng viền đỏ và nền bán trong suốt nhẹ (hỗ trợ Sectorial, Linear và Dual-Sided Combined), tự cập nhật khi đổi nhóm hoặc chỉnh Gate A.
  - Chỉ số **`A% (Gate A)`** (cùng `DA1`, `PA1`, `SA1`, `TOF` và thanh trạng thái) cập nhật trực tiếp theo đúng giá trị biên độ tại con trỏ **A-Scan** hiện tại (mặc định vẫn bắt đỉnh `DA1`).
  - Hiển thị nhãn pill giá trị siêu gọn (`7pt` đậm, bám sát mép đồ thị tránh che khuyết tật) với màu sắc trùng màu trục Olympus tương ứng (`Scan` xanh cổ vịt, `Index` xanh ngọc, `VPA/Angle` xám, `UT` tím, `Amplitude` vàng nhạt) trên cả 4 màn hình.
  - Chuẩn hóa toàn bộ đường con trỏ dữ liệu về **màu xanh lam đậm** (`#0B3D91` nền sáng / `#1E6BFF` nền tối).
- **Đồng bộ khung viewport & con trỏ hai chiều cả 4 màn hình (`C-Scan ↔ B-Scan ↔ S-Scan ↔ A-Scan`)**:
  - Zoom/kéo theo độ sâu hoặc đường âm trên **B-Scan** / **A-Scan** tự động tính dải `TrueDepth W`, căn giữa `Index V` của **S-Scan** đúng trên đoạn tia đang hoạt động (giữ khuyết tật nằm giữa khung dù khóa tỷ lệ `1:1`) và đồng bộ dải góc/Index trên **C-Scan**.
  - Zoom trên **C-Scan** (cả Uncorrected góc tia và Corrected/Linear `Index V`) đồng bộ `S-Scan (V, W)`, `B-Scan Y` và `A-Scan`; zoom/kéo **S-Scan** đọc `viewRange()` thực tế để cập nhật tức thì C/B/A-Scan và **tự chuyển tia A-Scan** về tia gần tâm khung S-Scan nhất khi tia cũ ra ngoài vùng nhìn.
  - Bổ sung con trỏ độ sâu ngang trên **B-Scan** / **A-Scan** và chữ thập `(Index V, TrueDepth W)` trên **S-Scan**; đặt/kéo con trỏ trên bất kỳ khung nào đều đồng bộ cả 4 màn hình về cùng tọa độ vật lý `(Scan, Index V, TrueDepth W, Angle θ)` (mặc định tự bắt đỉnh `DA1`).
- **Thanh thước trục màu chuẩn Evident/Olympus OmniPC thu gọn tối đa & Căn chỉnh tuyệt đối C-Scan ↔ B-Scan**:
  - Ẩn toàn bộ dòng chữ giải thích trục (chỉ giữ dải màu chuẩn + số vạch chia đậm rõ nét, tooltip giữ tên trục song ngữ), thu gọn kích thước (`LEFT = 38 px`, `RIGHT = 34 px`, `BOTTOM = 20 px`) để tối đa hóa vùng hiển thị dữ liệu (**+34 px ngang, +18 px dọc/hàng**).
  - Khóa zoom-out tối đa về đúng biên dữ liệu ban đầu trên cả 4 khung (**C/B/S/A-Scan**), không thừa khoảng trống ngoài dữ liệu.
  - Cố định hoàn toàn **trục Biên độ (X) trên A-Scan** (chỉ cho phép zoom/pan theo trục độ sâu / thời gian Y).
  - Đồng bộ kích thước và vị trí viewport trục `Scan` giữa **C-Scan** và **B-Scan** chính xác từng pixel (`Δleft = 0.0 px`, `Δwidth = 0.0 px`) bằng cách bỏ trục `Thời gian (µs)` bên phải B-Scan (chuyển hiển thị cố định bên phải A-Scan), khóa kích thước thanh trục cố định và đồng bộ `QSplitter` giữa hai hàng.
  - Bảng màu trục chuẩn Olympus OmniPC: **Độ sâu thực / Đường âm (`UT`)** = tím (`#A174AE`), **Scan** = xanh cổ vịt (`#009BA8`), **Index** = xanh ngọc (`#22AD80`), **VPA / Góc chùm âm** = xám (`#9AA3AE`), **Biên độ xung (`Amplitude`)** = vàng nhạt (`#E6EA7E`), **Thời gian truyền âm (`Time`)** = tím nhạt (`#C6A9D0`). Trục trái C-Scan tự chuyển từ xám (Uncorrected) sang xanh ngọc (Corrected/Linear).
- **Bảng màu Evident `.pal` chính hãng & Nạp bảng màu `.pal` tùy chỉnh**:
  - Tích hợp sẵn 3 bảng màu chuẩn Evident OmniScan XML v2.0: **`EVDNT_Amplitude`** (*mặc định mới, nền trắng*), **`EVDNT_Corrosion`** (*giữ nguyên 256 mức màu 32 dải bậc thang*), và **`EVDNT_ONDT`** (*nền đen truyền thống*), cùng các bảng màu `OmniScan Classic (White BG)`, `OmniScan Dark`, `TOFD Grayscale`, `Ironbow NDT`.
  - Hỗ trợ nút **`+ .pal`** ngay cạnh ô chọn bảng màu để nhập file `.pal` tùy chỉnh (**Evident OmniScan XML v2.0** hoặc **JASC-PAL text**), nút **`×`** gỡ nhanh bảng màu tùy chỉnh, tự động nhận diện nền trắng/đen theo độ sáng màu chỉ số `0`, và tự lưu cấu hình qua `QSettings`.
  - Mặt nạ `NaN` ngoài quạt S-Scan tự khớp màu nền khung vẽ cho mọi bảng màu (kể cả khi chỉ số `0` là màu đỏ như `EVDNT_Corrosion`).
- **Nội suy Bicubic khử răng cưa tự động & giữ mượt khi zoom sâu (`Video Smooth`)**: Thay thế bộ lọc cố định cũ trên **C-Scan, S-Scan và B-Scan** bằng tái lấy mẫu thích ứng theo khung nhìn đang phóng to với **2 mô hình tùy chọn** trong hộp thoại **`Cài đặt` (`Settings`)** và ngay cạnh nút bật/tắt nhanh **`Video Smooth: BẬT / TẮT`** ở thanh `Hiển thị`:
  - **Bicubic Catmull-Rom + Kẹp 4 điểm lân cận `[min, max]` (mặc định)**: bảo toàn chính xác biên độ đỉnh xung khuyết tật tại tâm mẫu và kẹp chặt theo `[min, max]` của 4 điểm lân cận để chặn hoàn toàn viền giả (ringing/halo).
  - **Fast Bicubic B-Spline (Sigg & Hadwiger, GPU Gems 2)**: công thức 4-bilinear fetch cho độ mượt $C^2$ tối đa khi phóng to sâu với trọng số dương hoàn toàn (không vượt biên / zero overshoot).
  - **S-Scan tái tạo trực tiếp miền cực** cho cả nhóm đơn và 2 phía đối xứng (`Dual-Sided 90° + 270°`); **dạng sóng A-Scan và kết quả đo Gate A/B luôn giữ nguyên 100% dữ liệu gốc**.
- **Merged B-Scan chuẩn Evident OmniScan/OmniPC**: Khắc phục lỗi lặp ảnh và lệch độ sâu — nhóm Sectorial hiển thị chính xác theo trục **Đường âm PA (`Sound Path mm`)** cùng trục phụ **Thời gian (`µs`)** bên cạnh phải **A-Scan** và liên kết Zoom `W = PA · cos(θ)`; nhóm Linear PAUT và Tia đơn hiển thị đúng trục **Độ sâu thực (`TrueDepth mm`)**.
- **Đóng gói Windows sạch & Sẵn sàng Ký số Authenticode / SLSA**: Tắt nén UPX (`upx=False`), nhúng đầy đủ siêu dữ liệu PE `VSVersionInfo` cho cả ứng dụng lẫn bộ cài Inno Setup, hỗ trợ cài đặt không cần quyền quản trị (`PrivilegesRequired=lowest`), chứng thực nguồn gốc **GitHub SLSA Build Provenance**, và pipeline ký số CI (SignPath Foundation / SSL.com eSigner / Azure Key Vault HSM).
- **Chuyển đổi Uncorrected C-Scan ↔ Corrected C-Scan (Chiếu trục Index V)**: Mặc định hiển thị **Uncorrected C-Scan** (theo góc tia / VPA); nút **`Corrected C-Scan: TẮT / BẬT`** ngay cạnh `Merged B-Scan` trong menu `Hiển thị` chiếu toàn bộ Gate A về đúng tọa độ khoảng cách theo **Trục Index V (mm)** so với tâm mối hàn (`V = 0`), vẽ trực tiếp lớp phủ tâm/mép mối hàn/HAZ, hỗ trợ cả **Sectorial**, **Linear góc nghiêng**, **Dual-Sided 90° + 270°** và liên kết Zoom **1:1** với trục X của S-Scan.
- **Song ngữ trực tiếp Tiếng Việt / English (`VI / EN`)**: Chuyển đổi tức thì toàn bộ giao diện (Ribbon, Thanh tra thông số, Cột chỉ số số học, 4 màn hình A/B/C/S, Không gian Gộp File, Cài đặt, Thanh trạng thái và Hộp thoại Giới thiệu) mà không làm mất file đang mở hay trạng thái Zoom.
- **Hỗ trợ trọn vẹn nhóm PAUT Linear & Sectorial + 4D Raster**: Tự động nhận diện nhóm Linear (góc khúc xạ không đổi) trên **C-Scan** (`Index V (mm)` / `Offset U (mm)` / `Beam #`), căn chỉnh **Merged B-Scan** về trục độ sâu thực **TrueDepth (mm)** kèm lọc khung mất tín hiệu (`AScanStatus`), và tái tạo **S-Scan Linear** song song chính xác theo từng tia.
- **Thanh tra thông số chuẩn NDE Open File Format (`v3.0` – `v4.4.0`)**: Đọc trực tiếp `/Properties`, `/Public/Setup` và hỗ trợ toàn diện tệp **`v3.x` (`/Domain/Setup`, `group.paut`, `group.dataset`, `dataEncodings`, `dataSampling`)**, quy đổi sang đơn vị thực hành NDT (`mm`, `°`, `MHz`, `m/s`, `dB`, `%`) kèm tab xem JSON gốc và kiểm định Schema `4.4.0`.
- **4 Khung nhìn Siêu âm Đồng bộ chuẩn OmniPC (`A-B-C-S`) & Liên kết Zoom 4 chiều**:
  - Bố cục chuẩn OmniPC (**Trên-Trái**: `C-Scan`, **Dưới-Trái**: `B-Scan`, **Trên-Phải**: `S-Scan`, **Dưới-Phải**: `A-Scan` xoay dọc với trục **Y** = Độ sâu `mm` / Thời gian `µs`, trục **X** = Biên độ `%` lên tới `800% FSH`, kèm **nhãn biên độ đỉnh `%` hiển thị trực tiếp cạnh chấm đỏ**).
  - **Nền trắng mặc định (`EVDNT_Amplitude`)** đồng bộ cho cả 4 khung `C/B/S/A-Scan`, chuyển mượt sang các bảng màu nền tối (`EVDNT_Corrosion`, `EVDNT_ONDT`, `OmniScan Dark`, `TOFD Grayscale`, `Ironbow NDT`).
  - **Liên kết Zoom 4 chiều (`A-Scan ↔ B-Scan ↔ C-Scan ↔ S-Scan`)** kèm nút `Reset Zoom` trên thanh Ribbon.
  - **S-Scan (Single & Dual-Sided `90° + 270°`)**: Tái tạo quạt tia siêu âm tốc độ cao kèm **lớp phủ biên dạng vát mép mối hàn (`V`/`U`) cho tấm (`Plate`) & ống (`Pipe`)**, đường chân tia phản xạ (`1T`, `2T`), và chế độ xem **đồng thời 2 phía đối xứng (`90° + 270°`)**.
  - **Dải đo dọc bên phải**: Hiển thị `SCAN`, `A%`, `DA1`, `PA1`, `SA1`, `ANGLE`, `DATA STATUS` (`VALID` / `NO DATA` / `SATURATED`).
- **Gộp & Nối File Mối Hàn (`Weld File Merge Workspace`)**:
  - **Mặc định cùng điểm bắt đầu (`Scan Offset = 0.0 mm`)** cho bài toán quét mối hàn hai phía đối xứng (**Dual-Sided `90°` & `270°`**) hoặc gộp báo cáo hợp nhất nhiều file vào cùng 1 file `.nde`.
  - **Chỉnh trực tiếp `Skew (°)` và `Scan Offset (mm)` cho từng file** ngay trên bảng: đổi `Skew 90° ↔ 270°` tự động đảo dấu `vCoordinateOffset` qua tâm mối hàn; chỉnh `Scan Offset (mm)` (hoặc bấm `Chain End-to-End` / `Auto-Align`) để nối tiếp nhiều lần quét dọc chiều dài mối hàn.
  - Hỗ trợ 3 chiến lược gộp (`Auto: Dual-Sided by Skew`, `Separate Groups`, `Stitch Single Group`), **Đảo chiều trục quét (`Reverse Scan Axis`)**, 3 chế độ Overlap (`Cut Point`, `Valid Data Priority`, `Max Peak`), và điền khoảng trống chuẩn `hasData = 0`.
  - Ghi HDF5 theo từng khối (**Chunked Hyperslab Streaming**, tiêu thụ `< 256 MB` RAM) và **xác thực 100% qua JSON Schema NDE `4.4.0`** trước khi xuất, kèm tùy chọn **Preserve `/Private` Group**.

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

## Đóng gói & Ký số bộ cài đặt Windows `.exe`

```powershell
cd opennde_studio
pyinstaller --clean --noconfirm build_windows.spec
# Tạo bộ cài đặt OpenNDE_Studio_Setup_v1.10.0_x64.exe bằng Inno Setup:
iscc installer\opennde_studio.iss
# (Tùy chọn) Ký số Authenticode cục bộ bằng USB Token phần cứng & kiểm tra RFC 3161:
.\scripts\sign_windows.ps1
```

Xem chi tiết quy trình ký số CI (SignPath Foundation, SSL.com eSigner, Azure Key Vault HSM) và xác thực SLSA Build Provenance tại [**Chính sách Ký số (`CODE_SIGNING.md`)**](../CODE_SIGNING.md).

## Giới thiệu về VISCO ([visco.com.vn](https://visco.com.vn))

**OpenNDE Studio** được phát triển và duy trì bởi **Công ty TNHH Giải pháp Kiểm định Việt Nam (VISCO)** (*Vietnam Inspection Solutions Co., Ltd.*) — thành lập năm 2000, đơn vị tiên phong tại Việt Nam chuyên cung cấp công nghệ, thiết bị, đào tạo và dịch vụ hiệu chuẩn **ISO/IEC 17025 (VILAS-431)** trong lĩnh vực Kiểm tra không phá hủy (NDT), RVI và phân tích vật liệu (XRF/XRD).

- **Website**: [https://visco.com.vn](https://visco.com.vn)
- **Email**: `info@visco.com.vn`
- **Địa chỉ**: Số 60 phố Võng Thị, quận Tây Hồ, TP. Hà Nội, Việt Nam

## Bản quyền & Tuân thủ Giấy phép Phân phối

- **Giấy phép phần mềm**: **MIT License** — xem [LICENSE](LICENSE) (bảo toàn đầy đủ `Copyright (c) 2025 Evident` và `Copyright (c) 2026 VISCO`).
- **Tuyên bố nguồn gốc & Nhãn hiệu**: Xem [NOTICE](NOTICE).
- **Giấy phép thư viện bên thứ ba** (bao gồm tuân thủ **GNU LGPL v3** cho `PySide6 / Qt 6` đóng gói dạng thư viện động `onedir`, cùng các thư viện `h5py/HDF5`, `PyQtGraph`, `NumPy`, `SciPy`, `fastjsonschema`, `Pillow`): Xem [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## Ghi nhận Dữ liệu Mẫu Kiểm thử (Test Data Attribution)

Xin trân trọng cảm ơn các đơn vị kiểm định tại Việt Nam đã hỗ trợ dữ liệu siêu âm thực tế (`.nde`) phục vụ kiểm thử tự động trong thư mục `opennde_studio/tests/fixtures/` (không đóng gói kèm bộ cài `.exe`):

- **HITECH NDT** — [https://hitechndt.vn/vi/trang-chu/](https://hitechndt.vn/vi/trang-chu/) (`tests/fixtures/hitech_ndt/`)
- **ALPHA INSPECTION JSC (AlphaNDT)** — [https://www.alpha-ndt.com/contact](https://www.alpha-ndt.com/contact) (`tests/fixtures/alpha_ndt/`)
