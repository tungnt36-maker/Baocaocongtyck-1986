# -*- coding: utf-8 -*-
"""
TÓM TẮT BÁO CÁO PHÂN TÍCH CTCK  –  tự tải, tự đọc, tự tóm tắt
==============================================================

Đọc danh sách báo cáo mà bao_cao_ctck.py đã quét (reports.json), tải từng file
PDF / trang báo cáo về, trích chữ, rồi tóm tắt thành các mục:

  • Kết luận nhanh + 3–5 ý chính
  • Định giá & khuyến nghị (giá mục tiêu, giá hiện tại, upside, phương pháp, nhận xét của CTCK)
  • Kết quả kinh doanh / lợi nhuận (gần nhất + dự phóng)
  • Hiện trạng doanh nghiệp
  • Khó khăn & rủi ro
  • Yếu tố tác động / động lực
  • Triển vọng – xu hướng sắp tới (tích cực / tiêu cực)
  • Dự án – kế hoạch sắp làm
  • Tin mới / sự kiện đáng chú ý
  • Nhận định chung: Tích cực / Trung tính / Tiêu cực

Kết quả ghi vào tom_tat.json (kho tóm tắt, chạy lại chỉ làm báo cáo mới) và
tom_tat.html (trang xem: bấm vào báo cáo nào – mới hay cũ – là ra tóm tắt).

Cách tóm tắt
------------
  1. Có khoá AI (đặt biến môi trường) -> AI đọc và viết tóm tắt (tốt nhất):
       GEMINI_API_KEY      (Google AI Studio – có gói miễn phí)   [GEMINI_MODEL]
       ANTHROPIC_API_KEY   (Claude)                                [ANTHROPIC_MODEL]
       OPENAI_API_KEY      (+ OPENAI_BASE_URL nếu dùng DeepSeek/Groq/OpenRouter…) [OPENAI_MODEL]
  2. Không có khoá -> tự tóm tắt bằng luật (chọn câu theo từ khoá + số liệu),
     vẫn chạy được, miễn phí, nhưng kém mượt hơn AI.
  Khi sau này thêm khoá AI, các báo cáo đã tóm tắt bằng luật sẽ được AI làm lại dần.

Chạy
----
  python tom_tat_bao_cao.py                  # tóm tắt tối đa 60 báo cáo mới, mở trang xem
  python tom_tat_bao_cao.py --so-luong 200   # làm nhiều hơn mỗi lần
  python tom_tat_bao_cao.py --ma HPG,FPT     # chỉ làm các mã này
  python tom_tat_bao_cao.py --chi-html       # không tải gì, chỉ dựng lại trang xem
  python tom_tat_bao_cao.py --lam-lai        # tóm tắt lại tất cả
  python tom_tat_bao_cao.py --file a.pdf     # tóm tắt thử 1 file PDF trên máy, in ra màn hình
  python tom_tat_bao_cao.py --no-open        # không tự mở trình duyệt (dùng trên GitHub Actions)

Không có reports.json bên cạnh thì tự tải từ kho GitHub (--kho chủ/kho).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
import unicodedata
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import requests
from bs4 import BeautifulSoup

# ----------------------------------------------------------------------------
# 0. CẤU HÌNH
# ----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
REPORTS_FILE = BASE_DIR / "reports.json"
DB_FILE = BASE_DIR / "tom_tat.json"
HTML_FILE = BASE_DIR / "tom_tat.html"
INDEX_FILE = BASE_DIR / "index.html"
LOG_FILE = BASE_DIR / "nhat_ky_tom_tat.txt"
DEFAULT_REPO = "tungnt36-maker/Baocaocongtyck-1986"

MAX_PAGES = 14            # số trang PDF đọc tối đa (ý chính luôn nằm ở các trang đầu)
MAX_CHARS_AI = 30000      # số ký tự gửi cho AI
MIN_TEXT = 600            # ít hơn số này coi như không đọc được
TIMEOUT = 45
WORKERS = 4               # số báo cáo tải cùng lúc
SUMMARY_VERSION = 3       # đổi khi đổi cách tóm tắt -> tóm tắt lại

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
           "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8"}

KIND_NAME = {None: "Doanh nghiệp", "": "Doanh nghiệp", "nganh": "Ngành", "vm": "Vĩ mô"}

SECTIONS = [  # (khoá, tên hiện trên trang)
    ("loi_nhuan", "Kết quả kinh doanh & lợi nhuận"),
    ("hien_tai", "Hiện trạng doanh nghiệp"),
    ("kho_khan", "Khó khăn & rủi ro"),
    ("tac_dong", "Yếu tố tác động"),
    ("trien_vong", "Triển vọng – xu hướng sắp tới"),
    ("du_an", "Dự án – kế hoạch sắp làm"),
    ("tin_moi", "Tin mới / sự kiện"),
]


def log(*a):
    msg = " ".join(str(x) for x in a)
    print(msg, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%H:%M:%S} {msg}\n")
    except Exception:
        pass


# ----------------------------------------------------------------------------
# 1. ĐỌC DANH SÁCH BÁO CÁO
# ----------------------------------------------------------------------------
def load_reports(repo: str) -> dict:
    if REPORTS_FILE.exists():
        return json.loads(REPORTS_FILE.read_text(encoding="utf-8"))["reports"]
    for br in ("main", "master"):
        u = f"https://raw.githubusercontent.com/{repo}/{br}/reports.json"
        try:
            r = requests.get(u, timeout=60)
            if r.ok:
                log(f"Tải danh sách báo cáo từ {u}")
                return r.json()["reports"]
        except Exception as e:
            log("  lỗi tải", u, e)
    sys.exit("Không có reports.json (chạy bao_cao_ctck.py trước, hoặc dùng --kho chủ/kho).")


def load_db() -> dict:
    if DB_FILE.exists():
        try:
            return json.loads(DB_FILE.read_text(encoding="utf-8"))
        except Exception:
            log("tom_tat.json hỏng -> làm lại từ đầu")
    return {"summaries": {}}


def save_db(db: dict):
    tmp = DB_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DB_FILE)


def merge_db(file: str):
    """Gộp tom_tat.json của 1 lần chạy khác vào bản hiện tại: mỗi báo cáo giữ bản tốt hơn
    (có tóm tắt > lỗi; cùng loại thì bản mới hơn). Dùng khi 2 lần chạy đẩy lên gần nhau."""
    db = load_db()
    try:
        other = json.loads(Path(file).read_text(encoding="utf-8"))
    except Exception as e:
        log("Không gộp được", file, e)
        return
    S = db.setdefault("summaries", {})
    n = 0
    for k, v in (other.get("summaries") or {}).items():
        cur = S.get(k)
        if cur is None:
            S[k] = v; n += 1
            continue
        rank = lambda x: (0 if x.get("error") else 1, 1 if x.get("ai") else 0, x.get("done") or "")
        if rank(v) > rank(cur):
            S[k] = v; n += 1
    db["updated"] = datetime.now().strftime("%H:%M %d/%m/%Y")
    save_db(db)
    log(f"Đã gộp {n} bản tóm tắt từ {file}")


JUNK_LINK = re.compile(
    r"ruiro|rui-ro|rủi ro|disclaimer|dieu-?khoan|điều khoản|congbo|cong-bo|chinh.?sach|chính sách|"
    r"du.?lieu.?ca.?nhan|dữ liệu cá nhân|bao-?mat|privacy|bieu-?phi|huong-?dan|terms", re.I)


def doc_urls(r: dict) -> list[str]:
    """Các link có thể là đúng file/trang của báo cáo (bỏ trang danh sách chung, file rác)."""
    out = []
    for k in ("pdf_url", "open_url", "doc", "detail", "url"):
        u = r.get(k)
        if u and u != r.get("list") and "#" not in u and not JUNK_LINK.search(u) and u not in out:
            out.append(u)
    return out


def doc_url(r: dict) -> str | None:
    u = doc_urls(r)
    return u[0] if u else None


# ----------------------------------------------------------------------------
# 2. TẢI & TRÍCH CHỮ
# ----------------------------------------------------------------------------
SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def pdf_text(data: bytes) -> tuple[str, int]:
    """Trích chữ PDF. Ưu tiên PyMuPDF (giữ đúng thứ tự cột), dự phòng pdfplumber."""
    try:
        import pymupdf  # type: ignore
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError:
            pymupdf = None
    if pymupdf is not None:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
            pages = []
            for i, p in enumerate(doc):
                if i >= MAX_PAGES:
                    break
                blocks = p.get_text("blocks", sort=True)
                pages.append("\n\n".join(b[4].strip() for b in blocks if b[6] == 0 and b[4].strip()))
            return "\n\n<<<TRANG>>>\n\n".join(pages), len(doc)
        except Exception as e:
            log("   PyMuPDF lỗi:", e)
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = [(p.extract_text() or "") for p in pdf.pages[:MAX_PAGES]]
        return "\n\n<<<TRANG>>>\n\n".join(pages), len(pdf.pages)


def html_text(html: str, base: str, ticker: str = "") -> tuple[str, str | None]:
    """Trả (chữ bài viết, link PDF đính kèm nếu có – ưu tiên file có mã cổ phiếu)."""
    soup = BeautifulSoup(html, "lxml")
    pdfs = []
    for a in soup.find_all("a", href=True):
        h = a["href"].strip()
        if re.search(r"\.pdf(\?|$)", h, re.I) and not JUNK_LINK.search(h + " " + a.get_text(" ")):
            pdfs.append(urljoin(base, h))
    pdfs.sort(key=lambda u: 0 if ticker and ticker.lower() in u.lower() else 1)
    pdf = pdfs[0] if pdfs else None
    for t in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        t.decompose()
    best, best_len = None, 0
    for node in soup.find_all(["article", "main", "div", "section"]):
        ps = node.find_all(["p", "li"], recursive=True)
        n = sum(len(p.get_text(" ", strip=True)) for p in ps)
        # khối nhiều chữ nhất nhưng không phải cả trang
        if n > best_len and len(node.find_all("a")) < 60:
            best, best_len = node, n
    node = best or soup.body or soup
    parts = [p.get_text(" ", strip=True) for p in node.find_all(["h1", "h2", "h3", "p", "li"])]
    return "\n".join(x for x in parts if x), pdf


def fetch_with_browser(url: str) -> tuple[bytes | None, str | None]:
    """Trang cần chạy JavaScript (Vietcap…): mở bằng Playwright nếu có."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, None
    got = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            ctx = b.new_context(user_agent=UA, locale="vi-VN", accept_downloads=True)
            page = ctx.new_page()

            def on_resp(resp):
                try:
                    ct = resp.headers.get("content-type", "")
                    if "pdf" in ct and "pdf" not in got:
                        got["pdf"] = resp.body()
                except Exception:
                    pass
            page.on("response", on_resp)
            page.goto(url, timeout=60000, wait_until="domcontentloaded")
            page.wait_for_timeout(5000)
            if "pdf" not in got:
                # có nút tải / xem PDF thì bấm thử
                for sel in ["a[href*='.pdf']", "text=Tải xuống", "text=Tải về", "text=Download",
                            "text=Xem báo cáo", "text=Xem PDF"]:
                    try:
                        el = page.locator(sel).first
                        if el.count():
                            href = el.get_attribute("href")
                            if href and ".pdf" in href.lower():
                                r = SESSION.get(urljoin(url, href), timeout=TIMEOUT)
                                if r.ok and r.content[:4] == b"%PDF":
                                    got["pdf"] = r.content
                                    break
                            with page.expect_download(timeout=8000) as dl:
                                el.click()
                            got["pdf"] = Path(dl.value.path()).read_bytes()
                            break
                    except Exception:
                        continue
            html = page.content()
            b.close()
            return got.get("pdf"), html
    except Exception as e:
        log("   Playwright lỗi:", str(e)[:150])
        return got.get("pdf"), None


def get_text(url: str, ticker: str = "") -> dict:
    """Tải 1 báo cáo -> {'text', 'pages', 'from'} hoặc {'error'}."""
    try:
        r = SESSION.get(url, timeout=TIMEOUT, allow_redirects=True)
    except Exception as e:
        r, err = None, f"không tải được: {type(e).__name__}"
    else:
        err = None if r.ok else f"HTTP {r.status_code}"
    if r is not None and r.ok:
        ct = r.headers.get("content-type", "").lower()
        if r.content[:4] == b"%PDF" or "pdf" in ct:
            t, n = pdf_text(r.content)
            if len(t.strip()) >= MIN_TEXT:
                return {"text": t, "pages": n, "from": "pdf"}
            err = "PDF dạng ảnh (không có chữ)"
        else:
            r.encoding = r.apparent_encoding if not r.encoding or r.encoding.lower() == "iso-8859-1" else r.encoding
            text, pdf = html_text(r.text, r.url, ticker)
            if pdf:
                try:
                    pr = SESSION.get(pdf, timeout=TIMEOUT)
                    if pr.ok and pr.content[:4] == b"%PDF":
                        t, n = pdf_text(pr.content)
                        if len(t.strip()) >= MIN_TEXT:
                            return {"text": t, "pages": n, "from": "pdf", "pdf": pdf}
                except Exception:
                    pass
            if len(text) >= MIN_TEXT:
                return {"text": text, "pages": 0, "from": "web"}
            err = "trang cần đăng nhập / chạy JavaScript"
    # cách cuối: trình duyệt thật
    pdf_bytes, html = fetch_with_browser(url)
    if pdf_bytes:
        t, n = pdf_text(pdf_bytes)
        if len(t.strip()) >= MIN_TEXT:
            return {"text": t, "pages": n, "from": "pdf"}
    if html:
        text, _ = html_text(html, url)
        if len(text) >= MIN_TEXT:
            return {"text": text, "pages": 0, "from": "web"}
    return {"error": err or "không đọc được nội dung"}


# ----------------------------------------------------------------------------
# 3. LÀM SẠCH & TÁCH CÂU
# ----------------------------------------------------------------------------
UP = "A-ZÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬĐÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
BULLET = "•▪●■◆◼➢➤►✓✔▶"
BOILER = re.compile(
    r"miễn trừ|khuyến cáo|tuyên bố|bản quyền|copyright|disclaimer|không được sao chép|"
    r"email|e-mail|điện thoại|tel[:.]|fax|www\.|http|hotline|trụ sở|chi nhánh|"
    r"phòng phân tích|bộ phận phân tích|chuyên viên phân tích|analyst|giám đốc khối|"
    r"hệ thống khuyến nghị|định nghĩa khuyến nghị|xếp hạng cổ phiếu|nguồn\s*:|source\s*:|"
    r"^(bảng|biểu đồ|hình)\s*\d|đơn vị\s*:|tỷ đồng\s+\d{4}[a-z]?\s+\d{4}|^trang \d", re.I)


def norm_text(t: str) -> str:
    t = unicodedata.normalize("NFC", t)
    t = t.replace(" ", " ").replace("​", "").replace("\r", "")
    t = re.sub(f"[{BULLET}]", "\n• ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return t


def sentences(text: str) -> list[tuple[str, float]]:
    """Tách câu, trả (câu, vị trí 0..1 trong văn bản)."""
    text = norm_text(text)
    paras = re.split(r"\n\s*\n|<<<TRANG>>>|\n(?=• )|\n(?=-\s)|\n(?=\d+[\.\)]\s)", text)
    out, total = [], max(len(text), 1)
    pos = 0
    for p in paras:
        start = text.find(p[:30], pos) if p else pos
        pos = start if start >= 0 else pos
        p = re.sub(r"\s*\n\s*", " ", p).strip(" •-–\t")
        if not p:
            continue
        for s in re.split(rf"(?<=[\.\!\?;])\s+(?=[{UP}0-9\"“(])", p):
            s = s.strip(" •-–\t")
            if 45 <= len(s) <= 450 and not BOILER.search(s):
                letters = sum(ch.isalpha() for ch in s)
                toks = s.split()
                numtok = sum(1 for w in toks if re.fullmatch(r"[-+(]?[\d\.,]+%?\)?|ppt|bps|svck|n/a|-", w.lower()))
                if (letters / len(s) > 0.55 and numtok / max(len(toks), 1) < 0.25
                        and not re.search(r"\(%\)|\(tỷ đồng\)|\bppt\b.*\bppt\b", s, re.I)):
                    out.append((s, pos / total))
    # bỏ trùng
    keys, res = [], []
    for s, ps in out:
        k = re.sub(r"\W+", "", s.lower())
        if not any(k[:60] in o or o[:60] in k for o in keys):   # bỏ câu trùng / lặp gần giống
            keys.append(k)
            res.append((s, ps))
    return res


# ----------------------------------------------------------------------------
# 4. TÓM TẮT BẰNG LUẬT (không cần AI)
# ----------------------------------------------------------------------------
KW = {
    "dinh_gia": ["giá mục tiêu", "định giá", "p/e", "p/b", "ev/ebitda", "dcf", "chiết khấu dòng tiền",
                 "khuyến nghị", "upside", "tiềm năng tăng giá", "mức giá", "giá trị hợp lý",
                 "so sánh ngang hàng", "target price", "fair value", "rerating", "chiết khấu"],
    "loi_nhuan": ["lợi nhuận", "lnst", "lntt", "doanh thu", "biên lợi nhuận", "biên gộp", "eps",
                  "svck", "yoy", "cùng kỳ", "kqkd", "kết quả kinh doanh", "lãi ròng", "ebitda",
                  "thu nhập lãi", "nim", "roe", "tăng trưởng tín dụng", "sản lượng"],
    "hien_tai": ["hiện tại", "hiện nay", "đang", "tính đến", "lũy kế", "9t", "9 tháng", "6 tháng",
                 "quý 3", "q3", "3q", "cuối quý", "thị phần", "tồn kho", "nợ vay", "tiền mặt"],
    "kho_khan": ["khó khăn", "thách thức", "rủi ro", "sụt giảm", "giảm mạnh", "áp lực", "tiêu cực",
                 "chậm", "trì hoãn", "nợ xấu", "thua lỗ", "lỗ", "suy yếu", "cạnh tranh", "bất lợi",
                 "thấp hơn kỳ vọng", "kém", "vướng", "pháp lý", "biến động", "gánh nặng", "suy giảm"],
    "tac_dong": ["động lực", "hưởng lợi", "tác động", "chính sách", "lãi suất", "tỷ giá",
                 "giá nguyên liệu", "giá bán", "thuế", "catalyst", "nhờ", "hỗ trợ", "nhu cầu",
                 "đầu tư công", "xuất khẩu", "fta", "nâng hạng", "giá thép", "giá dầu", "chi phí"],
    "trien_vong": ["triển vọng", "kỳ vọng", "dự báo", "dự phóng", "năm tới", "giai đoạn",
                   "phục hồi", "ước tính", "chúng tôi cho rằng", "chúng tôi dự", "chúng tôi kỳ vọng",
                   "sẽ", "trong thời gian tới", "trung hạn", "dài hạn", "cagr", "2027", "2028"],
    "du_an": ["dự án", "nhà máy", "mở rộng", "công suất", "khởi công", "đi vào hoạt động",
              "mở bán", "m&a", "khu công nghiệp", "kcn", "triển khai", "vận hành", "giai đoạn 2",
              "capex", "xây dựng", "khu đô thị", "bàn giao", "ra mắt", "mua lại", "sáp nhập"],
    "tin_moi": ["gần đây", "vừa", "mới đây", "công bố", "đhđcđ", "đại hội", "hđqt", "cổ tức",
                "sự kiện", "phát hành", "chia", "niêm yết", "chuyển sàn", "bổ nhiệm", "thoái vốn",
                "ký kết", "hợp đồng", "trúng thầu", "được phê duyệt", "phê duyệt"],
}
POS = ["tích cực", "tăng trưởng", "cải thiện", "phục hồi", "hưởng lợi", "vượt", "khả quan",
       "kỳ vọng", "mạnh mẽ", "tăng mạnh", "lạc quan", "thuận lợi", "động lực", "bứt phá", "kỷ lục",
       "cao nhất", "hấp dẫn", "nâng giá mục tiêu", "tăng giá mục tiêu"]
NEG = ["giảm", "khó khăn", "áp lực", "rủi ro", "tiêu cực", "thua lỗ", "lỗ ", "chậm", "suy yếu", "kém",
       "thấp hơn", "thách thức", "bất lợi", "trì hoãn", "sụt", "hạ giá mục tiêu", "giảm giá mục tiêu",
       "thận trọng", "đi ngang"]
NUM = re.compile(r"\d[\d\.,]*\s*(%|tỷ|nghìn tỷ|triệu|đồng|vnd|lần|x\b)", re.I)

REC_WORDS = [  # (mẫu, tên chuẩn, loại)
    (r"không xếp hạng|not rated", "Không xếp hạng", ""),
    (r"thực hiện thị trường|market perform|pha trộn", "Thực hiện thị trường", "hold"),
    (r"kém khả quan|underperform", "Kém khả quan", "sell"),
    (r"giảm tỷ trọng|underweight|reduce", "Giảm tỷ trọng", "sell"),
    (r"tăng tỷ trọng|overweight|outperform", "Tăng tỷ trọng", "buy"),
    (r"khả quan", "Khả quan", "buy"),
    (r"mua mạnh|strong buy", "Mua mạnh", "buy"),
    (r"mua|buy|\badd\b|accumulate|tích lũy", "Mua", "buy"),
    (r"nắm giữ|hold|trung lập|neutral|theo dõi|market perform", "Nắm giữ", "hold"),
    (r"bán|sell", "Bán", "sell"),
]


def _num(s: str) -> float | None:
    s = s.strip().rstrip(".,")
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}([\.,]\d{3})+", s):       # 87.500 / 87,500
        return float(re.sub(r"[\.,]", "", s))
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _price(v: float | None) -> float | None:
    if v is None:
        return None
    if v < 1000:              # ghi theo nghìn đồng: 87,5 -> 87.500
        v *= 1000
    return v if 1000 <= v <= 2_000_000 else None


def extract_valuation(text: str) -> dict:
    head = norm_text(text[:9000]).lower()
    out = {}
    m = re.search(r"(giá mục tiêu|target price|giá trị hợp lý|giá trị mục tiêu)[^\d]{0,50}?(\d[\d\.,]{1,9})", head)
    if m:
        out["target"] = _price(_num(m.group(2)))
    m = re.search(r"(giá hiện tại|giá đóng cửa|giá thị trường|current price|giá ngày|thị giá|giá cp)[^\d]{0,50}?(\d[\d\.,]{1,9})", head)
    if m:
        out["price"] = _price(_num(m.group(2)))
    m = re.search(r"(khuyến nghị|recommendation|đánh giá)[^a-zà-ỹ]{0,20}([a-zà-ỹ ]{2,25})", head)
    zone = m.group(2) if m else head[:1500]
    for pat, name, kind in REC_WORDS:
        if re.search(pat, zone):
            out["rec"], out["rec_kind"] = name, kind
            break
    meth = []
    for pat, name in [(r"\bdcf\b|chiết khấu dòng tiền|fcff|fcfe", "DCF"), (r"\bp/e\b", "P/E"),
                      (r"\bp/b\b", "P/B"), (r"ev/ebitda", "EV/EBITDA"), (r"\brnav\b|nav", "RNAV/NAV"),
                      (r"\bddm\b|chiết khấu cổ tức", "DDM"), (r"thu nhập thặng dư|residual income", "RI")]:
        if re.search(pat, norm_text(text[:40000]).lower()):
            meth.append(name)
    if meth:
        out["method"] = ", ".join(meth)
    return {k: v for k, v in out.items() if v}


def tone_of(text: str) -> tuple[str, int]:
    t = text.lower()
    p = sum(t.count(w) for w in POS)
    n = sum(t.count(w) for w in NEG)
    score = round(100 * (p - n) / max(p + n, 1))
    return ("Tích cực" if score > 15 else "Tiêu cực" if score < -15 else "Trung tính"), score


def rule_summary(text: str, meta: dict) -> dict:
    sents = sentences(text)
    scored = []  # (điểm, mục, câu, vị trí)
    for s, ps in sents:
        low = s.lower()
        has_num = bool(NUM.search(s))
        best, best_sc = None, 0.0
        for sec, words in KW.items():
            hits = sum(1 for w in words if w in low)
            if not hits:
                continue
            sc = hits + (1.0 if has_num else 0) + (0.8 if ps < 0.25 else 0.3 if ps < 0.5 else 0)
            if sec == "trien_vong" and re.search(r"\b20(2[7-9]|3\d)\b|sẽ|kỳ vọng", low):
                sc += 0.5
            if sec == "loi_nhuan" and not has_num:
                sc -= 1
            if sc > best_sc:
                best, best_sc = sec, sc
        if best:
            scored.append((best_sc, best, s, ps))
    out: dict = {k: [] for k, _ in SECTIONS}
    out["dinh_gia_y"] = []
    used = set()
    for sec in list(KW):
        key = "dinh_gia_y" if sec == "dinh_gia" else sec
        cands = sorted((x for x in scored if x[1] == sec), key=lambda x: -x[0])
        lim = 2 if sec in ("dinh_gia", "tin_moi", "hien_tai") else 3
        for sc, _, s, _ in cands:
            if len(out[key]) >= lim or sc < (1.0 if sec == "kho_khan" else 1.5):
                break
            if s not in used:
                out[key].append(s)
                used.add(s)
    # ý chính: câu điểm cao nhất ở nửa đầu văn bản, đa dạng mục
    key_pts, secs = [], set()
    for sc, sec, s, ps in sorted(scored, key=lambda x: -(x[0] + (1.5 if x[3] < 0.2 else 0))):
        if sec in secs and len(key_pts) < 3:
            continue
        if len(s) < 60:
            continue
        key_pts.append(s)
        secs.add(sec)
        if len(key_pts) >= 5:
            break
    val = extract_valuation(text)
    tone, score = tone_of(text[:25000])
    rec = meta.get("rec") or val.get("rec")
    if meta.get("rec_kind") == "buy" or val.get("rec_kind") == "buy":
        tone = "Tích cực" if score > -30 else tone
    elif meta.get("rec_kind") == "sell" or val.get("rec_kind") == "sell":
        tone = "Tiêu cực" if score < 30 else tone
    lead = key_pts[0] if key_pts else ""
    return {
        "ket_luan": lead,
        "y_chinh": key_pts[1:],
        "dinh_gia": {
            "khuyen_nghi": rec,
            "gia_muc_tieu": meta.get("target") or val.get("target"),
            "gia_hien_tai": meta.get("price") or val.get("price"),
            "phuong_phap": val.get("method"),
            "nhan_xet": out.pop("dinh_gia_y"),
        },
        **out,
        "xu_huong": tone,
        "diem_xu_huong": score,
        "cach": "tự động (luật)",
    }


# ----------------------------------------------------------------------------
# 5. TÓM TẮT BẰNG AI
# ----------------------------------------------------------------------------
PROMPT = """Bạn là chuyên viên phân tích chứng khoán Việt Nam. Dưới đây là nội dung (trích từ PDF, có thể lộn xộn) của một báo cáo phân tích do công ty chứng khoán {source} phát hành ngày {date}.
Loại báo cáo: {kind}. Mã cổ phiếu: {ticker}. Tiêu đề: {title}

Hãy đọc kỹ và tóm tắt NGẮN GỌN, CHÍNH XÁC, CHỈ dựa vào nội dung báo cáo (không bịa số). Giữ nguyên số liệu quan trọng (tỷ đồng, %, svck, năm dự phóng). Viết tiếng Việt.
Trả về DUY NHẤT một đối tượng JSON theo đúng khuôn sau (mục nào báo cáo không nói tới thì để mảng rỗng [] hoặc null):
{{
 "ket_luan": "1-2 câu kết luận quan trọng nhất của báo cáo",
 "y_chinh": ["3-5 ý chính, mỗi ý 1 câu có số liệu nếu có"],
 "dinh_gia": {{
   "khuyen_nghi": "Mua/Khả quan/Nắm giữ/Trung lập/Bán/... hoặc null",
   "gia_muc_tieu": số (đồng/cp, ví dụ 87500) hoặc null,
   "gia_hien_tai": số hoặc null,
   "phuong_phap": "ví dụ DCF 50% + P/E 50%, hoặc null",
   "nhan_xet": ["nhận xét của CTCK về định giá, P/E, P/B mục tiêu, lý do nâng/hạ giá mục tiêu"]
 }},
 "loi_nhuan": ["kết quả kinh doanh gần nhất và dự phóng doanh thu/lợi nhuận các năm tới"],
 "hien_tai": ["tình hình hiện tại của doanh nghiệp/ngành: thị phần, tài chính, nợ vay, tồn kho..."],
 "kho_khan": ["khó khăn hiện tại và rủi ro"],
 "tac_dong": ["các yếu tố đang/ sẽ tác động: chính sách, lãi suất, giá nguyên liệu, nhu cầu..."],
 "trien_vong": ["xu hướng sắp tới, kỳ vọng tích cực hoặc lo ngại tiêu cực"],
 "du_an": ["dự án, nhà máy, kế hoạch mở rộng, M&A sắp làm/đang triển khai, kèm thời điểm"],
 "tin_moi": ["tin mới, sự kiện gần đây: cổ tức, ĐHĐCĐ, phát hành, hợp đồng..."],
 "xu_huong": "Tích cực" hoặc "Trung tính" hoặc "Tiêu cực" (đánh giá chung của báo cáo về cổ phiếu/ngành)
}}
Mỗi mảng tối đa 4 ý, mỗi ý tối đa 35 từ.

=== NỘI DUNG BÁO CÁO ===
{text}
"""


GEMINI_KEYS: list[str] = []
_gk = {"i": 0}
_ai_het = {"lan": 0}     # số lần liên tiếp mọi khoá đều báo hết lượt (429)


def gemini_keys() -> list[str]:
    """GEMINI_API_KEY có thể chứa nhiều khoá, cách nhau bằng dấu phẩy / xuống dòng / khoảng trắng."""
    if not GEMINI_KEYS:
        GEMINI_KEYS.extend(k for k in re.split(r"[\s,;]+", os.getenv("GEMINI_API_KEY") or "") if k)
        f = BASE_DIR / "khoa_gemini.txt"                  # khoá trên máy, mỗi dòng 1 khoá
        if f.exists():
            GEMINI_KEYS.extend(f.read_text(encoding="utf-8").split())
        f2 = BASE_DIR / "khoa_gemini.dat"                 # khoá mã hoá nhẹ (giống kho Sổ tay mã CK)
        if f2.exists() and not GEMINI_KEYS:
            try:
                import base64
                GEMINI_KEYS.extend(base64.b64decode(f2.read_text().strip()[::-1]).decode()[::-1]
                                   .replace(",", " ").split())
            except Exception:
                pass
    return GEMINI_KEYS


_GM: list[str] = []


def gemini_model() -> str:
    """Model đặt sẵn (GEMINI_MODEL), không thì hỏi Google model flash mới nhất khoá dùng được."""
    if os.getenv("GEMINI_MODEL"):
        return os.environ["GEMINI_MODEL"]
    if not _GM:
        best = []
        for k in gemini_keys()[:3]:
            try:
                r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                                 params={"pageSize": 200}, headers={"x-goog-api-key": k}, timeout=30)
                if not r.ok:
                    continue
                for m in r.json().get("models", []):
                    n = m.get("name", "").split("/")[-1]
                    if ("generateContent" in m.get("supportedGenerationMethods", [])
                            and re.match(r"gemini-\d", n) and "flash" in n
                            and not re.search(r"image|tts|live|audio|embed|exp|preview|thinking", n)):
                        v = re.findall(r"gemini-(\d+(?:\.\d+)?)", n)
                        best.append(((0 if "lite" in n else 1), float(v[0]) if v else 0, n))
                break
            except Exception:
                continue
        best.sort(reverse=True)
        _GM.append(best[0][2] if best else "gemini-2.5-flash")
        log(f"   Gemini dùng model: {_GM[0]}")
    return _GM[0]


def ai_provider() -> str | None:
    if gemini_keys():
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "claude"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    return None


def _parse_json(s: str) -> dict:
    s = s.strip()
    s = re.sub(r"^```(?:json)?|```$", "", s, flags=re.M).strip()
    i, j = s.find("{"), s.rfind("}")
    return json.loads(s[i:j + 1])


def clean_for_ai(text: str) -> str:
    t = norm_text(text)
    lines = [ln.strip() for ln in t.split("\n")]
    keep = [ln for ln in lines if ln and not re.search(r"miễn trừ|disclaimer|bản quyền|copyright", ln, re.I)]
    t = "\n".join(keep)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t[:MAX_CHARS_AI]


def ai_summary(text: str, meta: dict, provider: str) -> dict:
    prompt = PROMPT.format(source=meta.get("source", ""), date=meta.get("date", ""),
                           kind=KIND_NAME.get(meta.get("kind"), "Doanh nghiệp"),
                           ticker=meta.get("ticker") or "-", title=meta.get("title", ""),
                           text=clean_for_ai(text))
    if _ai_het["lan"] >= 3:                    # AI đã hết lượt cả lần chạy -> dùng luật ngay, khỏi chờ
        raise RuntimeError("AI hết lượt trong lần chạy này")
    for attempt in range(4):
        try:
            if provider == "gemini":
                model = gemini_model()
                keys = gemini_keys()
                for _ in range(2 * len(keys) + 1):   # khoá hết lượt (429) -> thử ngay khoá kế tiếp
                    if not keys:
                        break
                    r = requests.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                        headers={"x-goog-api-key": keys[_gk["i"] % len(keys)]},
                        json={"contents": [{"parts": [{"text": prompt}]}],
                              "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}},
                        timeout=180)
                    if r.status_code in (400, 401, 403) and ("API_KEY" in r.text or r.status_code != 400):
                        bad = keys.pop(_gk["i"] % len(keys))     # khoá hỏng/bị thu hồi -> bỏ hẳn
                        log(f"   Gemini: khoá …{bad[-4:]} bị từ chối (HTTP {r.status_code}) – bỏ, còn {len(keys)} khoá")
                        if not keys:
                            _ai_het["lan"] = 3
                            raise RuntimeError("Mọi khoá Gemini đều bị từ chối – cần khoá mới")
                        continue
                    if r.status_code != 429:
                        break
                    _gk["i"] += 1
                if r.status_code == 429:
                    _ai_het["lan"] += 1
                    if _ai_het["lan"] >= 3:
                        raise RuntimeError("AI hết lượt trong lần chạy này")
                if r.status_code in (429, 403, 500, 503):
                    raise RuntimeError(f"HTTP {r.status_code}")
                r.raise_for_status()
                _ai_het["lan"] = 0
                out = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            elif provider == "claude":
                model = (os.getenv("ANTHROPIC_MODEL") or "claude-haiku-5-5")
                r = requests.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                             "anthropic-version": "2023-06-01", "content-type": "application/json"},
                    json={"model": model, "max_tokens": 2500, "temperature": 0.2,
                          "messages": [{"role": "user", "content": prompt}]},
                    timeout=180)
                if r.status_code in (429, 500, 529, 503):
                    raise RuntimeError(f"HTTP {r.status_code}")
                r.raise_for_status()
                out = "".join(b.get("text", "") for b in r.json()["content"])
            else:
                base = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
                model = (os.getenv("OPENAI_MODEL") or "gpt-4o-mini")
                r = requests.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                    json={"model": model, "temperature": 0.2,
                          "response_format": {"type": "json_object"},
                          "messages": [{"role": "user", "content": prompt}]},
                    timeout=180)
                if r.status_code in (429, 500, 503):
                    raise RuntimeError(f"HTTP {r.status_code}")
                r.raise_for_status()
                out = r.json()["choices"][0]["message"]["content"]
            d = _parse_json(out)
            d["cach"] = f"AI ({provider}: {model})"
            return d
        except (RuntimeError, requests.RequestException, KeyError, ValueError) as e:
            if _ai_het["lan"] >= 3:
                raise
            wait = 15 * (attempt + 1)
            log(f"   AI lỗi ({e}) – thử lại sau {wait}s")
            time.sleep(wait)
    raise RuntimeError("AI không trả lời")


def fix_summary(d: dict, meta: dict, text: str) -> dict:
    """Chuẩn hoá kết quả (AI có thể thiếu mục), bổ sung số liệu từ danh sách quét."""
    def lst(v):
        if isinstance(v, str):
            v = [v] if v.strip() else []
        return [str(x).strip() for x in (v or []) if str(x).strip()][:5]

    dg = d.get("dinh_gia") or {}
    val = extract_valuation(text)

    def price(v):
        if isinstance(v, str):
            v = _num(re.sub(r"[^\d\.,]", "", v))
        return _price(v) if isinstance(v, (int, float)) else None
    tgt = meta.get("target") or price(dg.get("gia_muc_tieu")) or val.get("target")
    cur = meta.get("price") or price(dg.get("gia_hien_tai")) or val.get("price")
    if tgt and cur and not meta.get("price") and not (-60 < (tgt / cur - 1) * 100 < 120):
        cur = None                       # đọc nhầm số -> bỏ, tránh upside vô lý
    res = {
        "ket_luan": str(d.get("ket_luan") or "").strip(),
        "y_chinh": lst(d.get("y_chinh")),
        "dinh_gia": {
            "khuyen_nghi": meta.get("rec") or dg.get("khuyen_nghi") or val.get("rec"),
            "gia_muc_tieu": tgt,
            "gia_hien_tai": cur,
            "upside": meta.get("upside") or (round((tgt / cur - 1) * 100, 1) if tgt and cur else None),
            "phuong_phap": dg.get("phuong_phap") or val.get("method"),
            "nhan_xet": lst(dg.get("nhan_xet")),
        },
        "xu_huong": d.get("xu_huong") if d.get("xu_huong") in ("Tích cực", "Trung tính", "Tiêu cực") else "Trung tính",
        "cach": d.get("cach", ""),
    }
    for k, _ in SECTIONS:
        res[k] = lst(d.get(k))
    if "diem_xu_huong" in d:
        res["diem_xu_huong"] = d["diem_xu_huong"]
    return res


# ----------------------------------------------------------------------------
# 6. CHẠY TÓM TẮT
# ----------------------------------------------------------------------------
def vcbs_pdf(meta: dict) -> str | None:
    """VCBS: link dạng vcbs.com.vn/<ten>.pdf chỉ là trang ứng dụng cần JavaScript.
    File thật nằm ở /storage/ttpt_reports/<NGÀYĐĂNG yyyymmdd>/<ten>.pdf -> thử ngày đăng và ±3 ngày."""
    for u in (meta.get("pdf_url"), meta.get("url")):
        if u and "/storage/" in u:
            return u
    u = meta.get("url") or ""
    m = re.match(r"https?://(?:www\.)?vcbs\.com\.vn/([^/?#]+\.pdf)$", u, re.I)
    if not m or not meta.get("date"):
        return None
    try:
        d0 = datetime.strptime(meta["date"][:10], "%Y-%m-%d")
    except ValueError:
        return None
    for lech in (0, 1, -1, 2, 3, -2):
        cand = f"https://www.vcbs.com.vn/storage/ttpt_reports/{(d0 + timedelta(days=lech)):%Y%m%d}/{m.group(1)}"
        try:
            r = SESSION.get(cand, timeout=TIMEOUT, stream=True)
            ok = r.ok and r.raw.read(4) == b"%PDF"
            r.close()
            if ok:
                log(f"   VCBS: tìm được file thật {cand}")
                return cand
        except Exception:
            continue
    return None


def summarize_one(key: str, meta: dict, provider: str | None) -> dict:
    urls = doc_urls(meta)
    base = {"url": key, "doc": urls[0] if urls else None,
            "done": datetime.now().strftime("%Y-%m-%d %H:%M"), "v": SUMMARY_VERSION}
    if "vcbs.com.vn" in key:
        base["vcbs_storage"] = 1
        that = vcbs_pdf(meta)
        if that:
            urls = [that] + [u for u in urls if u != that]
            base["doc"] = that
    if not urls:
        return {**base, "error": "chưa có link riêng tới báo cáo"}
    tk = (meta.get("ticker") or "").upper()
    got, first = None, None
    for u in urls[:3]:
        g = get_text(u, tk)
        if "error" in g:
            got = got or g
            continue
        first = first or (u, g)
        # báo cáo doanh nghiệp: nội dung phải nhắc tới mã, không thì có thể tải nhầm file
        if not tk or meta.get("kind") or tk in g["text"][:30000].upper():
            got = g
            base["doc"] = u
            break
    else:
        if first:
            base["doc"], got = first
    if not got or "error" in got:
        return {**base, "error": (got or {}).get("error", "không đọc được")}
    text = got["text"]
    d = None
    if provider:
        try:
            d = ai_summary(text, meta, provider)
        except Exception as e:
            log(f"   AI hỏng hẳn ({e}) -> tóm tắt bằng luật")
    if d is None:
        d = rule_summary(text, meta)
    s = fix_summary(d, meta, text)
    return {**base, **s, "pages": got.get("pages"), "from": got.get("from"),
            "chars": len(text), "ai": bool(provider) and s["cach"].startswith("AI")}


def pick_jobs(reports: dict, db: dict, args, provider) -> list[str]:
    S = db["summaries"]
    tickers = {t.strip().upper() for t in args.ma.split(",") if t.strip()} if args.ma else None
    since = (datetime.now() - timedelta(days=args.ngay)).strftime("%Y-%m-%d") if args.ngay else ""
    order = {None: 0, "": 0, "nganh": 1, "vm": 2}
    cands = []
    for k, r in reports.items():
        if tickers and (r.get("ticker") or "").upper() not in tickers:
            continue
        if since and (r.get("date") or "") < since:
            continue
        if r.get("kind") not in (None, "") and not args.ca_nganh_vimo:
            continue
        s = S.get(k)
        if args.lam_lai or s is None:
            pri = 0
        elif s.get("error"):
            # lỗi: thử lại tối đa 3 lần, cách nhau >= 1 ngày; link đổi thì thử ngay
            if s.get("doc") not in doc_urls(r):
                pri = 0
            elif "vcbs.com.vn" in k and not s.get("vcbs_storage"):
                pri = 0                             # VCBS: thử 1 lần cách tìm file thật trong /storage/
            elif s.get("tries", 1) >= 3 or s.get("done", "") > (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M"):
                continue
            else:
                pri = 2
        elif provider and not s.get("ai"):
            pri = 1                                 # có AI rồi -> làm lại các bản tóm tắt bằng luật
        elif s.get("v", 1) < SUMMARY_VERSION and not s.get("ai"):
            pri = 1
        else:
            continue
        cands.append((pri, order.get(r.get("kind"), 3), "~" if not r.get("date") else "", r.get("date") or "", k))
    # báo cáo mới trước; trong cùng mức ưu tiên thì ngày mới nhất trước
    cands.sort(key=lambda x: (x[0], x[1], x[2], "".join(chr(0x10FFFF - ord(c)) for c in x[3])))
    return [c[-1] for c in cands[:args.so_luong]]


def run(args):
    reports = load_reports(args.kho)
    db = load_db()
    provider = None if args.khong_ai else ai_provider()
    log(f"== Tóm tắt báo cáo {datetime.now():%H:%M %d/%m/%Y} | {len(reports)} báo cáo | "
        f"cách tóm tắt: {'AI ' + provider if provider else 'tự động (luật) – chưa đặt khoá AI'}")
    if not args.chi_html:
        jobs = pick_jobs(reports, db, args, provider)
        log(f"-> Cần tóm tắt lần này: {len(jobs)}")
        workers = 2 if provider == "gemini" else WORKERS
        done = 0
        han = time.time() + args.toi_da_phut * 60 if args.toi_da_phut else 0

        def lam(k):
            if han and time.time() > han:          # hết giờ: bỏ qua, để lần chạy sau làm tiếp
                return None
            return summarize_one(k, reports[k], provider)

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(lam, k): k for k in jobs}
            for f in as_completed(futs):
                k = futs[f]
                r = reports[k]
                try:
                    s = f.result()
                    if s is None:
                        continue
                except Exception as e:
                    s = {"url": k, "doc": doc_url(r), "error": f"lỗi: {e}"[:200],
                         "done": datetime.now().strftime("%Y-%m-%d %H:%M"), "v": SUMMARY_VERSION}
                old = db["summaries"].get(k)
                if s.get("error"):
                    s["tries"] = (old or {}).get("tries", 0) + 1
                    if old and not old.get("error"):     # giữ bản tóm tắt cũ nếu lần này lỗi
                        continue
                db["summaries"][k] = s
                done += 1
                mark = "LỖI " + s["error"] if s.get("error") else f"{s.get('xu_huong')} | {s.get('cach')}"
                log(f"  [{done}/{len(jobs)}] {r.get('source')} {r.get('ticker') or ''} {r.get('date')} – {mark}")
                if done % 10 == 0:
                    save_db(db)
        if han and time.time() > han:
            log(f"-> Hết {args.toi_da_phut} phút: dừng ở {done}/{len(jobs)}, lần sau làm tiếp.")
        db["updated"] = datetime.now().strftime("%H:%M %d/%m/%Y")
        save_db(db)
    build_html(reports, db)
    if not args.khong_sua_index:
        patch_index()
    ok = sum(1 for s in db["summaries"].values() if not s.get("error"))
    log(f"=> Xong. Đã có tóm tắt: {ok}/{len(reports)} báo cáo. Trang xem: {HTML_FILE}")
    if not args.no_open:
        webbrowser.open(HTML_FILE.as_uri())


# ----------------------------------------------------------------------------
# 7. TRANG XEM (tom_tat.html)
# ----------------------------------------------------------------------------
def build_html(reports: dict, db: dict):
    rows = []
    S = db["summaries"]
    for k, r in reports.items():
        s = S.get(k) or {}
        dg = s.get("dinh_gia") or {}
        tgt = dg.get("gia_muc_tieu") or r.get("target")
        cur = dg.get("gia_hien_tai") or r.get("price")
        up = dg.get("upside") or r.get("upside") or (round((tgt / cur - 1) * 100, 1) if tgt and cur else None)
        if up is not None and not -60 < up < 150:
            up = None
        row = {
            "k": k, "t": r.get("ticker") or "", "ti": r.get("title") or "", "s": r.get("source"),
            "d": r.get("date") or (r.get("first_seen") or "")[:10], "kd": r.get("kind") or "dn",
            "u": s.get("doc") or doc_url(r) or r.get("link") or k,
            "rec": dg.get("khuyen_nghi") or r.get("rec"), "rk": r.get("rec_kind"),
            "tg": tgt, "p": cur, "up": up,
        }
        if s and not s.get("error"):
            row["x"] = s.get("xu_huong")
            row["sm"] = {kk: s.get(kk) for kk in
                         ["ket_luan", "y_chinh", "dinh_gia", "cach", "pages", "from", "done"] + [a for a, _ in SECTIONS]}
        elif s.get("error"):
            row["err"] = s["error"]
        rows.append(row)
    rows.sort(key=lambda x: x["d"] or "", reverse=True)
    meta = {"updated": db.get("updated") or datetime.now().strftime("%H:%M %d/%m/%Y"),
            "sections": SECTIONS,
            "n_sum": sum(1 for r in rows if "sm" in r)}
    data = json.dumps(rows, ensure_ascii=False).replace("</", "<\\/")
    page = (HTML_TEMPLATE.replace("__NAVHEAD__", NAV_JS + NAV_CSS).replace("__NAV__", nav_html("tt"))
            .replace("__DATA__", data)).replace(
        "__META__", json.dumps(meta, ensure_ascii=False).replace("</", "<\\/"))
    HTML_FILE.write_text(page, encoding="utf-8")


NAV_JS = r"""<script>(function(){try{if(localStorage.getItem('nen')==='trang')document.documentElement.classList.add('light')}catch(e){}})();
function doiNen(){var h=document.documentElement,l=h.classList.toggle('light');try{localStorage.setItem('nen',l?'trang':'toi')}catch(e){}
var m=document.querySelector('meta[name=theme-color]');if(m)m.content=l?'#ffffff':'#5b21b6';
document.querySelectorAll('.thm').forEach(function(b){b.textContent=l?'🌙 Tối':'☀️ Trắng'})}
document.addEventListener('DOMContentLoaded',function(){var l=document.documentElement.classList.contains('light');
var m=document.querySelector('meta[name=theme-color]');if(m&&l)m.content='#ffffff';
document.querySelectorAll('.thm').forEach(function(b){b.textContent=l?'🌙 Tối':'☀️ Trắng'})});</script>"""

NAV_CSS = r"""<style>
.ttnav{position:sticky;top:0;z-index:40;display:flex;gap:8px;align-items:center;background:var(--bg);
padding:8px 0 10px;margin:-6px 0 8px}
.ttnav .seg{display:flex;background:var(--chip);border:1px solid var(--line);border-radius:999px;padding:3px;flex:1;max-width:420px}
.ttnav .seg a{flex:1;text-align:center;padding:8px 10px;border-radius:999px;color:var(--muted);text-decoration:none;
font:600 17px "Segoe UI",Inter,Roboto,Arial,sans-serif;white-space:nowrap}
.ttnav .seg a.on{background:var(--acc);color:#fff}
.ttnav .thm{margin-left:auto;background:var(--chip);border:1px solid var(--line);color:var(--text);border-radius:999px;
padding:9px 13px;font:600 16px "Segoe UI",Inter,Roboto,Arial,sans-serif;cursor:pointer;white-space:nowrap}
</style>"""

INDEX_LIGHT = r"""<style>
html.light{--bg:#f4f4f7;--panel:#fff;--row:#fff;--rowalt:#f8f8fa;--line:#e2e2e8;--text:#17171c;--muted:#6b6b76;--chip:#ececf1;--acc:#7c3aed}
html.light td{border-bottom-color:#ececf0}html.light tr:hover td{background:#f3f0fd}
html.light .chip.on{background:#17171c;color:#fff;border-color:#17171c}
html.light .chip.vm{background:#fef3c7;border-color:#f59e0b;color:#92400e}
html.light .chip.ng{background:#e0f2fe;border-color:#0284c7;color:#075985}
html.light td.title a:hover{color:#6d28d9}
html.light .doc a{border-color:#d4d4dc;color:#555}html.light .doc a:hover{color:#111}
html.light .rec.buy{color:#15803d}html.light .rec.hold{color:#a16207}html.light .rec.sell{color:#dc2626}
html.light .rec.na{background:#eee;color:#666}
html.light .up{color:#16a34a}html.light .dn{color:#dc2626}html.light .mut{color:#b0b0b8}
html.light td.doc a.rd{color:#6d28d9}
@media (max-width:760px){html.light tr{background:#fff}}
body{font-size:17px}h1{font-size:24px!important}.sub{font-size:15px!important}
.chip{font-size:16.5px!important}input[type=search],select{font-size:17.5px!important}label.ck{font-size:16px!important}
td{font-size:17px}.rec{font-size:15.5px!important}th{font-size:16.5px!important}
@media (max-width:760px){tr{grid-template-columns:auto minmax(0,1fr) auto!important;max-width:100%}td.title{overflow-wrap:anywhere}td.ups::before{content:none!important}td.tg{white-space:nowrap}td.src{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tbl{max-width:100%}td.tk{font-size:20px!important}td.src,td.date{font-size:15.5px!important}
td.title{font-size:18px!important;line-height:1.45!important}td.tg,td.ups{font-size:16.5px!important}
td.tg::before,td.ups::before{font-size:14.5px!important}td.doc a::after{font-size:15.5px!important}td.doc a{padding:9px 15px!important}}
</style>"""


def nav_html(active: str) -> str:
    return ('<div class="ttnav"><div class="seg">'
            f'<a href="index.html"{" class=on" if active == "bc" else ""}>📋 Báo cáo</a>'
            f'<a href="tom_tat.html"{" class=on" if active == "tt" else ""}>📝 Tóm tắt</a></div>'
            '<button class="thm" onclick="doiNen()">☀️ Trắng</button></div>')


def patch_index():
    """Thêm vào index.html (trang chính do bao_cao_ctck.py dựng): thanh chuyển Báo cáo ⇄ Tóm tắt + nút nền trắng."""
    if not INDEX_FILE.exists():
        return
    h = INDEX_FILE.read_text(encoding="utf-8")
    h = re.sub(r"<!--TT-HEAD-->.*?<!--/TT-HEAD-->|<!--TT-NAV-->.*?<!--/TT-NAV-->", "", h, flags=re.S)
    h = re.sub(r'<a id="tt-btn".*?</a>', "", h, flags=re.S)          # nút cũ
    head = "<!--TT-HEAD-->" + NAV_JS + NAV_CSS + INDEX_LIGHT + "<!--/TT-HEAD-->"
    h = h.replace("</head>", head + "</head>", 1)
    nav = "<!--TT-NAV-->" + nav_html("bc") + "<!--/TT-NAV-->"
    if '<div class="wrap">' in h:
        h = h.replace('<div class="wrap">', '<div class="wrap">' + nav, 1)
    else:
        h = re.sub(r"(<body[^>]*>)", r"\1" + nav, h, count=1)
    INDEX_FILE.write_text(h, encoding="utf-8")


HTML_TEMPLATE = r"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tóm tắt báo cáo phân tích CTCK</title>
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" type="image/png" href="icon-192.png">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<meta name="theme-color" content="#5b21b6">
__NAVHEAD__
<style>
:root{--bg:#0f0f12;--panel:#17171c;--row:#131317;--alt:#1a1a20;--line:#26262e;--text:#e8e8ec;
--muted:#8b8b96;--acc:#8b5cf6;--chip:#25252d;--pos:#22c55e;--neg:#f87171;--neu:#a1a1aa;
--hover:#1c1c23;--kl:#b9b9c4;--pn:#121217;--box2:#1f1f27;--sel:#2a2340;--hd:#a78bfa;--b1:#123a22;--b2:#4ade80;--s1:#3d1518;--s2:#fca5a5;--h1:#33300f;--h2:#fde047}
html.light{--bg:#f4f4f7;--panel:#fff;--row:#fff;--alt:#f8f8fa;--line:#e2e2e8;--text:#17171c;--muted:#6b6b76;--acc:#7c3aed;
--chip:#ececf1;--pos:#16a34a;--neg:#dc2626;--neu:#71717a;--hover:#f6f3ff;--kl:#4a4a55;--pn:#fbfbfd;--box2:#f3f3f7;--sel:#ede7fe;
--hd:#6d28d9;--b1:#dcfce7;--b2:#15803d;--s1:#fee2e2;--s2:#b91c1c;--h1:#fef9c3;--h2:#854d0e}
html.light a{color:#6d28d9}html.light .chip.on{background:#17171c;color:#fff;border-color:#17171c}
html.light .k-nganh{background:#e0f2fe;color:#075985}html.light .k-vm{background:#fef3c7;color:#92400e}
html.light #ov{background:rgba(0,0,0,.35)}html.light .hist td{border-bottom-color:#ececf0}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);font:17.5px/1.55 "Segoe UI",Inter,Roboto,Arial,sans-serif}
a{color:#c4b5fd}
.wrap{max-width:1400px;margin:0 auto;padding:18px 14px 60px}
h1{font-size:24px;margin:0 0 2px}.sub{color:var(--muted);font-size:15.5px;margin-bottom:12px}
.sub a{color:var(--muted)}
.bar{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin-bottom:10px}
.chip{background:var(--chip);border:1px solid var(--line);color:var(--text);border-radius:999px;
padding:7px 14px;cursor:pointer;font-size:16.5px;white-space:nowrap;user-select:none}
.chip.on{background:#fff;color:#111;border-color:#fff;font-weight:600}
input[type=search],select{background:var(--panel);border:1px solid var(--line);color:var(--text);
border-radius:8px;padding:9px 11px;font-size:17.5px}
input[type=search]{flex:1;min-width:200px;max-width:420px}
.list{display:flex;flex-direction:column;gap:6px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:11px 13px;
cursor:pointer;display:grid;grid-template-columns:92px 62px 1fr auto;gap:4px 12px;align-items:center}
.card:hover{border-color:var(--acc);background:var(--hover)}
.card .dt{color:var(--muted);font-size:15.5px}.card .tk{font-weight:700;font-size:20px}
.card .ti{overflow:hidden;text-overflow:ellipsis}
.card .src{color:var(--muted);font-size:15.5px;margin-right:6px}
.card .kl{grid-column:3/5;color:var(--kl);font-size:17px;display:-webkit-box;-webkit-line-clamp:2;
-webkit-box-orient:vertical;overflow:hidden}
.right{display:flex;gap:6px;align-items:center;justify-content:flex-end;flex-wrap:wrap}
.tag{font-size:15px;border-radius:5px;padding:2px 7px;font-weight:600;white-space:nowrap;background:var(--chip)}
.buy{background:var(--b1);color:var(--b2)}.sell{background:var(--s1);color:var(--s2)}.hold{background:var(--h1);color:var(--h2)}
.xp{color:var(--pos)}.xn{color:var(--neg)}.xt{color:var(--neu)}
.nosum{color:var(--muted);font-size:15.5px;font-style:italic}
.kind{font-size:13px;padding:1px 6px;border-radius:4px;margin-left:6px;vertical-align:2px}
.k-nganh{background:#0f2a3a;color:#7dd3fc}.k-vm{background:#3a2f0e;color:#fcd34d}
.new{background:var(--pos);color:#04130a;font-size:12.5px;font-weight:700;border-radius:4px;padding:1px 5px;margin-left:6px}
/* bảng chi tiết */
#ov{position:fixed;inset:0;background:rgba(0,0,0,.6);display:none;z-index:50}
#pn{position:fixed;top:0;right:0;height:100%;width:min(760px,100%);background:var(--pn);border-left:1px solid var(--line);
z-index:51;transform:translateX(100%);transition:transform .22s;overflow:auto;padding:18px 20px 40px}
body.open #ov{display:block}body.open #pn{transform:none}body.open{overflow:hidden}
#pn h2{font-size:23px;margin:0 36px 4px 0}
.pbar{position:sticky;top:-18px;z-index:2;display:flex;gap:8px;background:var(--pn);margin:-18px -20px 12px;padding:12px 20px;border-bottom:1px solid var(--line)}
.pbar button,.pbar a{background:var(--chip);border:1px solid var(--line);color:var(--text);border-radius:999px;padding:7px 14px;
font:600 16.5px "Segoe UI",Inter,Roboto,Arial,sans-serif;cursor:pointer;text-decoration:none;white-space:nowrap}
.pbar .go{margin-left:auto;background:var(--acc);border-color:var(--acc);color:#fff!important}
.meta{color:var(--muted);font-size:16px;margin-bottom:12px}
.box{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:10px 0}
.box h3{font-size:16px;text-transform:uppercase;letter-spacing:.04em;color:var(--hd);margin:0 0 6px}
.box ul{margin:0;padding-left:18px}.box li{margin:6px 0;line-height:1.6}
.kv{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px;margin-bottom:6px}
.kv div{background:var(--box2);border-radius:8px;padding:8px 10px}.kv b{display:block;font-size:21px}
.kv span{color:var(--muted);font-size:14.5px}
.lead{font-size:19px;line-height:1.55;border-left:3px solid var(--acc);padding-left:10px;margin:8px 0 4px}
.hist{font-size:16px;width:100%;border-collapse:collapse}.hist td{padding:7px 6px;border-bottom:1px solid var(--line)}
.hist tr{cursor:pointer}.hist tr:hover td{background:var(--box2)}.hist tr.cur td{background:var(--sel)}
.foot{color:var(--muted);font-size:14.5px;margin-top:14px}
.more{display:block;margin:14px auto;background:var(--chip);color:var(--text);border:1px solid var(--line);
border-radius:8px;padding:8px 18px;cursor:pointer}
@media(max-width:700px){.pbar{margin:-14px -14px 12px;padding:10px 14px;top:-14px}.pbar button,.pbar a{padding:8px 11px;font-size:15.5px}.card{grid-template-columns:auto 1fr;gap:3px 8px}.card .tk{grid-column:1;grid-row:1}
.card .dt{grid-column:2;grid-row:1;justify-self:end}.card .ti{grid-column:1/3}.card .right{grid-column:1/3;justify-content:flex-start}
.card .kl{grid-column:1/3}#pn{padding:14px 14px 40px}}
</style></head><body>
<div class="wrap">
__NAV__
<h1>📝 Tóm tắt báo cáo phân tích CTCK</h1>
<div class="sub">Cập nhật <span id="upd"></span> · <span id="cnt"></span></div>
<div class="bar">
 <input type="search" id="q" placeholder="Tìm mã (HPG, FPT…), tên, nội dung tóm tắt…">
 <select id="src"><option value="">Mọi CTCK</option></select>
 <select id="kd"><option value="">Mọi loại</option><option value="dn">Doanh nghiệp</option><option value="nganh">Ngành</option><option value="vm">Vĩ mô</option></select>
 <select id="dd"><option value="0">Mọi thời gian</option><option value="7">7 ngày</option><option value="30">30 ngày</option><option value="90">90 ngày</option></select>
</div>
<div class="bar" id="xb">
 <span class="chip on" data-x="">Tất cả</span><span class="chip" data-x="Tích cực">▲ Tích cực</span>
 <span class="chip" data-x="Trung tính">■ Trung tính</span><span class="chip" data-x="Tiêu cực">▼ Tiêu cực</span>
 <span class="chip" data-x="sum">Chỉ báo cáo đã tóm tắt</span>
</div>
<div class="list" id="list"></div>
<button class="more" id="more">Xem thêm</button>
</div>
<div id="ov"></div><div id="pn"></div>
<script id="data" type="application/json">__DATA__</script>
<script id="meta" type="application/json">__META__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),M=JSON.parse(document.getElementById('meta').textContent);
const $=s=>document.querySelector(s),esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
$('#upd').textContent=M.updated;$('#cnt').textContent=`${M.n_sum}/${D.length} báo cáo đã có tóm tắt`;
[...new Set(D.map(r=>r.s))].sort().forEach(s=>$('#src').insertAdjacentHTML('beforeend',`<option>${esc(s)}</option>`));
const today=new Date();const ago=n=>{const d=new Date(today);d.setDate(d.getDate()-n);return d.toISOString().slice(0,10)};
const fmt=v=>v==null||v===''?'–':Number(v).toLocaleString('vi-VN');
const recCls=(r,k)=>{k=k||'';const t=(r||'').toLowerCase();if(k==='buy'||/mua|khả quan|tăng tỷ/.test(t)&&!/kém/.test(t))return'buy';
 if(k==='sell'||/bán|kém|giảm tỷ/.test(t))return'sell';return t?'hold':''};
const xCls=x=>x==='Tích cực'?'xp':x==='Tiêu cực'?'xn':'xt',xIco=x=>x==='Tích cực'?'▲':x==='Tiêu cực'?'▼':'■';
let X='',shown=60,list=[];
function txt(r){if(r._t)return r._t;let s=[r.t,r.ti,r.s,r.rec].join(' ');if(r.sm){const m=r.sm;s+=' '+[m.ket_luan,...(m.y_chinh||[])].join(' ')}return r._t=s.toLowerCase()}
function filt(){const q=$('#q').value.trim().toLowerCase(),src=$('#src').value,kd=$('#kd').value,dd=+$('#dd').value,since=dd?ago(dd):'';
 const words=q.split(/\s+/).filter(Boolean);
 list=D.filter(r=>(!src||r.s===src)&&(!kd||r.kd===kd)&&(!since||r.d>=since)&&
  (!X||(X==='sum'?!!r.sm:r.x===X))&&words.every(w=>/^[a-z0-9]{3}$/.test(w)?(r.t||'').toLowerCase()===w||txt(r).includes(w):txt(r).includes(w)));
 shown=60;draw()}
function card(r,i){const sm=r.sm,rc=recCls(r.rec,r.rk),nw=r.d>=ago(3);
 return `<div class="card" data-i="${i}"><span class="dt">${esc(r.d)}</span><span class="tk">${esc(r.t||'—')}</span>
 <span class="ti"><span class="src">${esc(r.s)}</span>${esc(r.ti)}${r.kd!=='dn'?`<span class="kind k-${r.kd}">${r.kd==='vm'?'Vĩ mô':'Ngành'}</span>`:''}${nw?'<span class="new">MỚI</span>':''}</span>
 <span class="right">${r.rec?`<span class="tag ${rc}">${esc(r.rec)}</span>`:''}${r.tg?`<span class="tag">MT ${fmt(r.tg)}${r.up!=null?` (${r.up>0?'+':''}${r.up}%)`:''}</span>`:''}
 ${sm?`<span class="tag ${xCls(r.x)}">${xIco(r.x)} ${esc(r.x)}</span>`:''}</span>
 <span class="kl">${sm?esc(sm.ket_luan||(sm.y_chinh||[])[0]||''):`<span class="nosum">${r.err?'Chưa đọc được: '+esc(r.err):'Chưa tóm tắt – sẽ có ở lần chạy tới'}</span>`}</span></div>`}
function draw(){$('#list').innerHTML=list.slice(0,shown).map(r=>card(r,D.indexOf(r))).join('')||'<div class="nosum">Không có báo cáo phù hợp.</div>';
 $('#more').style.display=list.length>shown?'block':'none'}
const ul=a=>a&&a.length?`<ul>${a.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:'';
function open(i){const r=D[i],m=r.sm||{},dg=m.dinh_gia||{};
 const tg=dg.gia_muc_tieu||r.tg,cur=dg.gia_hien_tai||r.p,up=dg.upside??r.up;
 let h=`<div class="pbar"><button onclick="closeP()">← Quay lại</button><a href="index.html${r.t?'#'+encodeURIComponent(r.t):''}">📋 Báo cáo</a><a class="go" href="${esc(r.u)}" target="_blank" rel="noopener">Mở PDF ↗</a></div><h2>${esc(r.t?r.t+' – ':'')}${esc(r.ti)}</h2>
 <div class="meta">${esc(r.s)} · ${esc(r.d)} · ${r.kd==='dn'?'Doanh nghiệp':r.kd==='vm'?'Vĩ mô':'Ngành'} · <a href="${esc(r.u)}" target="_blank" rel="noopener">Mở báo cáo gốc ↗</a></div>`;
 if(r.kd==='dn'||tg||r.rec){h+=`<div class="box"><h3>Định giá & khuyến nghị</h3><div class="kv">
  <div><span>Khuyến nghị</span><b class="${recCls(dg.khuyen_nghi||r.rec,r.rk)==='buy'?'xp':recCls(dg.khuyen_nghi||r.rec,r.rk)==='sell'?'xn':''}">${esc(dg.khuyen_nghi||r.rec||'–')}</b></div>
  <div><span>Giá mục tiêu</span><b>${fmt(tg)}</b></div><div><span>Giá lúc ra báo cáo</span><b>${fmt(cur)}</b></div>
  <div><span>Tiềm năng</span><b class="${up>0?'xp':up<0?'xn':''}">${up!=null?(up>0?'+':'')+up+'%':'–'}</b></div></div>
  ${dg.phuong_phap?`<div class="meta">Phương pháp: ${esc(dg.phuong_phap)}</div>`:''}${ul(dg.nhan_xet)}</div>`}
 if(r.sm){h+=`<div class="box"><h3>Kết luận · <span class="${xCls(r.x)}">${xIco(r.x)} ${esc(r.x)}</span></h3>
  ${m.ket_luan?`<div class="lead">${esc(m.ket_luan)}</div>`:''}${m.y_chinh&&m.y_chinh.length?'<b style="font-size:16px">Ý chính</b>'+ul(m.y_chinh):''}</div>`;
  for(const [k,name] of M.sections){if(m[k]&&m[k].length)h+=`<div class="box"><h3>${esc(name)}</h3>${ul(m[k])}</div>`}
  h+=`<div class="foot">Tóm tắt: ${esc(m.cach||'')} · ${m.pages?m.pages+' trang PDF · ':''}lúc ${esc(m.done||'')}. Tóm tắt máy có thể sai – kiểm tra số liệu trong báo cáo gốc trước khi đầu tư.</div>`}
 else h+=`<div class="box nosum">${r.err?'Chưa đọc được báo cáo này: '+esc(r.err)+'. Bấm "Mở báo cáo gốc" để xem trực tiếp.':'Báo cáo này chưa được tóm tắt – sẽ có ở lần chạy tới.'}</div>`;
 if(r.t){const H=D.filter(x=>x.t===r.t).slice(0,20);if(H.length>1)h+=`<div class="box"><h3>Các báo cáo khác về ${esc(r.t)}</h3><table class="hist">
  ${H.map(x=>`<tr data-i="${D.indexOf(x)}" class="${x===r?'cur':''}"><td>${esc(x.d)}</td><td>${esc(x.s)}</td><td>${x.rec?`<span class="tag ${recCls(x.rec,x.rk)}">${esc(x.rec)}</span>`:''}</td>
  <td>${x.tg?'MT '+fmt(x.tg):''}</td><td>${x.sm?`<span class="${xCls(x.x)}">${xIco(x.x)}</span>`:''}</td></tr>`).join('')}</table></div>`}
 $('#pn').innerHTML=h;$('#pn').scrollTop=0;document.body.classList.add('open');
 history.replaceState(null,'','#'+encodeURIComponent(r.k))}
function closeP(){document.body.classList.remove('open');history.replaceState(null,'',location.pathname+location.search)}
$('#ov').onclick=closeP;document.addEventListener('keydown',e=>{if(e.key==='Escape')closeP()});
$('#list').onclick=e=>{const c=e.target.closest('.card');if(c)open(+c.dataset.i)};
$('#pn').onclick=e=>{const t=e.target.closest('tr[data-i]');if(t)open(+t.dataset.i)};
$('#more').onclick=()=>{shown+=60;draw()};
['#q','#src','#kd','#dd'].forEach(s=>$(s).addEventListener('input',filt));
$('#xb').onclick=e=>{const c=e.target.closest('.chip');if(!c)return;X=c.dataset.x;document.querySelectorAll('#xb .chip').forEach(x=>x.classList.toggle('on',x===c));filt()};
const p=new URLSearchParams(location.search);if(p.get('ma'))$('#q').value=p.get('ma');
filt();if(location.hash){const k=decodeURIComponent(location.hash.slice(1)),i=D.findIndex(r=>r.k===k);if(i>=0)open(i)}
</script></body></html>
"""


# ----------------------------------------------------------------------------
# 8. MAIN
# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Tự tải & tóm tắt báo cáo phân tích CTCK")
    ap.add_argument("--so-luong", type=int, default=60, help="số báo cáo tóm tắt tối đa mỗi lần (mặc định 60)")
    ap.add_argument("--ma", default="", help="chỉ làm các mã, vd: HPG,FPT")
    ap.add_argument("--ngay", type=int, default=0, help="chỉ làm báo cáo trong N ngày gần đây")
    ap.add_argument("--ca-nganh-vimo", action="store_true", default=True,
                    help="tóm tắt cả báo cáo ngành & vĩ mô (mặc định: có)")
    ap.add_argument("--chi-doanh-nghiep", dest="ca_nganh_vimo", action="store_false",
                    help="chỉ tóm tắt báo cáo doanh nghiệp")
    ap.add_argument("--lam-lai", action="store_true", help="tóm tắt lại cả những báo cáo đã làm")
    ap.add_argument("--khong-ai", action="store_true", help="không dùng AI dù có khoá")
    ap.add_argument("--chi-html", action="store_true", help="chỉ dựng lại trang xem")
    ap.add_argument("--khong-sua-index", action="store_true", help="không thêm nút Tóm tắt vào index.html")
    ap.add_argument("--kho", default=os.getenv("GITHUB_REPOSITORY") or DEFAULT_REPO,
                    help="kho GitHub lấy reports.json khi máy không có")
    ap.add_argument("--file", default="", help="tóm tắt thử 1 file PDF trên máy rồi in ra")
    ap.add_argument("--toi-da-phut", type=int, default=0,
                    help="dừng nhận báo cáo mới sau N phút (lưu kết quả, lần sau làm tiếp)")
    ap.add_argument("--gop-tu", default="", help="gộp tom_tat.json của lần chạy khác vào rồi dựng lại trang")
    ap.add_argument("--every", type=int, default=0, help="chạy lặp lại mỗi N phút")
    ap.add_argument("--no-open", action="store_true", help="không tự mở trình duyệt")
    args = ap.parse_args()

    if args.gop_tu:
        merge_db(args.gop_tu)
        args.chi_html = True
        run(args)
        return
    if args.file:
        data = Path(args.file).read_bytes()
        text, n = pdf_text(data) if data[:4] == b"%PDF" else (Path(args.file).read_text(encoding="utf-8"), 0)
        meta = {"title": Path(args.file).stem, "source": "", "date": ""}
        prov = None if args.khong_ai else ai_provider()
        d = ai_summary(text, meta, prov) if prov else rule_summary(text, meta)
        print(json.dumps(fix_summary(d, meta, text), ensure_ascii=False, indent=2))
        return
    while True:
        run(args)
        if not args.every:
            break
        args.no_open = True
        log(f"Chờ {args.every} phút…")
        time.sleep(args.every * 60)


if __name__ == "__main__":
    main()
