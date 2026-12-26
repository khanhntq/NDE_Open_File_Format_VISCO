"""Bilingual Vietnamese / English (VI / EN) internationalization manager for OpenNDE Studio."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

_TRANSLATIONS: dict[str, dict[str, str]] = {
    # --- Top Navigation & Ribbon ---
    "tab.opennde": {"vi": "OpenNDE", "en": "OpenNDE"},
    "tab.gates": {"vi": "Cổng đo (Gates)", "en": "Gates"},
    "tab.display": {"vi": "Hiển thị", "en": "Display"},
    "tab.merge": {"vi": "Gộp File", "en": "Merge Files"},
    "btn.inspector": {"vi": "Thông số", "en": "Inspector"},
    "btn.settings": {"vi": "Cài đặt", "en": "Settings"},
    "tooltip.settings": {
        "vi": "Cài đặt hiển thị & chọn mô hình nội suy Video Smooth (Catmull-Rom Clamp 4 điểm / Fast Bicubic B-Spline Sigg–Hadwiger)",
        "en": "Display settings & Video Smooth interpolation model (Clamped Catmull-Rom / Fast Bicubic B-Spline Sigg–Hadwiger)",
    },
    "btn.about": {"vi": "Giới thiệu / VISCO", "en": "About / VISCO"},
    "tooltip.about": {
        "vi": "Thông tin VISCO (visco.com.vn), bản quyền MIT gốc từ Evident & giấy phép mã nguồn mở",
        "en": "VISCO company info (visco.com.vn), upstream Evident MIT copyright & OSS licenses",
    },
    "tooltip.language": {
        "vi": "Chuyển đổi ngôn ngữ giao diện Tiếng Việt / English",
        "en": "Switch UI language between Vietnamese and English",
    },
    "badge.no_file": {"vi": "Chưa mở file", "en": "No File Loaded"},
    "badge.valid": {"vi": "NDE {ver} Hợp lệ{priv}", "en": "NDE {ver} Valid{priv}"},
    "badge.upgradeable": {
        "vi": "NDE {ver} (Nâng cấp → 4.4.0){priv}",
        "en": "NDE {ver} (Upgradeable → 4.4.0){priv}",
    },
    "btn.open_nde": {"vi": "Mở file .nde", "en": "Open .nde"},
    "btn.load_demo": {"vi": "Mở Mối hàn Mẫu", "en": "Load Demo Weld"},
    "btn.merge_scans": {"vi": "Gộp File Quét", "en": "Merge Scans"},
    "btn.reset_zoom": {"vi": "Reset Zoom", "en": "Reset Zoom"},
    "btn.reset_zoom_all": {"vi": "Reset Zoom (A/B/C/S)", "en": "Reset Zoom (A/B/C/S)"},
    "tooltip.reset_zoom": {
        "vi": "Đưa khung nhìn A-Scan, B-Scan, C-Scan và S-Scan về tỷ lệ hiển thị đầy đủ (100%)",
        "en": "Reset A-Scan, B-Scan, C-Scan, and S-Scan viewports to full data range (100%)",
    },
    "card.gain": {"vi": "GAIN", "en": "GAIN"},
    "card.scan_pos": {"vi": "VỊ TRÍ QUÉT", "en": "SCAN POS"},
    "card.angle": {"vi": "GÓC TIA", "en": "ANGLE"},
    "lbl.layout": {"vi": "BỐ CỤC", "en": "LAYOUT"},
    "lbl.group": {"vi": "NHÓM (GROUP)", "en": "GROUP"},
    # --- Gates Ribbon ---
    "lbl.gate_a_extract": {
        "vi": "GATE A (Trích xuất C-Scan):",
        "en": "GATE A (C-Scan Extraction):",
    },
    "lbl.start_us": {"vi": "Bắt đầu (µs):", "en": "Start (µs):"},
    "lbl.length_us": {"vi": "Độ rộng (µs):", "en": "Length (µs):"},
    "lbl.threshold_pct": {"vi": "Ngưỡng (%):", "en": "Threshold (%):"},
    "lbl.cscan_mode": {"vi": "Chế độ C-Scan:", "en": "C-Scan Mode:"},
    "cscan_mode.peak": {"vi": "Biên độ Đỉnh (%)", "en": "Peak Amplitude (%)"},
    "cscan_mode.tof": {"vi": "Thời gian bay (µs)", "en": "Time of Flight (µs)"},
    # --- Display Ribbon ---
    "lbl.palette": {"vi": "Bảng màu:", "en": "Palette:"},
    "btn.load_pal": {"vi": "+ .pal", "en": "+ .pal"},
    "tooltip.load_pal": {
        "vi": "Nhập file bảng màu .pal tùy chỉnh (Evident OmniScan XML v2.0 hoặc JASC-PAL)",
        "en": "Import a custom .pal palette file (Evident OmniScan XML v2.0 or JASC-PAL)",
    },
    "btn.remove_pal": {"vi": "×", "en": "×"},
    "tooltip.remove_pal": {
        "vi": "Gỡ bỏ bảng màu .pal tùy chỉnh đang chọn",
        "en": "Remove the currently selected custom .pal palette",
    },
    "dlg.pal_title": {
        "vi": "Chọn file bảng màu .pal tùy chỉnh",
        "en": "Select Custom .pal Palette File",
    },
    "dlg.pal_err_title": {
        "vi": "Không thể nạp file bảng màu .pal",
        "en": "Cannot Load Custom .pal Palette",
    },
    "dlg.pal_err_msg": {
        "vi": "Lỗi đọc '{name}':\n{err}",
        "en": "Failed to parse '{name}':\n{err}",
    },
    "status.pal_loaded": {
        "vi": "Đã nạp bảng màu tùy chỉnh '{name}' từ {file}.",
        "en": "Loaded custom palette '{name}' from {file}.",
    },
    "status.pal_removed": {
        "vi": "Đã gỡ bảng màu tùy chỉnh '{name}'.",
        "en": "Removed custom palette '{name}'.",
    },
    "btn.merged_bscan_on": {"vi": "Merged B-Scan: BẬT", "en": "Merged B-Scan: ON"},
    "btn.merged_bscan_off": {"vi": "Merged B-Scan: TẮT", "en": "Merged B-Scan: OFF"},
    "btn.corrected_cscan_on": {"vi": "Corrected C-Scan: BẬT", "en": "Corrected C-Scan: ON"},
    "btn.corrected_cscan_off": {"vi": "Corrected C-Scan: TẮT", "en": "Corrected C-Scan: OFF"},
    "tooltip.corrected_cscan": {
        "vi": "Chuyển đổi giữa Uncorrected C-Scan (theo góc tia / VPA) và Corrected C-Scan (chiếu đúng vị trí khoảng cách theo trục Index V so với tâm mối hàn)",
        "en": "Switch between Uncorrected C-Scan (by beam angle / VPA) and Volume-Corrected C-Scan (projected onto true Index Axis V distance relative to weld centerline)",
    },
    "btn.weld_overlay_on": {"vi": "Lớp phủ Mối hàn: BẬT", "en": "Weld Bevel Overlay: ON"},
    "btn.weld_overlay_off": {"vi": "Lớp phủ Mối hàn: TẮT", "en": "Weld Bevel Overlay: OFF"},
    "btn.video_smooth_on": {"vi": "Video Smooth: BẬT", "en": "Video Smooth: ON"},
    "btn.video_smooth_off": {"vi": "Video Smooth: TẮT", "en": "Video Smooth: OFF"},
    "tooltip.video_smooth": {
        "vi": "Bật/tắt nội suy Bicubic khử răng cưa tự động & giữ mượt khi zoom sâu trên C-Scan, S-Scan và B-Scan — dữ liệu A-Scan và Gate A/B luôn giữ nguyên gốc",
        "en": "Toggle automatic anti-aliased & deep-zoom Bicubic interpolation on C-Scan, S-Scan & B-Scan — raw A-Scan and Gate A/B readouts remain untouched",
    },
    "lbl.smooth_model": {"vi": "Nội suy:", "en": "Model:"},
    "smooth_model.catmull_rom": {
        "vi": "Catmull-Rom (Clamp 4 điểm)",
        "en": "Catmull-Rom (4-pt Clamp)",
    },
    "smooth_model.bspline": {
        "vi": "Bicubic B-Spline (Sigg–Hadwiger)",
        "en": "Bicubic B-Spline (Sigg–Hadwiger)",
    },
    "tooltip.smooth_model": {
        "vi": "Chọn mô hình nội suy Bicubic:\n• Catmull-Rom (Clamp 4 điểm): bảo toàn biên độ đỉnh, kẹp [min, max] 4 điểm lân cận để chặn viền giả\n• Fast Bicubic B-Spline (Sigg–Hadwiger): nội suy C² siêu mượt, không vượt biên (overshoot)",
        "en": "Select Bicubic interpolation model:\n• Catmull-Rom (4-pt Clamp): exact peak fidelity with 4-neighbor [min, max] clamp blocking ringing/halos\n• Fast Bicubic B-Spline (Sigg–Hadwiger): ultra-smooth C² anti-aliasing with zero overshoot",
    },
    # --- Merge Ribbon ---
    "lbl.merge_banner": {
        "vi": "Không gian Gộp File Mối Hàn — Gộp nhiều file quét 2 phía (Skew 90°/270°) hoặc nối tiếp (Scan Offset, Đảo chiều) và xuất chuẩn mở NDE Open File Format v4.4.0.",
        "en": "Weld File Merge Workspace — Combine dual-sided scans (Skew 90°/270°) or stitch sequential passes (Scan Offset, Reverse) and export strict NDE Open File Format v4.4.0.",
    },
    "btn.back_analysis": {"vi": "← Quay về Phân tích A-B-C-S", "en": "← Back to A-B-C-S Analysis"},
    # --- Right Readout Strip ---
    "ro.scan": {"vi": "VỊ TRÍ QUÉT", "en": "SCAN"},
    "ro.amp": {"vi": "A% (GATE A)", "en": "A% (GATE A)"},
    "ro.da1": {"vi": "DA1 (ĐỘ SÂU)", "en": "DA1 (DEPTH)"},
    "ro.pa1": {"vi": "PA1 (ĐƯỜNG ÂM)", "en": "PA1 (PATH)"},
    "ro.sa1": {"vi": "SA1 (BỀ MẶT)", "en": "SA1 (SURF)"},
    "ro.angle": {"vi": "GÓC TIA", "en": "ANGLE"},
    "ro.status": {"vi": "TRẠNG THÁI", "en": "DATA STATUS"},
    "status.valid": {"vi": "HỢP LỆ", "en": "VALID"},
    "status.no_data": {"vi": "KHÔNG DỮ LIỆU", "en": "NO DATA"},
    "status.saturated": {"vi": "BÃO HÒA", "en": "SATURATED"},
    "status.no_sync": {"vi": "MẤT ĐỒNG BỘ", "en": "NO SYNC"},
    # --- Setup & Properties Inspector ---
    "insp.header": {"vi": "THANH TRA THÔNG SỐ & CẤU HÌNH", "en": "SETUP & PROPERTIES INSPECTOR"},
    "insp.tab_params": {"vi": "Thông số NDT", "en": "NDT Parameters"},
    "insp.tab_json": {"vi": "JSON gốc", "en": "Raw JSON"},
    "insp.col_param": {"vi": "Thông số", "en": "Parameter"},
    "insp.col_value": {"vi": "Giá trị", "en": "Value"},
    "insp.sec1": {"vi": "1. File & Chuẩn NDE", "en": "1. File & NDE Standard"},
    "insp.sec2": {"vi": "2. Vật kiểm & Mối hàn", "en": "2. Specimen & Weld"},
    "insp.sec3": {"vi": "3. Đầu dò & Nêm", "en": "3. Probes & Wedges"},
    "insp.sec4": {"vi": "4. Lưới Quét (Scan Grid)", "en": "4. Data Mappings & Scan Grid"},
    "insp.sec5": {"vi": "5. Nhóm Dữ liệu (Groups)", "en": "5. Data Groups"},
    "insp.file_name": {"vi": "Tên file", "en": "File Name"},
    "insp.file_size": {"vi": "Dung lượng", "en": "File Size"},
    "insp.nde_ver": {"vi": "Phiên bản NDE", "en": "NDE Version"},
    "insp.val_44": {"vi": "Kiểm định 4.4.0", "en": "4.4.0 Validation"},
    "insp.val_ok": {"vi": "Hợp lệ (NDE 4.4.0)", "en": "Valid (NDE 4.4.0)"},
    "insp.val_upgrade": {"vi": "Cần nâng cấp ({n} mục)", "en": "Upgradeable ({n} items)"},
    "insp.priv_grp": {"vi": "Nhóm /Private", "en": "/Private Group"},
    "insp.priv_yes": {"vi": "Có ({name})", "en": "Present ({name})"},
    "insp.priv_no": {"vi": "Không (Chỉ chuẩn mở Public)", "en": "None (Open Public Only)"},
    "insp.scenario": {"vi": "Kịch bản (Scenario)", "en": "Scenario"},
    "insp.created_by": {"vi": "Phần mềm tạo", "en": "Created By"},
    "insp.modified_by": {"vi": "Chỉnh sửa bởi", "en": "Modified By"},
    "insp.created_date": {"vi": "Ngày tạo", "en": "Creation Date"},
    "insp.methods": {"vi": "Phương pháp", "en": "Methods"},
    "insp.geometry": {"vi": "Hình học", "en": "Geometry"},
    "insp.thickness": {"vi": "Bề dày (T)", "en": "Thickness (T)"},
    "insp.od": {"vi": "Đường kính ngoài (OD)", "en": "Outer Diameter (OD)"},
    "insp.vl": {"vi": "Vận tốc dọc (VL)", "en": "Longitudinal Vel (VL)"},
    "insp.vs": {"vi": "Vận tốc ngang (VS)", "en": "Shear Velocity (VS)"},
    "insp.weld_profile": {"vi": "Biên dạng mối hàn", "en": "Weld Profile"},
    "insp.bevel_angle": {"vi": "Góc vát", "en": "Bevel Angle"},
    "insp.land": {"vi": "Chân vát (Land)", "en": "Root Face (Land)"},
    "insp.haz": {"vi": "Vùng ảnh hưởng nhiệt", "en": "HAZ Width"},
    "insp.probe": {"vi": "Đầu dò #{id}", "en": "Probe #{id}"},
    "insp.elements_pitch": {"vi": "Số biến tử / Bước", "en": "Elements / Pitch"},
    "insp.wedge": {"vi": "Nêm #{id}", "en": "Wedge #{id}"},
    "insp.v_skew": {"vi": "Vị trí (V / Skew)", "en": "Position (V / Skew)"},
    "insp.strategy": {"vi": "Chiến lược #{id}", "en": "Mapping #{id}"},
    "insp.axis": {"vi": "Trục {axis}", "en": "Axis {axis}"},
    "insp.sampling": {"vi": "Tần số lấy mẫu", "en": "Digitizing Freq"},
    "insp.rectification": {"vi": "Chỉnh lưu", "en": "Rectification"},
    "insp.json_v3_hdr": {
        "vi": "=== /Domain/Setup (NDE v3.x — Tóm tắt) ===",
        "en": "=== /Domain/Setup (NDE v3.x — Summary) ===",
    },
    "insp.json_v4_hdr": {
        "vi": "=== /Public/Setup (Tóm tắt) ===",
        "en": "=== /Public/Setup (Summary) ===",
    },
    # --- Analysis Views Axes & Headers ---
    "axis.scan_mm": {"vi": "Vị trí quét (mm)", "en": "Scan Position (mm)"},
    "axis.depth_mm": {"vi": "Độ sâu (mm)", "en": "Depth (mm)"},
    "axis.sound_path_mm": {"vi": "Đường âm PA (mm)", "en": "Sound Path (mm)"},
    "axis.depth_w_mm": {"vi": "Độ sâu W (mm)", "en": "Depth W (mm)"},
    "axis.time_us": {"vi": "Thời gian (µs)", "en": "Time (µs)"},
    "axis.amp_pct": {"vi": "Biên độ (%)", "en": "Amplitude (%)"},
    "axis.index_v_weld": {
        "vi": "Tọa độ V — Tâm mối hàn = 0 (mm)",
        "en": "Index V — Weld Center = 0 (mm)",
    },
    "axis.index_v_cscan": {
        "vi": "Trục Index V (mm) [Tâm=0]",
        "en": "Index Axis V (mm) [WC=0]",
    },
    "axis.beam_angle": {"vi": "Góc tia (°)", "en": "Beam Angle (°)"},
    "axis.index_v_mm": {"vi": "Trục chỉ số V (mm)", "en": "Index V (mm)"},
    "axis.offset_u_mm": {"vi": "Độ lệch U (mm)", "en": "Offset U (mm)"},
    "axis.beam_num": {"vi": "Tia số (#)", "en": "Beam #"},
    "axis.channel": {"vi": "Kênh", "en": "Channel"},
    "view.cscan_default": {"vi": "C-SCAN (Bản đồ mối hàn / Chiếu bằng)", "en": "C-SCAN (Weld Map / Top View)"},
    "view.bscan_default": {"vi": "B-SCAN (Mặt cắt dọc)", "en": "B-SCAN (Side View)"},
    "view.sscan_default": {"vi": "S-SCAN (Mặt cắt ngang)", "en": "S-SCAN (End View)"},
    "view.ascan_default": {"vi": "A-SCAN (Dạng sóng đứng)", "en": "A-SCAN (Vertical Waveform)"},
    "view.cscan_info": {"vi": "Chiều dài: {length:.1f} mm  |  Mất tín hiệu: {dropouts}", "en": "Length: {length:.1f} mm  |  Drop-outs: {dropouts}"},
    "view.bscan_merged": {"vi": "Merged B-Scan (TrueDepth)", "en": "Merged B-Scan (TrueDepth)"},
    "view.bscan_merged_sp": {"vi": "Merged B-Scan (Đường âm PA)", "en": "Merged B-Scan (Sound Path)"},
    "view.bscan_single": {"vi": "Tia đơn {angle:.1f}°", "en": "Single Beam {angle:.1f}°"},
    "view.bscan_range": {"vi": "Khoảng quét: {s0:.0f}–{s1:.0f} mm", "en": "Range: {s0:.0f}–{s1:.0f} mm"},
    "view.ascan_scan": {"vi": "Quét: {scan:.1f} mm{note}", "en": "Scan: {scan:.1f} mm{note}"},
    "view.no_data_tag": {"vi": "  [KHÔNG DỮ LIỆU]", "en": "  [NO DATA]"},
    "view.smooth_tag": {"vi": " [CR]", "en": " [CR]"},
    "view.smooth_tag_cr": {"vi": " [CR]", "en": " [CR]"},
    "view.smooth_tag_bs": {"vi": " [BS]", "en": " [BS]"},
    # --- Settings Dialog ---
    "settings.title": {
        "vi": "Cài đặt Hiển thị & Nội suy — OpenNDE Studio",
        "en": "Display & Interpolation Settings — OpenNDE Studio",
    },
    "settings.section_smooth": {
        "vi": "NỘI SUY LÀM MỊN & KHỬ RĂNG CƯA (C-SCAN, S-SCAN, B-SCAN)",
        "en": "ANTI-ALIASING & DEEP-ZOOM INTERPOLATION (C-SCAN, S-SCAN, B-SCAN)",
    },
    "settings.chk_enable": {
        "vi": "Bật Video Smooth (tự động khử răng cưa & giữ mượt khi zoom sâu)",
        "en": "Enable Video Smooth (automatic anti-aliasing & deep-zoom smoothness)",
    },
    "settings.model_cr_title": {
        "vi": "Bicubic Catmull-Rom + Kẹp 4 điểm lân cận [min, max] (Khuyến nghị)",
        "en": "Bicubic Catmull-Rom + 4-Neighbor [min, max] Clamp (Recommended)",
    },
    "settings.model_cr_desc": {
        "vi": "Nội suy đi qua chính xác các điểm mẫu gốc (bảo toàn 100% biên độ đỉnh khuyết tật), đồng thời kẹp chặt giá trị trong đoạn [min, max] của 4 điểm lân cận bao quanh để chặn hoàn toàn viền giả (ringing/halo) quanh xung mạnh.",
        "en": "Exact interpolating bicubic spline preserving raw defect peak maxima with strict clamping to the enclosing 4-neighbor [min, max] cell to eliminate ringing and false halos around sharp echoes.",
    },
    "settings.model_bs_title": {
        "vi": "Fast Bicubic B-Spline (Sigg & Hadwiger — 4-Bilinear Fetch)",
        "en": "Fast Bicubic B-Spline (Sigg & Hadwiger — 4-Bilinear Fetch)",
    },
    "settings.model_bs_desc": {
        "vi": "Nội suy B-Spline bậc 3 theo công thức nhanh Sigg & Hadwiger (GPU Gems 2). Trọng số dương hoàn toàn (C²-smooth) giúp khử răng cưa mượt nhất khi phóng to sâu và không bao giờ vượt biên (overshoot).",
        "en": "Exact cubic B-spline using Sigg & Hadwiger's weighted 4-bilinear-fetch formulation (GPU Gems 2). Strictly non-negative convex weights yield ultra-smooth C² deep zoom with zero overshoot.",
    },
    "settings.note_ascan": {
        "vi": "Lưu ý: Cài đặt nội suy chỉ áp dụng cho hiển thị hình ảnh 2D (C-Scan, S-Scan, B-Scan). Dạng sóng A-Scan và kết quả đo Gate A/B luôn sử dụng 100% dữ liệu siêu âm gốc chưa biến đổi.",
        "en": "Note: Interpolation applies only to 2D imaging views (C-Scan, S-Scan, B-Scan). A-Scan waveforms and Gate A/B numerical readouts always remain 100% raw unmodified ultrasonic data.",
    },
    "settings.btn_apply": {"vi": "Áp dụng", "en": "Apply"},
    "settings.btn_cancel": {"vi": "Hủy", "en": "Cancel"},
    # --- Status Bar & Dialogs ---
    "status.ready": {
        "vi": "Sẵn sàng — Mở file .nde (v3.0–v4.4.0) hoặc nhấn 'Mở Mối hàn Mẫu' để bắt đầu.",
        "en": "Ready — Open any .nde file (v3.0–v4.4.0) or click 'Load Demo Weld' to start.",
    },
    "status.frame": {
        "vi": "Khung {idx}/{total}  |  Quét: {scan:.1f} mm  |  Gate A: {amp:.1f}% @ DA1={da1:.2f} mm  |  Nhóm: {mode}",
        "en": "Frame {idx}/{total}  |  Scan: {scan:.1f} mm  |  Gate A: {amp:.1f}% @ DA1={da1:.2f} mm  |  Active: {mode}",
    },
    "dlg.open_title": {
        "vi": "Mở file dữ liệu NDE Open File Format (.nde)",
        "en": "Open NDE Open File Format File (.nde)",
    },
    "dlg.open_err_title": {"vi": "Không thể mở file .nde", "en": "Cannot Open .nde File"},
    "dlg.open_err_msg": {"vi": "Lỗi đọc '{name}':\n{err}", "en": "Failed to read '{name}':\n{err}"},
    # --- Merge Workspace ---
    "merge.btn_add": {"vi": "+ Thêm File (.nde)", "en": "+ Add Files (.nde)"},
    "merge.btn_demo_dual": {"vi": "Mẫu 2 Phía (90° && 270°)", "en": "Demo Dual-Sided (90° && 270°)"},
    "merge.btn_demo_seq": {"vi": "Mẫu Nối tiếp (2-Pass)", "en": "Demo Sequential (2-Pass)"},
    "merge.btn_same_start": {"vi": "Cùng điểm đầu", "en": "Align Same Start"},
    "merge.btn_chain": {"vi": "Xếp nối tiếp", "en": "Chain End-to-End"},
    "merge.btn_auto_align": {"vi": "Tự căn chỉnh", "en": "Auto-Align"},
    "merge.btn_remove": {"vi": "Xóa", "en": "Remove"},
    "merge.t1_title": {
        "vi": "1. Danh sách File Quét (Mặc định cùng điểm bắt đầu — Chỉnh Skew (°) cho quét 2 phía hoặc Scan Offset để nối tiếp)",
        "en": "1. Scan Segments Queue (Default same start — Edit Skew (°) for dual-sided or Scan Offset to chain sequentially)",
    },
    "merge.t2_title": {
        "vi": "2. Trục Tọa độ C-Scan && Vùng Chồng lấn (Căn chỉnh tọa độ các lần quét / phía quét)",
        "en": "2. C-Scan Alignment && Overlap Timeline (Coordinate alignment across passes / sides)",
    },
    "merge.t3_title": {
        "vi": "3. Xem trước Mối hàn Sau Gộp (C-Scan Hợp nhất && Mặt cắt S-Scan Đồng thời 2 Phía)",
        "en": "3. Live Merged Weld Preview (Unified C-Scan && Simultaneous Dual-Sided S-Scan)",
    },
    "merge.col_idx": {"vi": "#", "en": "#"},
    "merge.col_file": {"vi": "Tên File", "en": "File Name"},
    "merge.col_range": {"vi": "Khoảng hiệu dụng (mm)", "en": "Effective Range (mm)"},
    "merge.col_offset": {"vi": "Scan Offset (mm)", "en": "Scan Offset (mm)"},
    "merge.col_skew": {"vi": "Góc Skew (°)", "en": "Skew (°)"},
    "merge.col_rev": {"vi": "Đảo chiều quét", "en": "Reverse Scan"},
    "merge.col_fmt": {"vi": "Định dạng", "en": "Format"},
    "merge.col_status": {"vi": "Nhóm xuất / Trạng thái", "en": "Output Group / Status"},
    "merge.side_title": {"vi": "CẤU HÌNH GỘP & XUẤT FILE", "en": "MERGE SETTINGS & EXPORT"},
    "merge.lbl_strategy": {"vi": "Chế độ gộp file:", "en": "Merge Strategy:"},
    "merge.mode_auto": {
        "vi": "Tự động: Gộp 2 phía theo Skew (Mặc định)",
        "en": "Auto: Dual-Sided by Skew (Default)",
    },
    "merge.mode_sep": {
        "vi": "Tách Group riêng (Mỗi file 1 Group)",
        "en": "Separate Groups (1 Group per File)",
    },
    "merge.mode_stitch": {
        "vi": "Nối tiếp thành 1 Group duy nhất",
        "en": "Stitch Single Group (End-to-End)",
    },
    "merge.lbl_overlap": {
        "vi": "Xử lý vùng chồng lấn (cùng Group):",
        "en": "Overlap Mode (Same Group):",
    },
    "merge.ov_cut": {"vi": "Điểm cắt sạch (Cut Point)", "en": "Cut Point (Clean Seam)"},
    "merge.ov_valid": {
        "vi": "Ưu tiên dữ liệu hợp lệ (Bù dropout)",
        "en": "Valid Data Priority (Fill Dropouts)",
    },
    "merge.ov_max": {"vi": "Biên độ cực đại (Max Peak)", "en": "Max Peak Envelope"},
    "merge.chk_gain": {"vi": "Tự động bù chênh lệch Gain (dB)", "en": "Auto Gain Compensation (dB)"},
    "merge.chk_priv": {
        "vi": "Giữ nguyên nhóm /Private (Pass-Through)",
        "en": "Preserve /Private Group (Pass-Through)",
    },
    "merge.lbl_summary": {"vi": "Tóm tắt Mối hàn sau Gộp", "en": "Merged Weld Summary"},
    "merge.btn_export": {"vi": "Xuất File .NDE Đã Gộp (v4.4.0)", "en": "Export Merged .NDE (v4.4.0)"},
    "merge.timeline_x": {
        "vi": "Tọa độ Quét Hợp nhất (mm)",
        "en": "Unified Weld Scan Coordinate (mm)",
    },
    "merge.timeline_y": {"vi": "Lần quét", "en": "Scan Pass"},
    "merge.preview_x": {"vi": "Vị trí Mối hàn Sau Gộp (mm)", "en": "Merged Weld Position (mm)"},
    "merge.preview_y": {"vi": "Nhóm xuất", "en": "Output Groups"},
    # --- About Dialog ---
    "about.subtitle": {
        "vi": "Phần mềm phân tích, trực quan hóa & gộp dữ liệu siêu âm mối hàn theo chuẩn mở NDE Open File Format v{ver}",
        "en": "Open-source ultrasonic weld inspection, visualization & multi-file merge software for Evident NDE Open File Format v{ver}",
    },
    "about.tab_overview": {"vi": "Giới thiệu && VISCO", "en": "Overview && VISCO"},
    "about.tab_license": {"vi": "Bản quyền && Notice", "en": "License && Notice"},
    "about.tab_oss": {"vi": "Thư viện OSS (LGPLv3)", "en": "Third-Party OSS (LGPLv3)"},
    "about.btn_close": {"vi": "Đóng", "en": "Close"},
}


class _I18nManager(QObject):
    """Global Qt signal hub for instant VI <-> EN live UI retranslation."""

    language_changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._lang: str = "vi"

    @property
    def language(self) -> str:
        return self._lang

    def set_language(self, lang: str) -> None:
        norm = "en" if str(lang).lower().startswith("en") else "vi"
        if norm != self._lang:
            self._lang = norm
            self.language_changed.emit(norm)

    def translate(self, key: str, **kwargs: object) -> str:
        entry = _TRANSLATIONS.get(key)
        if entry is None:
            text = key
        else:
            text = entry.get(self._lang) or entry.get("en") or key
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text


i18n = _I18nManager()


def get_language() -> str:
    return i18n.language


def set_language(lang: str) -> None:
    i18n.set_language(lang)


def tr(key: str, **kwargs: object) -> str:
    return i18n.translate(key, **kwargs)
