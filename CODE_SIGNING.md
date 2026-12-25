# Chính sách Ký số & Xác thực Bộ cài Windows — Code Signing Policy

> **Trạng thái hiện tại / Current Status:**
> Hạ tầng kỹ thuật ký số Authenticode (tắt UPX, nhúng PE `VSVersionInfo` đồng nhất, `SignedUninstaller`, kiểm tra bắt buộc nhãn thời gian RFC 3161, quy trình CI đa nhà cung cấp và chứng thực nguồn gốc dựng SLSA **GitHub Build Provenance Attestation**) đã được triển khai sẵn sàng trong kho mã nguồn.
>
> Tuy nhiên, **chứng thư số phát hành (Code Signing Certificate)** chưa được gắn vào CI cho tới khi đại diện pháp lý của **VISCO** hoàn tất đăng ký với tổ chức cấp chứng thư (SignPath Foundation hoặc CA thương mại như SSL.com / DigiCert / GlobalSign / Sectigo). Trước khi kích hoạt chữ ký Authenticode, người dùng có thể xác minh tính toàn vẹn của mọi bản phát hành bằng `SHA256SUMS.txt` và `gh attestation verify`.

---

## 1. Chính sách Ký số Mã nguồn mở (Code Signing Policy — SignPath Foundation Ready)

Phần này tuân thủ các yêu cầu công bố bắt buộc của chương trình ký số miễn phí dành cho phần mềm mã nguồn mở [**SignPath Foundation**](https://signpath.org/open-source):

- **Phạm vi ký số (Scope):** Chữ ký số Authenticode (SHA-256 + RFC 3161 Timestamp) chỉ áp dụng cho các tệp phát hành chính thức của **OpenNDE Studio** (`OpenNDE_Studio.exe`, bộ cài `OpenNDE_Studio_Setup_v*_x64.exe` cùng trình gỡ cài đặt `unins000.exe` và gói Portable `.zip`) được dựng tự động từ nhánh `main` / thẻ phát hành chính thức trên **GitHub-hosted runners (`windows-latest`)** thông qua [`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml). Không chấp nhận ký tệp dựng thủ công từ máy cá nhân cho bản phát hành SignPath.
- **Giấy phép & Bản quyền (License):** MIT License (kế thừa chuẩn mở `NDE Open File Format` của Evident `Copyright (c) 2025 Evident`, và mã nguồn OpenNDE Studio `Copyright (c) 2026 VISCO`). Xem [LICENSE](LICENSE), [NOTICE](NOTICE) và [opennde_studio/THIRD_PARTY_LICENSES.md](opennde_studio/THIRD_PARTY_LICENSES.md).
- **Phân quyền Vai trò (Team Roles & Separation of Duties):**
  - **Authors (Tác giả mã nguồn):** Các thành viên đóng góp và duy trì kho mã nguồn `khanhntq/NDE_Open_File_Format_VISCO`.
  - **Reviewers (Người kiểm duyệt PR):** Chủ sở hữu kho mã nguồn (`khanhntq` — VISCO) và các kỹ sư NDT được ủy quyền.
  - **Approvers (Người phê duyệt ký phát hành):** `khanhntq` (Nguyễn Trọng Quốc Khánh — đại diện VISCO). Mọi tài khoản GitHub và SignPath có quyền duyệt đều bắt buộc bật xác thực đa yếu tố (**2FA / MFA**).
- **Chính sách Quyền riêng tư (Privacy Policy — Mandatory Statement):**
  > **This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it.**
  >
  > *(OpenNDE Studio hoạt động hoàn toàn ngoại tuyến — offline 100%, không thu thập telemetry, không tự động kết nối mạng ngoại trừ khi người dùng chủ động nhấn liên kết ngoài hoặc tự tải bản cập nhật từ GitHub Releases.)*
- **Thuộc tính Metadata PE đồng nhất:** Cả `OpenNDE_Studio.exe` ([`build_windows.spec`](opennde_studio/build_windows.spec)) và `OpenNDE_Studio_Setup_v*_x64.exe` ([`opennde_studio.iss`](opennde_studio/installer/opennde_studio.iss)) đều tắt nén UPX (`upx=False`) và nhúng thống nhất `ProductName = "OpenNDE Studio"`, `CompanyName = "Vietnam Inspection Solutions Co., Ltd. (VISCO)"`, và `ProductVersion = "<X.Y.Z>.0"`.

---

## 2. So sánh 3 Phương án Đăng ký Chứng thư số năm 2026 cho VISCO (Việt Nam)

> **Lưu ý quan trọng về quy định Windows & CA/B Forum (cập nhật 2026):**
> - **Azure Artifact Signing** (trước đây là *Microsoft Trusted Signing*, ~\$9.99/tháng) hiện hỗ trợ doanh nghiệp đăng ký tại Mỹ, Canada, EU, Anh, Úc, New Zealand, Nhật Bản, Hàn Quốc, Singapore, Thụy Sĩ, Na Uy, Israel — **chưa hỗ trợ pháp nhân đăng ký tại Việt Nam**.
> - Từ năm 2024, **Microsoft đã bãi bỏ đặc quyền bỏ qua ngay cảnh báo SmartScreen đối với chứng thư EV**; chứng thư **OV** và **EV** hiện xây dựng điểm uy tín (reputation) giống nhau trên Windows SmartScreen — không cần tốn gấp đôi chi phí cho EV chỉ vì SmartScreen.
> - Theo quy định CA/B Forum (áp dụng từ 06/2023), khóa riêng (private key) **bắt buộc nằm trong phần cứng HSM FIPS 140-2 Level 2+** (USB Token hoặc Cloud HSM), không còn xuất file `.pfx` thường.

| Phương án | Chi phí | Hỗ trợ Việt Nam | Tên Publisher trên Windows | Uy tín SmartScreen | Phù hợp với |
| :--- | :---: | :---: | :--- | :--- | :--- |
| **1. SignPath Foundation (Khuyến nghị cho OSS)** | **Miễn phí (\$0)** | Có (toàn cầu) | `SignPath Foundation` | Cao (xây dựng nhanh qua chứng thư OSS chung + CI chuẩn) | Dự án mã nguồn mở MIT công khai trên GitHub |
| **2. Chứng thư OV Cloud HSM thương mại** (SSL.com eSigner / DigiCert / GlobalSign / Sectigo + Azure Key Vault) | ~\$150–\$300/năm | **Có** (pháp nhân VISCO) | **`Vietnam Inspection Solutions Co., Ltd.`** | Tăng dần theo lượt tải + gửi mẫu tới Microsoft WDSI | Muốn hiển thị đúng tên pháp nhân **VISCO** trên hộp thoại UAC/Windows |
| **3. Phân phối gói MSIX trên Microsoft Store** | **Miễn phí (\$0)** | **Có** | Microsoft Store Verified | **Không cảnh báo SmartScreen ngay từ ngày đầu** | Người dùng cài đặt nhanh qua Windows Store |

---

## 3. Hướng dẫn Kích hoạt Ký số Tự động trên GitHub Actions

Workflow [`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml) điều khiển nhà cung cấp ký số qua **Repository Variable** `SIGNING_PROVIDER` (*Settings → Secrets and variables → Actions*):

### Phương án 1: SignPath Foundation (`SIGNING_PROVIDER = signpath`) — Miễn phí cho OSS

1. Đảm bảo tài khoản GitHub của bạn đã bật **2FA** và kho mã nguồn đang ở chế độ **Public** với giấy phép **MIT** cùng file `CODE_SIGNING.md` này đã được hợp nhất lên `main`.
2. Gửi đơn đăng ký miễn phí tại: **[https://signpath.org/open-source](https://signpath.org/open-source)** (hoặc [https://signpath.org/apply](https://signpath.org/apply)):
   - Repository: `https://github.com/khanhntq/NDE_Open_File_Format_VISCO`
   - Code Signing Policy URL: `https://github.com/khanhntq/NDE_Open_File_Format_VISCO/blob/main/CODE_SIGNING.md`
3. Sau khi SignPath Foundation phê duyệt (thường 1–2 tuần):
   - Cài **SignPath GitHub App** cho kho mã nguồn và liên kết *Trusted Build System = GitHub.com*.
   - Tạo Project (ví dụ `opennde-studio`), Signing Policy (`release-signing`), và Artifact Configuration (ký `OpenNDE_Studio_Setup_v*_x64.exe` và `OpenNDE_Studio.exe` bên trong gói Portable `.zip`).
   - Tạo API token cho CI submitter.
4. Cấu hình trên GitHub (*Settings → Secrets and variables → Actions*):
   - **Variables:**
     - `SIGNING_PROVIDER` = `signpath`
     - `SIGNPATH_ORGANIZATION_ID` = `<UUID tổ chức từ SignPath>`
     - `SIGNPATH_PROJECT_SLUG` = `opennde-studio`
     - `SIGNPATH_SIGNING_POLICY_SLUG` = `release-signing`
     - `SIGNPATH_ARTIFACT_CONFIG_SLUG` = `<slug cấu hình artifact>`
   - **Secrets:**
     - `SIGNPATH_API_TOKEN` = `<API token của CI submitter>`
5. Khi tạo GitHub Release mới, workflow sẽ tự gửi bản dựng lên SignPath, chờ Approver nhấn **Approve** trên giao diện web SignPath, tự kiểm tra chữ ký + RFC 3161 timestamp, cập nhật lại `SHA256SUMS.txt` và tải bộ cài đã ký lên GitHub Release.

### Phương án 2A: SSL.com eSigner Cloud HSM (`SIGNING_PROVIDER = esigner`) — Hiển thị tên pháp nhân VISCO

1. Mua chứng thư **OV Code Signing** kèm dịch vụ **eSigner Cloud Signing** tại [SSL.com](https://www.ssl.com/certificates/code-signing-certificates/) và hoàn tất xác minh doanh nghiệp (KYB/D-U-N-S/GPKD VISCO MST `0302061961`).
2. Kích hoạt eSigner trên cổng quản trị SSL.com, lấy `Credential ID` và lưu mã bí mật `TOTP Secret` (hiển thị dưới mã QR).
3. Cấu hình trên GitHub (*Settings → Secrets and variables → Actions*):
   - **Variables:**
     - `SIGNING_PROVIDER` = `esigner`
     - `ESIGNER_ENV` = `PROD` *(dùng `TEST` khi chạy thử sandbox)*
   - **Secrets:**
     - `ESIGNER_USERNAME` = `<email tài khoản SSL.com>`
     - `ESIGNER_PASSWORD` = `<mật khẩu tài khoản SSL.com>`
     - `ESIGNER_CREDENTIAL_ID` = `<Credential ID của chứng thư>`
     - `ESIGNER_TOTP_SECRET` = `<chuỗi bí mật TOTP từ mã QR eSigner>`

### Phương án 2B: Azure Key Vault Premium HSM + Chứng thư OV (`SIGNING_PROVIDER = azure_keyvault`)

1. Tạo **Azure Key Vault (Premium tier — HSM-backed)**, sinh CSR trong Key Vault HSM và nhập chứng thư OV Code Signing đã được cấp (DigiCert / GlobalSign / Sectigo).
2. Tạo Service Principal (App Registration) có quyền `Key Vault Crypto User` + `Key Vault Certificate User` trên Key Vault.
3. Cấu hình trên GitHub (*Settings → Secrets and variables → Actions*):
   - **Variables:**
     - `SIGNING_PROVIDER` = `azure_keyvault`
     - `SIGNING_TIMESTAMP_URL` = `http://timestamp.digicert.com` *(tùy chọn)*
   - **Secrets:**
     - `AZURE_KEY_VAULT_URI` = `https://<ten-vault>.vault.azure.net`
     - `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `AZURE_TENANT_ID`, `AZURE_CERT_NAME`
4. Với phương án này, workflow tự động truyền `/DSIGNTOOL` vào Inno Setup để ký **cả `OpenNDE_Studio.exe`, trình gỡ cài đặt `unins000.exe` và bộ cài `OpenNDE_Studio_Setup_v*_x64.exe`**.

### Phương án 2C: Ký cục bộ bằng USB Token phần cứng trên máy Windows của VISCO

Nếu sử dụng chứng thư OV/EV dạng USB Token (SafeNet / YubiKey), chạy script [`opennde_studio/scripts/sign_windows.ps1`](opennde_studio/scripts/sign_windows.ps1) trên máy Windows đã cắm USB Token và cài Windows SDK (`signtool.exe`) + Inno Setup 6:

```powershell
cd opennde_studio
pyinstaller --clean --noconfirm build_windows.spec
.\scripts\sign_windows.ps1
# Hoặc chỉ định rõ SHA-1 Thumbprint của chứng thư trên USB Token:
.\scripts\sign_windows.ps1 -Thumbprint "<CERT_SHA1_THUMBPRINT>"
```

Script tự động ký `OpenNDE_Studio.exe`, biên dịch lại bộ cài Inno Setup kèm `SignedUninstaller=yes`, kiểm tra nghiêm ngặt `signtool verify /pa /v` + nhãn thời gian RFC 3161, đóng gói lại file Portable `.zip` và xuất `dist_release\SHA256SUMS.txt`.

---

## 4. Xây dựng Uy tín SmartScreen & Gửi Mẫu tới Microsoft

Sau khi phát hành bản cài đặt đã ký số:
1. **Gửi tệp cài đặt cho Microsoft Security Intelligence (WDSI)** tại **[https://www.microsoft.com/en-us/wdsi/filesubmission](https://www.microsoft.com/en-us/wdsi/filesubmission)** → chọn **Software developer** → tải lên `OpenNDE_Studio_Setup_v*_x64.exe` và ghi chú *"Digitally signed open-source NDT viewer by VISCO (MIT License)"* để Microsoft SmartScreen / Defender lập chỉ mục sạch nhanh hơn.
2. **Giữ nguyên cùng một chứng thư số** (gia hạn cùng danh tính tổ chức) qua các phiên bản kế tiếp để duy trì lịch sử uy tín SmartScreen lâu dài.

---

## 5. Hướng dẫn Người dùng Tự Kiểm tra Tính toàn vẹn Bộ cài

### Kiểm tra SHA-256 (PowerShell)

```powershell
Get-FileHash .\OpenNDE_Studio_Setup_v1.4.0_x64.exe -Algorithm SHA256
# So sánh với giá trị tương ứng trong tệp SHA256SUMS.txt đính kèm trên GitHub Release
```

### Kiểm tra Chứng thực Nguồn gốc Dựng (GitHub Build Provenance Attestation — SLSA)

```powershell
gh attestation verify .\OpenNDE_Studio_Setup_v1.4.0_x64.exe --repo khanhntq/NDE_Open_File_Format_VISCO
```

### Kiểm tra Chữ ký số Authenticode & Nhãn thời gian RFC 3161

```powershell
Get-AuthenticodeSignature .\OpenNDE_Studio_Setup_v1.4.0_x64.exe | Format-List
```
