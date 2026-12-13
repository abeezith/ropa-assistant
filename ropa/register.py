"""Master ROPA register: read, lock, back up, update rows by Activity ID, Change Log, Activity Card,
and draft export/import for review in Excel.

openpyxl cannot keep Excel's extended (x14) dropdowns, so dropdowns are re-created as standard list
validations pointing at the Lists sheet, extended to cover every row in use.
"""
from __future__ import annotations

import copy
import datetime as dt
import getpass
import json
import os
import re
import shutil
import socket
import time

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .schema import FIRST_DATA_ROW, HEADER_ROW

LOCK_STALE_SECONDS = 600
BACKUP_DIR = "_ROPA_backups"
KEEP_BACKUPS = 60

FILL_LOW = PatternFill("solid", fgColor="FFF2CC")
FILL_BLOCK = PatternFill("solid", fgColor="F8CBAD")
FILL_DEFAULT = PatternFill("solid", fgColor="DDEBF7")
FILL_CHANGED = PatternFill("solid", fgColor="E2EFDA")
THIN = Side(style="thin", color="BFBFBF")


class RegisterBusy(Exception):
    pass


def _user():
    try:
        return getpass.getuser()
    except Exception:
        return "unknown"


def _iso(v):
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d.%m.%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return dt.datetime.strptime(s[:20], fmt).date()
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------ reading

def read_rows(path, schema):
    """Return (rows_by_id, all_ids). Values as stored (dates stay dates)."""
    if not path or not os.path.exists(path):
        return {}, []
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[schema.ropa_sheet] if schema.ropa_sheet in wb.sheetnames else wb.worksheets[1]
    hdr = {}
    for c, cell in enumerate(next(ws.iter_rows(min_row=HEADER_ROW, max_row=HEADER_ROW, values_only=True)), 1):
        if cell:
            hdr[c] = str(cell).strip()
    rows, ids = {}, []
    for r in ws.iter_rows(min_row=FIRST_DATA_ROW, values_only=True):
        vals = {hdr[c]: v for c, v in enumerate(r, 1) if c in hdr}
        aid = _iso(vals.get("Activity ID"))
        if not aid:
            continue
        ids.append(aid)
        rows[aid] = vals
    wb.close()
    return rows, ids


# ------------------------------------------------------------------ locking

def _owner_file_user(path):
    d, name = os.path.dirname(path) or ".", os.path.basename(path)
    try:
        for f in os.listdir(d):
            if f.startswith("~$") and (name.endswith(f[2:]) or f[2:] == name):
                try:
                    with open(os.path.join(d, f), "rb") as fh:
                        data = fh.read(165)
                    n = data[0]
                    who = data[1:1 + n].decode("latin-1", "ignore").strip()
                    return who or "someone"
                except Exception:
                    return "someone"
    except Exception:
        pass
    return None


class RegisterLock:
    def __init__(self, path, wait_seconds=0):
        self.path = path
        self.lock = os.path.join(os.path.dirname(path) or ".", "." + os.path.basename(path) + ".ropa-lock")
        self.wait = wait_seconds
        self.fd = None

    def __enter__(self):
        t0 = time.time()
        while True:
            try:
                self.fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, json.dumps({"user": _user(), "host": socket.gethostname(), "time": time.time()}).encode())
                return self
            except FileExistsError:
                info = {}
                try:
                    with open(self.lock, "r", encoding="utf-8") as fh:
                        info = json.load(fh)
                except Exception:
                    pass
                age = time.time() - float(info.get("time", os.path.getmtime(self.lock) if os.path.exists(self.lock) else 0))
                if age > LOCK_STALE_SECONDS:
                    try:
                        os.remove(self.lock)
                    except OSError:
                        pass
                    continue
                if time.time() - t0 >= self.wait:
                    raise RegisterBusy(f"The register is being updated by {info.get('user', 'another user')} on {info.get('host', '?')}. Try again in a minute.")
                time.sleep(2)

    def __exit__(self, *a):
        try:
            if self.fd is not None:
                os.close(self.fd)
            os.remove(self.lock)
        except OSError:
            pass


def check_writable(path):
    who = _owner_file_user(path)
    if who:
        raise RegisterBusy(f"The register is open in Excel by {who}. Ask them to close it, then try again.")
    if os.path.exists(path):
        try:
            with open(path, "r+b"):
                pass
        except PermissionError:
            raise RegisterBusy("The register file is open in another program (Excel?). Close it and try again.")


def backup(path, keep=KEEP_BACKUPS):
    if not os.path.exists(path):
        return ""
    bdir = os.path.join(os.path.dirname(path) or ".", BACKUP_DIR)
    os.makedirs(bdir, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(path))
    dst = os.path.join(bdir, f"{stem}_{dt.datetime.now():%Y%m%d-%H%M%S}_{re.sub(r'[^A-Za-z0-9]', '', _user())}{ext}")
    shutil.copy2(path, dst)
    olds = sorted([f for f in os.listdir(bdir) if f.startswith(stem + "_")])
    for f in olds[:-keep]:
        try:
            os.remove(os.path.join(bdir, f))
        except OSError:
            pass
    return dst


# ------------------------------------------------------------------ writing helpers

def _apply_validations(ws, schema, last_row):
    end = max(60, last_row + 200)
    ws.data_validations.dataValidation = []
    by_list = {}
    for f in schema.fields:
        if f.kind == "dropdown" and f.list_name in schema.list_ranges:
            by_list.setdefault(f.list_name, []).append(f.col)
    for lname, cols in by_list.items():
        # no leading "=": Excel's file format stores the bare reference and reports "=..." as damage
        dv = DataValidation(type="list", formula1=schema.list_ranges[lname], allow_blank=True,
                            showErrorMessage=True, errorTitle="Invalid entry", error="Pick from the list")
        for c in cols:
            dv.add(f"{c}{FIRST_DATA_ROW}:{c}{end}")
        ws.add_data_validation(dv)


def _style_row_like(ws, src_row, dst_row, ncols):
    for c in range(1, ncols + 1):
        s, d = ws.cell(src_row, c), ws.cell(dst_row, c)
        if s.has_style:
            d._style = copy.copy(s._style)
    if ws.row_dimensions[src_row].height:
        ws.row_dimensions[dst_row].height = ws.row_dimensions[src_row].height


def _typed(field, value):
    v = "" if value is None else str(value).strip()
    if v == "":
        return None
    if field.kind == "date":
        d = parse_date(v)
        return d if d else v
    if field.kind == "int":
        try:
            return int(float(v))
        except ValueError:
            return v
    return v


def _find_row(ws, aid, max_row):
    for r in range(FIRST_DATA_ROW, max_row + 1):
        if _iso(ws.cell(r, 1).value) == aid:
            return r
    return None


def _first_empty_row(ws, max_row):
    for r in range(FIRST_DATA_ROW, max_row + 2):
        if all(ws.cell(r, c).value in (None, "") for c in (1, 2)):
            return r
    return max_row + 1


def _last_used_row(ws):
    last = FIRST_DATA_ROW - 1
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        if ws.cell(r, 1).value not in (None, "") or ws.cell(r, 2).value not in (None, ""):
            last = r
    return last


def _fill_card(wb, schema, values):
    name = None
    if "Activity Card" in wb.sheetnames:
        name = "Activity Card"
    elif "Sheet1" in wb.sheetnames:
        wb["Sheet1"].title = "Activity Card"
        name = "Activity Card"
    if not name:
        return
    ws = wb[name]
    ws.column_dimensions["C"].width = 70
    for r in range(1, ws.max_row + 1):
        label = ws.cell(r, 2).value
        if not label:
            continue
        f = schema.by_header.get(str(label).strip())
        if not f:
            continue
        cell = ws.cell(r, 3)
        cell.value = _typed(f, values.get(f.header, ""))
        if f.kind == "date" and isinstance(cell.value, dt.date):
            cell.number_format = "yyyy-mm-dd"
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.border = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _repair_views(wb):
    """Make every sheet view valid for Excel: one selection per pane, only panes the split has, at most 4.

    Also scrolls a frozen sheet back to its first unfrozen cell (the template opens scrolled to column BP).
    Fixes files written by v1.0.0/1.0.1, which added duplicate selections.
    """
    from openpyxl.utils import get_column_letter as _gcl
    for ws in wb.worksheets:
        for view in ws.views.sheetView:
            pane = view.pane
            xs = bool(pane and pane.xSplit and float(pane.xSplit) > 0)
            ys = bool(pane and pane.ySplit and float(pane.ySplit) > 0)
            allowed = {"topLeft", None} | ({"topRight"} if xs else set()) | ({"bottomLeft"} if ys else set()) | ({"bottomRight"} if xs and ys else set())
            keep = {}
            for sel in view.selection:
                if sel.pane in allowed:
                    keep[sel.pane] = sel          # last one wins (the template's own selection)
            view.selection = list(keep.values())[:4]
            if pane is not None and pane.state == "frozen" and (xs or ys):
                pane.topLeftCell = f"{_gcl(int(float(pane.xSplit or 0)) + 1)}{int(float(pane.ySplit or 0)) + 1}"
                if pane.activePane not in allowed:
                    pane.activePane = "bottomRight" if xs and ys else ("topRight" if xs else "bottomLeft")


def _bump(version):
    try:
        major, minor = (str(version or "1.0").split(".") + ["0"])[:2]
        return f"{int(major)}.{int(minor) + 1}"
    except ValueError:
        return str(version or "1.0") + ".1"


# ------------------------------------------------------------------ commit

def diff_row(schema, old, new):
    changes = []
    for f in schema.fields:
        if f.header in ("Last Reviewed Date", "Next Review Date", "Version", "Last Audit / Review Notes"):
            continue
        a, b = _iso(old.get(f.header)), _iso(new.get(f.header))
        if f.kind == "date":
            da, db = parse_date(a), parse_date(b)
            a, b = (da.isoformat() if da else a), (db.isoformat() if db else b)
        if a != b:
            changes.append({"field": f.header, "old": a, "new": b})
    return changes


def plan_commit(path, schema, activities):
    """Preview what commit() will do, using the register as it is right now."""
    rows, ids = read_rows(path, schema)
    plan = []
    for a in activities:
        new = {h: v for h, v in a.items()}
        aid = new.get("Activity ID", "")
        if aid in rows:
            ch = diff_row(schema, rows[aid], new)
            plan.append({"id": aid, "name": new.get("Activity Name", ""), "action": "update" if ch else "unchanged", "changes": ch})
        else:
            plan.append({"id": aid, "name": new.get("Activity Name", ""), "action": "add", "changes": []})
    return plan


def ensure_master(path, template):
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        shutil.copyfile(template, path)
        return True
    return False


def commit(path, template, schema, activities, user=None, card_id=None, project_name="", wait_seconds=20):
    """Write activities (list of {header: value}) into the master register. Returns a result dict."""
    user = user or _user()
    created = ensure_master(path, template)
    with RegisterLock(path, wait_seconds=wait_seconds):
        check_writable(path)
        bk = "" if created else backup(path)
        wb = load_workbook(path)
        ws = wb[schema.ropa_sheet]
        ncols = max(f.idx for f in schema.fields)
        last = _last_used_row(ws)
        results = []
        today = dt.date.today()
        log_rows = []
        for a in activities:
            new = dict(a)
            aid = str(new.get("Activity ID", "")).strip()
            r = _find_row(ws, aid, max(last, ws.max_row)) if aid else None
            if r:
                old = {f.header: ws.cell(r, f.idx).value for f in schema.fields}
                changes = diff_row(schema, old, new)
                if not changes:
                    # still record the review date
                    for h in ("Last Reviewed Date", "Next Review Date", "Last Audit / Review Notes"):
                        if h in schema.by_header and new.get(h):
                            ws.cell(r, schema.by_header[h].idx).value = _typed(schema.by_header[h], new[h])
                    results.append({"id": aid, "action": "reviewed (no changes)", "changes": []})
                    log_rows.append((str(old.get("Version") or ""), f"[{aid}] Quarterly review - no changes"))
                    continue
                if _iso(new.get("Version")) in ("", _iso(old.get("Version"))):
                    new["Version"] = _bump(old.get("Version"))
                action = "updated"
            else:
                r = _first_empty_row(ws, max(last, FIRST_DATA_ROW))
                if r > 60 or not ws.cell(r, 1).has_style:
                    _style_row_like(ws, FIRST_DATA_ROW, r, ncols)
                changes = []
                action = "added"
                new.setdefault("Version", "1.0")
            for f in schema.fields:
                if f.header in new:
                    cell = ws.cell(r, f.idx)
                    cell.value = _typed(f, new.get(f.header))
                    if f.kind == "date" and isinstance(cell.value, dt.date):
                        cell.number_format = "yyyy-mm-dd"
            last = max(last, r)
            summary = (f"[{aid}] Added '{new.get('Activity Name', '')}'" if action == "added" else
                       f"[{aid}] Updated {len(changes)} field(s): " + ", ".join(c["field"] for c in changes[:12]) + (" ..." if len(changes) > 12 else ""))
            if project_name:
                summary += f" (project: {project_name})"
            log_rows.append((str(new.get("Version", "")), summary))
            results.append({"id": aid, "action": action, "row": r, "changes": changes})
        # Change Log
        if "Change Log" in wb.sheetnames:
            cl = wb["Change Log"]
            rr = cl.max_row + 1
            while rr > 2 and all(cl.cell(rr - 1, c).value in (None, "") for c in range(1, 6)):
                rr -= 1
            for ver, summ in log_rows:
                for c, v in enumerate([ver, today, summ, f"{user} (ROPA Assistant)", ""], 1):
                    cell = cl.cell(rr, c)
                    cell.value = v
                    if c == 2:
                        cell.number_format = "yyyy-mm-dd"
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
                rr += 1
        _apply_validations(ws, schema, last)
        _repair_views(wb)
        if card_id:
            card_vals = next((a for a in activities if str(a.get("Activity ID")) == card_id), None)
            if card_vals:
                # read back what is now in the row so the card matches the register
                rown = _find_row(ws, card_id, last)
                if rown:
                    card_vals = {f.header: _iso(ws.cell(rown, f.idx).value) for f in schema.fields}
                _fill_card(wb, schema, card_vals)
        tmp = os.path.join(os.path.dirname(path) or ".", f".~ropa_tmp_{os.getpid()}_{os.path.basename(path)}")
        wb.save(tmp)
        wb.close()
        load_workbook(tmp, read_only=True).close()  # sanity: the file we are about to publish opens
        try:
            os.replace(tmp, path)
        except PermissionError:
            os.remove(tmp)
            raise RegisterBusy("Could not replace the register - it is probably open in Excel. Close it and try again.")
    return {"path": path, "backup": bk, "created": created, "results": results}


def repair_workbook(path, schema):
    """Rewrite a ROPA workbook made by v1.0.0/1.0.1 so Excel opens it without complaint. Backs it up first."""
    with RegisterLock(path, wait_seconds=20):
        check_writable(path)
        bk = backup(path)
        wb = load_workbook(path)
        if schema.ropa_sheet in wb.sheetnames:
            ws = wb[schema.ropa_sheet]
            _apply_validations(ws, schema, _last_used_row(ws))
        _repair_views(wb)
        tmp = os.path.join(os.path.dirname(path) or ".", f".~ropa_tmp_{os.getpid()}_{os.path.basename(path)}")
        wb.save(tmp)
        wb.close()
        os.replace(tmp, path)
    return bk


# ------------------------------------------------------------------ draft export/import

def export_draft(out_path, template, schema, activities_full):
    """activities_full: analysis activities (with fields{header:{value,source,confidence,evidence,guidance}}, findings)."""
    shutil.copyfile(template, out_path)
    wb = load_workbook(out_path)
    ws = wb[schema.ropa_sheet]
    ncols = max(f.idx for f in schema.fields)
    # the "template" may be a filled register: never carry other activities into a project draft
    for row in ws.iter_rows(min_row=FIRST_DATA_ROW, max_row=ws.max_row):
        for c in row:
            c.value = None
            c.comment = None
    if "Change Log" in wb.sheetnames:
        cl = wb["Change Log"]
        if cl.max_row > 2:
            cl.delete_rows(3, cl.max_row - 2)
    for name in ("Activity Card",):
        if name in wb.sheetnames:
            for r_ in range(1, wb[name].max_row + 1):
                wb[name].cell(r_, 3).value = None
    if "Guidance & Evidence" in wb.sheetnames:
        del wb["Guidance & Evidence"]
    r = FIRST_DATA_ROW
    gs = wb.create_sheet("Guidance & Evidence")
    gs.append(["Activity ID", "Activity Name", "Field", "Value", "Source", "Confidence", "Evidence (document | location | quote)", "Guidance / finding"])
    for c in gs[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
    for a in activities_full:
        if r > 60:
            _style_row_like(ws, FIRST_DATA_ROW, r, ncols)
        fmap = {}
        for x in a.get("findings", []):
            fmap.setdefault(x["field"], []).append(x)
        aid = a["fields"].get("Activity ID", {}).get("value", "")
        for f in schema.fields:
            fv = a["fields"].get(f.header, {})
            cell = ws.cell(r, f.idx)
            cell.value = _typed(f, fv.get("value", ""))
            if f.kind == "date" and isinstance(cell.value, dt.date):
                cell.number_format = "yyyy-mm-dd"
            fx = fmap.get(f.header, [])
            ev = fv.get("evidence") or []
            lines = []
            if fv.get("source"):
                lines.append(f"Source: {fv.get('source')} ({fv.get('confidence', '')})")
            if fv.get("prev") and fv.get("prev") != fv.get("value"):
                lines.append(f"Last quarter: {fv['prev']}")
            for e in ev[:2]:
                lines.append(f"{e.get('doc')} {e.get('loc')}: \"{str(e.get('quote', ''))[:160]}\"")
            if fv.get("guidance"):
                lines.append("Guidance: " + fv["guidance"])
            for x in fx:
                lines.append(f"{x['severity'].upper()}: {x['message']}")
            if lines:
                cm = Comment("\n".join(lines)[:1500], "ROPA Assistant")
                cm.width, cm.height = 420, 220
                cell.comment = cm
            if any(x["severity"] == "blocker" for x in fx):
                cell.fill = FILL_BLOCK
            elif fv.get("prev") and fv.get("prev") != fv.get("value") and fv.get("value"):
                cell.fill = FILL_CHANGED
            elif fv.get("value") and fv.get("confidence") == "low":
                cell.fill = FILL_LOW
            elif fv.get("source") == "default":
                cell.fill = FILL_DEFAULT
            if fv.get("value") or fx or fv.get("guidance"):
                gs.append([aid, a["fields"].get("Activity Name", {}).get("value", ""), f.header, fv.get("value", ""),
                           fv.get("source", ""), fv.get("confidence", ""),
                           "\n".join(f"{e.get('doc')} | {e.get('loc')} | {str(e.get('quote', ''))[:200]}" for e in ev[:3]),
                           "\n".join([fv.get("guidance", "")] + [f"{x['severity'].upper()}: {x['message']} ({x['ref']})" for x in fx]).strip()])
        r += 1
    for col, w in zip("ABCDEFGH", (16, 30, 28, 40, 10, 11, 60, 60)):
        gs.column_dimensions[col].width = w
    for row in gs.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    gs.freeze_panes = "A2"
    ins = wb["Instructions"] if "Instructions" in wb.sheetnames else None
    if ins is not None:
        base = ins.max_row + 2
        ins.cell(base, 1).value = "ROPA Assistant draft colours"
        ins.cell(base, 1).font = Font(bold=True)
        for i, (fill, txt) in enumerate([(FILL_BLOCK, "Blocker - must fix before filling"), (FILL_LOW, "Low confidence - verify"),
                                         (FILL_CHANGED, "Changed since last quarter"), (FILL_DEFAULT, "Org default (DPO)")], 1):
            ins.cell(base + i, 1).fill = fill
            ins.cell(base + i, 2).value = txt
    _apply_validations(ws, schema, r)
    _repair_views(wb)
    wb.save(out_path)
    wb.close()
    return out_path


def import_draft(path, schema):
    wb = load_workbook(path, data_only=True)
    ws = wb[schema.ropa_sheet]
    out = []
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        vals = {f.header: _iso(ws.cell(r, f.idx).value) for f in schema.fields}
        if vals.get("Activity ID") or vals.get("Activity Name"):
            out.append(vals)
    wb.close()
    return out


def make_activity_id(existing_ids, department, programme, org, reserved=()):
    func = (org.get("function_codes") or {}).get(department, "") or re.sub(r"[^A-Z]", "", (department or "GEN").upper())[:4] or "GEN"
    prog = (org.get("programme_codes") or {}).get(programme, "")
    pattern = org.get("activity_id_pattern") or "PF-{FUNC}-{PROG}-{NUM}"
    base = pattern.replace("{FUNC}", func).replace("{PROG}", prog).replace("--", "-")
    base = re.sub(r"-+", "-", base)
    prefix = base.replace("{NUM}", "")
    nums = [int(m.group(1)) for i in list(existing_ids) + list(reserved)
            for m in [re.match(re.escape(prefix) + r"(\d{3,})$", i)] if m]
    n = (max(nums) + 1) if nums else 1
    return f"{prefix}{n:03d}"
