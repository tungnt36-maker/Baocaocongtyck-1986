# Tự tóm tắt báo cáo CTCK – hướng dẫn nhanh

## Có gì mới
| File | Việc |
|---|---|
| `tom_tat_bao_cao.py` | Đọc `reports.json` → tải PDF/trang báo cáo → trích chữ → tóm tắt → ghi `tom_tat.json` + dựng `tom_tat.html` |
| `.github/workflows/tom_tat.yml` | Tự chạy trên GitHub ngay sau mỗi lần quét báo cáo (5 lần/ngày) + 2 lần dự phòng + nút bấm tay |
| `requirements.txt` | Thêm `pymupdf` (đọc PDF 2 cột đúng thứ tự) |

Trang xem: `https://<tài-khoản>.github.io/<kho>/tom_tat.html` (trang chính `index.html` có thêm nút tím **📝 Xem tóm tắt báo cáo** ở góc phải dưới).

Bấm vào báo cáo bất kỳ (mới hay cũ) → mở bảng tóm tắt:
- **Định giá & khuyến nghị**: khuyến nghị, giá mục tiêu, giá lúc ra báo cáo, % tiềm năng, phương pháp định giá, nhận xét của CTCK
- **Kết luận + ý chính** · nhận định chung ▲ Tích cực / ■ Trung tính / ▼ Tiêu cực
- **Kết quả kinh doanh & lợi nhuận** · **Hiện trạng** · **Khó khăn & rủi ro** · **Yếu tố tác động** · **Triển vọng** · **Dự án sắp làm** · **Tin mới**
- **Các báo cáo khác cùng mã** (CTCK nào, khuyến nghị gì, giá mục tiêu bao nhiêu) → bấm để so sánh

Lọc theo mã / CTCK / loại (doanh nghiệp, ngành, vĩ mô) / 7–30–90 ngày / tích cực – tiêu cực. Gõ `tom_tat.html?ma=HPG` để mở thẳng một mã.

## Cài lên GitHub (1 lần)
1. Chép 2 file `tom_tat_bao_cao.py` và `.github/workflows/tom_tat.yml` vào kho, thay `requirements.txt`.
2. (Nên làm) Thêm khoá AI để tóm tắt hay hơn: **Settings → Secrets and variables → Actions → New repository secret**
   - `GEMINI_API_KEY` – lấy miễn phí tại aistudio.google.com (Get API key). Có nhiều khoá thì dán tất cả, mỗi khoá 1 dòng – khoá nào hết lượt sẽ tự chuyển khoá khác, **hoặc**
   - `ANTHROPIC_API_KEY` (Claude), **hoặc** `OPENAI_API_KEY` (+ biến `OPENAI_BASE_URL`, `OPENAI_MODEL` nếu dùng DeepSeek/Groq/OpenRouter).
   - Muốn đổi model: tab **Variables** đặt `GEMINI_MODEL` / `ANTHROPIC_MODEL` / `OPENAI_MODEL`.
3. Tab **Actions → Tu tom tat bao cao → Run workflow** để chạy lần đầu (có ô nhập số lượng, mã, làm lại).

Không có khoá AI vẫn chạy: chương trình tự chọn câu quan trọng theo từ khoá + số liệu (miễn phí, kém mượt hơn).
Thêm khoá sau cũng được – các bản tóm tắt cũ sẽ được AI làm lại dần.

Mỗi lần chạy làm tối đa 60 báo cáo (mới nhất trước), nên kho ~1.200 báo cáo cũ sẽ xong sau khoảng 4 ngày. Muốn nhanh: Run workflow với số lượng 300.

## Chạy trên máy (Windows)
```
pip install -r requirements.txt
python -m playwright install chromium
python tom_tat_bao_cao.py                 # làm 60 báo cáo mới, tự mở trang xem
python tom_tat_bao_cao.py --ma HPG,FPT    # chỉ các mã này
python tom_tat_bao_cao.py --ngay 7        # chỉ báo cáo 7 ngày gần đây
python tom_tat_bao_cao.py --file x.pdf    # tóm tắt thử 1 file PDF
python tom_tat_bao_cao.py --every 120     # chạy lặp mỗi 120 phút
```
Đặt khoá AI trên máy: `set GEMINI_API_KEY=...` (cmd) trước khi chạy.

## Lưu ý
- Báo cáo cần đăng nhập (một số VCBS, Agriseco) hoặc PDF dạng ảnh scan sẽ hiện "Chưa đọc được" kèm lý do + link mở báo cáo gốc; chương trình thử lại tối đa 3 lần, cách nhau 1 ngày.
- Tóm tắt máy có thể sai số – luôn kiểm tra lại số liệu trong báo cáo gốc trước khi ra quyết định đầu tư.
