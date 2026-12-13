"""Reads every supported document in a project folder into plain-text segments.

Privacy rule: spreadsheets/CSVs that look like datasets of people are read for their
column headers and row counts only - cell values are never extracted.
"""
from __future__ import annotations

import csv
import email
import email.policy
import io
import json
import os
import re
import tempfile
from dataclasses import dataclass, field, asdict
from html import unescape

DOC_EXT = {".pdf", ".docx", ".pptx", ".txt", ".md", ".html", ".htm", ".rtf"}
SHEET_EXT = {".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}
MAIL_EXT = {".msg", ".eml"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
DATA_EXT = {".json"}
SUPPORTED = DOC_EXT | SHEET_EXT | MAIL_EXT | IMG_EXT | DATA_EXT

PERSONAL_COL = re.compile(
    r"\b(name|naam|mobile|phone|contact|aadhaar|aadhar|uid|abha|dob|birth|age|address|village|"
    r"pincode|email|father|husband|guardian|nikshay|patient|beneficiary|gps|latitude|longitude|"
    r"bank|ifsc|account|pan|caste|religion)\b", re.I)

MAX_DOC_CHARS = 400_000


@dataclass
class Segment:
    loc: str
    text: str


@dataclass
class Doc:
    id: str
    path: str
    rel: str
    name: str
    ext: str
    kind: str = "document"   # document | presentation | email | xlsform | dhis2 | dataset | sheet | image
    segments: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    status: str = "ok"       # ok | ocr | partial | failed | skipped
    note: str = ""
    include: bool = True
    size: int = 0
    mtime: float = 0.0

    @property
    def chars(self):
        return sum(len(s.text) for s in self.segments)

    def full_text(self):
        return "\n".join(s.text for s in self.segments)

    def summary(self):
        d = {k: getattr(self, k) for k in ("id", "rel", "name", "ext", "kind", "status", "note", "include", "size")}
        d["chars"] = self.chars
        d["segments"] = len(self.segments)
        d["meta"] = {k: v for k, v in self.meta.items() if k in ("rows", "columns", "form_id", "form_version",
                                                                  "questions", "personal_columns", "pages",
                                                                  "ocr_pages", "attachments", "subject")}
        if isinstance(d["meta"].get("questions"), list):
            d["meta"]["questions"] = len(d["meta"]["questions"])
        return d

    def to_json(self):
        d = asdict(self)
        return d

    @staticmethod
    def from_json(d):
        segs = [Segment(**s) for s in d.pop("segments", [])]
        doc = Doc(**d)
        doc.segments = segs
        return doc


def _clean(t: str) -> str:
    t = t.replace("\x00", " ").replace("\u00ad", "")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t.strip()


def _html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h\d>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    return _clean(unescape(h))


# ---------------------------------------------------------------- readers

def _read_pdf(doc: Doc, ocr):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(doc.path)
    try:
        n = len(pdf)
        doc.meta["pages"] = n
        ocr_pages = 0
        for i in range(n):
            page = pdf[i]
            try:
                tp = page.get_textpage()
                txt = tp.get_text_range() or ""
                tp.close()
                if len(txt.strip()) < 40 and ocr is not None and ocr_pages < ocr.max_pages:
                    img = page.render(scale=170 / 72).to_pil()
                    buf = io.BytesIO()
                    img.save(buf, "PNG")
                    o = ocr.image_bytes(buf.getvalue())
                    if o:
                        txt = o
                        ocr_pages += 1
                if txt.strip():
                    doc.segments.append(Segment(f"p.{i + 1}", _clean(txt)))
            finally:
                page.close()
    finally:
        pdf.close()
    if ocr_pages:
        doc.status = "ocr"
        doc.meta["ocr_pages"] = ocr_pages
    if not doc.segments:
        doc.status = "partial"
        doc.note = "No text found (scanned PDF without OCR?)"


def _read_docx(doc: Doc):
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(doc.path)
    heading, buf, part = "start", [], 1

    def flush():
        nonlocal buf, part
        if buf:
            doc.segments.append(Segment(f"§{part} {heading[:60]}", _clean("\n".join(buf))))
            part += 1
            buf = []

    body = d.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d)
            t = p.text.strip()
            if not t:
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            if style.startswith("heading") or style == "title":
                flush()
                heading = t
                buf.append("# " + t)
            else:
                buf.append(t)
        elif tag == "tbl":
            tbl = Table(child, d)
            for row in tbl.rows:
                cells = []
                for c in row.cells:
                    ct = c.text.strip().replace("\n", " ")
                    if ct and (not cells or cells[-1] != ct):
                        cells.append(ct)
                if cells:
                    buf.append(" | ".join(cells))
        if sum(len(x) for x in buf) > 3000:
            flush()
    flush()
    # headers/footers often carry document IDs and versions
    try:
        hf = []
        for s in d.sections:
            for p in s.header.paragraphs + s.footer.paragraphs:
                if p.text.strip():
                    hf.append(p.text.strip())
        if hf:
            doc.segments.append(Segment("header/footer", _clean("\n".join(dict.fromkeys(hf)))))
    except Exception:
        pass


def _read_pptx(doc: Doc):
    from pptx import Presentation
    prs = Presentation(doc.path)
    for i, slide in enumerate(prs.slides, 1):
        parts = []
        for shp in slide.shapes:
            if shp.has_text_frame:
                parts.append(shp.text_frame.text)
            if getattr(shp, "has_table", False) and shp.has_table:
                for r in shp.table.rows:
                    parts.append(" | ".join(c.text for c in r.cells))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            n = slide.notes_slide.notes_text_frame.text
            if n.strip():
                parts.append("Notes: " + n)
        t = _clean("\n".join(parts))
        if t:
            doc.segments.append(Segment(f"slide {i}", t))
    doc.kind = "presentation"


def _rows_from_sheet(path, ext):
    """Yield (sheet_name, rows_iterable) for xlsx/xls/csv."""
    if ext in (".csv", ".tsv"):
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            sample = fh.read(8192)
            fh.seek(0)
            delim = "\t" if ext == ".tsv" else (csv.Sniffer().sniff(sample, ",;|\t").delimiter if sample else ",")
            yield os.path.basename(path), list(csv.reader(fh, delimiter=delim))
    elif ext == ".xls":
        import xlrd
        wb = xlrd.open_workbook(path)
        for sh in wb.sheets():
            yield sh.name, [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
    else:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            rows = []
            for row in ws.iter_rows(values_only=True):
                rows.append(list(row))
                if len(rows) > 200_000:
                    break
            yield ws.title, rows
        wb.close()


def _cellstr(v):
    if v is None:
        return ""
    return str(v).strip()


def _xlsform(doc: Doc, sheets: dict) -> bool:
    survey = None
    for k in sheets:
        if k.strip().lower() == "survey":
            survey = sheets[k]
    if not survey:
        return False
    hdr = [_cellstr(x).lower() for x in survey[0]] if survey else []
    if "type" not in hdr or "name" not in hdr:
        return False
    ti, ni = hdr.index("type"), hdr.index("name")
    li = next((i for i, h in enumerate(hdr) if h.startswith("label")), None)
    ci = next((i for i, h in enumerate(hdr) if h == "constraint"), None)
    ri = next((i for i, h in enumerate(hdr) if h == "relevant"), None)
    qs, lines = [], []
    for row in survey[1:]:
        row = list(row) + [None] * (len(hdr) - len(row))
        t, n = _cellstr(row[ti]), _cellstr(row[ni])
        if not t and not n:
            continue
        lab = _cellstr(row[li]) if li is not None else ""
        con = _cellstr(row[ci]) if ci is not None else ""
        rel = _cellstr(row[ri]) if ri is not None else ""
        qs.append({"type": t, "name": n, "label": lab, "constraint": con})
        lines.append(f"{t} | {n} | {lab}" + (f" | constraint: {con}" if con else "") + (f" | relevant: {rel}" if rel else ""))
    settings = None
    for k in sheets:
        if k.strip().lower() == "settings":
            settings = sheets[k]
    if settings and len(settings) > 1:
        sh = [_cellstr(x).lower() for x in settings[0]]
        sv = [_cellstr(x) for x in settings[1]]
        meta = dict(zip(sh, sv))
        doc.meta["form_id"] = meta.get("form_id", "")
        doc.meta["form_version"] = meta.get("version", "")
        doc.meta["form_title"] = meta.get("form_title", "")
        lines.insert(0, f"XLSForm settings: form_id={doc.meta['form_id']} version={doc.meta['form_version']} title={doc.meta['form_title']}")
    doc.kind = "xlsform"
    doc.meta["questions"] = qs
    for i in range(0, len(lines), 60):
        doc.segments.append(Segment(f"survey rows {i + 2}-{i + 1 + len(lines[i:i + 60])}",
                                    "ODK XLSForm questions (type | name | label):\n" + "\n".join(lines[i:i + 60])))
    return True


def _header_row(rows):
    for i, r in enumerate(rows[:10]):
        vals = [_cellstr(x) for x in r]
        non = [v for v in vals if v]
        if len(non) >= 2 and all(len(v) < 60 for v in non):
            return i
    return None


def _read_sheet(doc: Doc):
    sheets = {}
    for name, rows in _rows_from_sheet(doc.path, doc.ext):
        sheets[name] = [r for r in rows]
    if _xlsform(doc, sheets):
        return
    total_rows, personal = 0, set()
    columns_all = []
    for name, rows in sheets.items():
        rows = [r for r in rows if any(_cellstr(x) for x in r)]
        if not rows:
            continue
        hi = _header_row(rows)
        hdr = [_cellstr(x) for x in rows[hi]] if hi is not None else []
        pcols = [h for h in hdr if h and PERSONAL_COL.search(h)]
        n_data = len(rows) - (hi + 1 if hi is not None else 0)
        is_dataset = hi is not None and ((pcols and n_data >= 3) or (n_data > 25 and len([h for h in hdr if h]) >= 3))
        if is_dataset:
            total_rows += n_data
            personal.update(pcols)
            columns_all.extend([h for h in hdr if h])
            doc.segments.append(Segment(
                f"sheet '{name}'",
                f"Dataset (values not read for privacy). Sheet '{name}': {n_data} data rows. Columns: "
                + ", ".join(h for h in hdr if h)))
        else:
            lines = []
            for r in rows[:400]:
                vals = [_cellstr(x) for x in r if _cellstr(x)]
                if vals:
                    lines.append(" | ".join(vals))
            if lines:
                for i in range(0, len(lines), 80):
                    doc.segments.append(Segment(f"sheet '{name}' rows {i + 1}-{i + len(lines[i:i + 80])}",
                                                _clean("\n".join(lines[i:i + 80]))))
    if total_rows:
        doc.kind = "dataset"
        doc.meta["rows"] = total_rows
        doc.meta["columns"] = columns_all[:200]
        doc.meta["personal_columns"] = sorted(personal)
    else:
        doc.kind = "sheet"


def _read_json(doc: Doc):
    with open(doc.path, "r", encoding="utf-8", errors="replace") as fh:
        data = json.load(fh)
    keys = set(data.keys()) if isinstance(data, dict) else set()
    dhis_keys = {"dataElements", "trackedEntityAttributes", "programs", "programStages", "optionSets", "dataSets"}
    if keys & dhis_keys:
        doc.kind = "dhis2"
        lines = []
        for k in ("programs", "programStages", "dataSets", "trackedEntityAttributes", "dataElements"):
            for it in data.get(k, []) or []:
                if isinstance(it, dict):
                    nm = it.get("displayName") or it.get("name") or it.get("shortName") or ""
                    vt = it.get("valueType", "")
                    lines.append(f"{k[:-1]}: {nm}" + (f" ({vt})" if vt else ""))
        doc.meta["questions"] = lines
        for i in range(0, len(lines), 80):
            doc.segments.append(Segment(f"metadata items {i + 1}-{i + len(lines[i:i + 80])}",
                                        "DHIS2 metadata:\n" + "\n".join(lines[i:i + 80])))
    else:
        txt = json.dumps(data, ensure_ascii=False, indent=0)[:60_000]
        doc.segments.append(Segment("json", _clean(txt)))


def _read_text(doc: Doc):
    with open(doc.path, "rb") as fh:
        raw = fh.read(MAX_DOC_CHARS * 2)
    t = raw.decode("utf-8", errors="replace")
    if doc.ext in (".html", ".htm"):
        t = _html_to_text(t)
    elif doc.ext == ".rtf":
        t = re.sub(r"\\[a-z]+-?\d* ?|[{}]", " ", t)
    t = _clean(t)
    for i in range(0, len(t), 4000):
        doc.segments.append(Segment(f"chars {i + 1}-{min(len(t), i + 4000)}", t[i:i + 4000]))


def _read_image(doc: Doc, ocr):
    doc.kind = "image"
    if ocr is None:
        doc.status = "skipped"
        doc.note = "OCR disabled"
        return
    with open(doc.path, "rb") as fh:
        t = ocr.image_bytes(fh.read())
    if t:
        doc.segments.append(Segment("image", _clean(t)))
        doc.status = "ocr"
    else:
        doc.status = "partial"
        doc.note = "No text recognised"


def _read_mail(doc: Doc, children: list, ocr, depth):
    doc.kind = "email"
    attachments = []
    if doc.ext == ".msg":
        import extract_msg
        m = extract_msg.openMsg(doc.path)
        try:
            subject, sender, date = m.subject or "", m.sender or "", str(m.date or "")
            to = getattr(m, "to", "") or ""
            body = m.body or ""
            if not body.strip() and getattr(m, "htmlBody", None):
                hb = m.htmlBody
                body = _html_to_text(hb.decode("utf8", "ignore") if isinstance(hb, bytes) else hb)
            for a in m.attachments:
                fn = getattr(a, "longFilename", None) or getattr(a, "shortFilename", None) or "attachment"
                data = getattr(a, "data", None)
                if isinstance(data, bytes):
                    attachments.append((fn, data))
        finally:
            m.close()
    else:
        with open(doc.path, "rb") as fh:
            m = email.message_from_binary_file(fh, policy=email.policy.default)
        subject, sender, date, to = str(m.get("subject", "")), str(m.get("from", "")), str(m.get("date", "")), str(m.get("to", ""))
        b = m.get_body(preferencelist=("plain", "html"))
        body = ""
        if b is not None:
            body = b.get_content()
            if b.get_content_type() == "text/html":
                body = _html_to_text(body)
        for part in m.iter_attachments():
            fn = part.get_filename() or "attachment"
            try:
                attachments.append((fn, part.get_payload(decode=True) or b""))
            except Exception:
                pass
    doc.meta["subject"] = subject
    doc.meta["attachments"] = [a[0] for a in attachments]
    head = f"Email subject: {subject}\nFrom: {sender}\nTo: {to}\nDate: {date}\nAttachments: {', '.join(a[0] for a in attachments) or 'none'}"
    t = _clean(head + "\n" + body)
    for i in range(0, len(t), 4000):
        doc.segments.append(Segment(f"email part {i // 4000 + 1}", t[i:i + 4000]))
    if depth < 1:
        tmpdir = tempfile.mkdtemp(prefix="ropa_att_")
        for fn, data in attachments:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in SUPPORTED or not data:
                continue
            p = os.path.join(tmpdir, re.sub(r"[^\w.\- ]", "_", fn))
            with open(p, "wb") as fh:
                fh.write(data)
            child = Doc(id="", path=p, rel=f"{doc.rel} > {fn}", name=fn, ext=ext, size=len(data))
            read_doc(child, ocr=ocr, children=children, depth=depth + 1)
            children.append(child)


def read_doc(doc: Doc, ocr=None, children=None, depth=0):
    children = children if children is not None else []
    try:
        if doc.ext == ".pdf":
            _read_pdf(doc, ocr)
        elif doc.ext == ".docx":
            _read_docx(doc)
        elif doc.ext == ".pptx":
            _read_pptx(doc)
        elif doc.ext in SHEET_EXT:
            _read_sheet(doc)
        elif doc.ext in MAIL_EXT:
            _read_mail(doc, children, ocr, depth)
        elif doc.ext in IMG_EXT:
            _read_image(doc, ocr)
        elif doc.ext in DATA_EXT:
            _read_json(doc)
        else:
            _read_text(doc)
    except Exception as e:  # one bad file must not stop the scan
        doc.status = "failed"
        doc.note = f"{type(e).__name__}: {str(e)[:160]}"
    # cap size
    total, kept = 0, []
    for s in doc.segments:
        if total > MAX_DOC_CHARS:
            doc.note = (doc.note + " (truncated)").strip()
            break
        kept.append(s)
        total += len(s.text)
    doc.segments = kept
    return doc


def scan_folder(folder: str, ocr=None, max_mb: int = 60, progress=None, cancel=None):
    """Walk a project folder and read every supported file. Returns list[Doc] (including skipped)."""
    paths = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.startswith("_ROPA") and d != "__pycache__"]
        for f in sorted(files):
            paths.append(os.path.join(root, f))
    docs, n = [], 0
    for i, p in enumerate(sorted(paths)):
        if cancel and cancel():
            break
        name = os.path.basename(p)
        ext = os.path.splitext(name)[1].lower()
        rel = os.path.relpath(p, folder)
        st = os.stat(p)
        d = Doc(id="", path=p, rel=rel, name=name, ext=ext, size=st.st_size, mtime=st.st_mtime)
        if name.startswith("~$") or name.startswith("."):
            continue
        if ext not in SUPPORTED:
            d.status, d.note, d.include = "skipped", "Unsupported type" + (" (save as .docx)" if ext == ".doc" else ""), False
        elif st.st_size > max_mb * 1024 * 1024:
            d.status, d.note, d.include = "skipped", f"Larger than {max_mb} MB", False
        else:
            if progress:
                progress(f"Reading {rel}", i / max(1, len(paths)))
            kids = []
            read_doc(d, ocr=ocr, children=kids)
            docs.append(d)
            for k in kids:
                docs.append(k)
            continue
        docs.append(d)
    for d in docs:
        n += 1
        d.id = f"D{n}"
        if d.status in ("ok", "ocr") and not d.segments and d.include:
            d.status, d.note = "partial", d.note or "No text found"
    return docs
