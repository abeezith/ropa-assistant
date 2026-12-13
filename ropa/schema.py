"""Reads the ROPA template: columns, groups, dropdown lists and which column uses which list.

Everything is read from the workbook at runtime, so when the DPO updates the template
(new dropdown values, renamed columns) the tool follows without a code change.
"""
from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter

HEADER_ROW = 2
GROUP_ROW = 1
FIRST_DATA_ROW = 3

# Columns the Instructions tab marks mandatory (matched by prefix, case-insensitive).
MANDATORY_PREFIXES = [
    "activity id", "activity name", "department", "owner name", "lawful basis",
    "purpose of processing", "data principal categories", "categories of personal data",
    "retention period", "risk rating",
]

# Fields the tool manages itself (not asked of the AI).
AUTO_FIELDS = {
    "Activity ID", "Approval Status", "Version", "Last Reviewed Date", "Next Review Date",
    "Owner Name", "Owner Role", "Owner Email", "Last Audit / Review Notes", "Open Mitigation Actions",
}

# Short extraction hints for the AI, keyed by header. Glossary text from the template is added too.
FIELD_HINTS = {
    "Activity Name": "Short verb-noun name of this processing activity, e.g. 'Presumptive TB screening & referral via ODK'.",
    "Department / Function": "PF function that owns the activity.",
    "Programme": "PF programme this activity belongs to.",
    "State(s) / Geography": "States/districts where data is collected or processed, comma-separated.",
    "Data Principal Categories": "Whose data: e.g. beneficiaries, presumptive TB patients, household members, ASHAs, employees, fellows.",
    "Children's Data?": "Yes if any data principal is under 18 (Section 2(f)).",
    "Vulnerable Group?": "Yes if tribal/PVTG, pregnant women, PLHIV, persons with disability, elderly, migrants, TB patients etc.",
    "Vulnerable Group - Description": "Which vulnerable groups and why.",
    "Approx Record Volume": "Number of data principals/records per year, as a bucket.",
    "Categories of Personal Data": "Itemised data fields collected, e.g. name, age, sex, mobile, address, GPS, Aadhaar, ABHA, symptoms, test results.",
    "Sensitivity Classification": "Highest sensitivity; use Mixed-Sensitive when several sensitive classes apply.",
    "Source of Data": "Where the data comes from.",
    "Collection Channel": "Main channel used to collect the data.",
    "Purpose of Processing": "Specific purpose(s) in plain language.",
    "Lawful Basis": "Section 6 consent or a Section 7 legitimate use. Pick the option whose MEANING fits: consent forms => Section 6; government programme delivery/State function => the State option; medical emergency, epidemic, employment etc.",
    "Notice ID + Version": "Identifier/version of the privacy or consent notice shown to data principals.",
    "Consent Artifact ID": "Where consent is recorded: form ID/version, consent question name, audio log, register.",
    "Consent Manager Used?": "Yes only if a registered DPDP Consent Manager is used.",
    "Mechanism for Withdrawal": "How a data principal withdraws consent (must be as easy as giving it).",
    "System(s) Used": "Every system touching the data: ODK, DHIS2, AMRIT, Nikshay, Superset, Google Drive, Excel, WhatsApp etc.",
    "Storage Location": "Where the data is stored (India cloud region, on-prem, outside India).",
    "Data Flow Diagram Ref": "Reference/file name of a data flow diagram if one exists.",
    "Feeds Dashboard?": "Yes if data flows to a BI dashboard.",
    "Dashboard / BI System Name": "Dashboard tools/names.",
    "Feeds AI Model?": "Yes if data is used by an AI/ML model, chatbot or LLM.",
    "AI Model / Vendor Name": "AI model, product or vendor names.",
    "Automated Decision-Making?": "Yes if an algorithm makes or drives a decision about a person.",
    "Human-in-the-Loop Point": "Where a human reviews automated output before it affects the person.",
    "Internal Sharing (teams)": "PF teams that receive the data.",
    "External Sharing (entities)": "Non-government external entities receiving personal data (partners, donors, researchers).",
    "Government Sharing": "Government bodies receiving personal data (NHM, NTEP/Nikshay, DTO etc.).",
    "Processor(s)": "Vendors processing data on PF's behalf (cloud, SMS/WhatsApp, IT vendors).",
    "Sub-processor(s)": "Vendors used by the processors.",
    "DPA Status": "Status of Data Processing Agreement with processors.",
    "DPA Signed Date": "Date DPA was signed (YYYY-MM-DD).",
    "Cross-border Transfer?": "Yes if any data leaves India (SaaS, AI APIs, analytics, CDN).",
    "Cross-border Countries": "Countries data goes to.",
    "Public Disclosure?": "Yes if personal data/photos/case stories are published.",
    "Encryption at Rest": "Encryption of stored data.",
    "Encryption in Transit": "Transport encryption.",
    "Access Roles (RBAC)": "Roles with access and their rights.",
    "Access Review Cadence": "How often access rights are reviewed.",
    "Audit Log Location": "Where access/audit logs are kept (Rule 6 requires logs kept >= 1 year).",
    "Backup Strategy": "Backup frequency and location.",
    "Vendor Security Attestation": "ISO 27001, SOC 2, CERT-In empanelled audit etc.",
    "Last VAPT Date": "Date of last vulnerability assessment / penetration test (YYYY-MM-DD).",
    "Retention Period": "How long personal data is kept.",
    "Retention Justification": "Why that period (programme guideline, law, donor requirement).",
    "Deletion Mechanism": "How data is deleted at end of retention.",
    "Deletion Evidence Type": "Proof of deletion (purge log, system report, certificate).",
    "Anonymisation Standard": "Technique used before analysis/sharing and when.",
    "Backup Retention": "How long backups are kept.",
    "Rights Mechanism (Access/Correct/Erase/Nominate)": "How data principals exercise access, correction, erasure and nomination rights.",
    "Grievance Channel": "Helpline/email/field process for grievances.",
    "Grievance Languages": "Languages grievances can be raised in.",
    "Grievance TAT (days)": "Days to resolve a grievance (max 90 under Rule 14(3)).",
    "Escalation Path": "Who grievances escalate to.",
    "DPIA Required?": "Yes if children, biometric, large-scale health, automated decisions, novel AI or High risk.",
    "DPIA ID": "Reference of the DPIA document.",
    "SDF Threshold Flag": "Yes if this activity materially adds to Significant Data Fiduciary thresholds.",
    "Risk Rating": "High/Medium/Low from volume, sensitivity, vulnerability and third-party exposure.",
    "Breach Playbook Ref": "Breach response playbook reference.",
}


@dataclass
class Field:
    header: str
    col: str
    idx: int
    group: str
    list_name: Optional[str] = None
    allowed: list = field(default_factory=list)
    kind: str = "text"  # text | dropdown | date | email | int
    mandatory: bool = False
    desc: str = ""
    hint: str = ""

    def to_dict(self):
        return {
            "header": self.header, "col": self.col, "idx": self.idx, "group": self.group,
            "list_name": self.list_name, "allowed": self.allowed, "kind": self.kind,
            "mandatory": self.mandatory, "desc": self.desc, "hint": self.hint,
            "auto": self.header in AUTO_FIELDS,
        }


@dataclass
class Schema:
    fields: list
    lists: dict
    groups: list  # [(group title, [headers])]
    ropa_sheet: str = "ROPA"
    card_sheet: Optional[str] = None
    lists_sheet: str = "Lists"
    list_ranges: dict = field(default_factory=dict)  # list name -> "Lists!$A$3:$A$17"

    @property
    def by_header(self):
        return {f.header: f for f in self.fields}

    @property
    def headers(self):
        return [f.header for f in self.fields]

    def to_dict(self):
        return {"fields": [f.to_dict() for f in self.fields], "lists": self.lists,
                "groups": [{"title": g, "headers": h} for g, h in self.groups]}


def _range_cols(ref: str):
    """'N3:O60' -> ['N','O']; 'C3:C60' -> ['C']"""
    ref = ref.replace("$", "")
    if ":" in ref:
        a, b = ref.split(":")
    else:
        a = b = ref
    ca = re.match(r"[A-Z]+", a).group(0)
    cb = re.match(r"[A-Z]+", b).group(0)
    return [get_column_letter(i) for i in range(column_index_from_string(ca), column_index_from_string(cb) + 1)]


def _validations_from_xml(path: str, sheet_name: str):
    """Return [(sqref, formula)] for both x14 (Excel extension) and standard list validations."""
    out = []
    with zipfile.ZipFile(path) as z:
        wb_xml = ET.fromstring(z.read("xl/workbook.xml"))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
              "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {r.get("Id"): r.get("Target") for r in rels}
        target = None
        for s in wb_xml.find("m:sheets", ns):
            if s.get("name") == sheet_name:
                rid = s.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                target = rid_to_target.get(rid)
        if not target:
            return out
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        xml = z.read(target).decode("utf8", "ignore")
    # x14 validations
    for m in re.finditer(r"<x14:dataValidation\b[^>]*type=\"list\"[^>]*>(.*?)</x14:dataValidation>", xml, re.S):
        body = m.group(1)
        f = re.search(r"<xm:f>([^<]+)</xm:f>", body)
        sq = re.search(r"<xm:sqref>([^<]+)</xm:sqref>", body)
        if f and sq:
            out.append((sq.group(1), f.group(1)))
    # standard validations
    for m in re.finditer(r"<dataValidation\b([^>]*)>(.*?)</dataValidation>", xml, re.S):
        attrs, body = m.group(1), m.group(2)
        if 'type="list"' not in attrs:
            continue
        sq = re.search(r'sqref="([^"]+)"', attrs)
        f = re.search(r"<formula1>([^<]+)</formula1>", body)
        if f and sq:
            out.append((sq.group(1), f.group(1).replace("&amp;", "&")))
    return out


def load_schema(template_path: str) -> Schema:
    wb = load_workbook(template_path, read_only=False, data_only=True)
    ws = wb["ROPA"] if "ROPA" in wb.sheetnames else wb.worksheets[1]
    lists_ws = wb["Lists"] if "Lists" in wb.sheetnames else None

    # Lists: row 2 = list names, rows 3.. = values
    lists, list_ranges, col_to_list = {}, {}, {}
    if lists_ws is not None:
        for c in range(1, lists_ws.max_column + 1):
            name = lists_ws.cell(2, c).value
            if not name:
                continue
            vals = []
            r = 3
            while r <= lists_ws.max_row:
                v = lists_ws.cell(r, c).value
                if v is None or str(v).strip() == "":
                    break
                vals.append(str(v).strip())
                r += 1
            letter = get_column_letter(c)
            lists[str(name)] = vals
            col_to_list[letter] = str(name)
            list_ranges[str(name)] = f"Lists!${letter}$3:${letter}${2 + max(len(vals), 1)}"

    # Groups from merged/labelled row 1
    group_at = {}
    current = ""
    for c in range(1, ws.max_column + 1):
        v = ws.cell(GROUP_ROW, c).value
        if v:
            current = str(v).strip()
        group_at[c] = current

    # Glossary from Instructions
    glossary = {}
    if "Instructions" in wb.sheetnames:
        ins = wb["Instructions"]
        for r in range(1, ins.max_row + 1):
            a, b = ins.cell(r, 1).value, ins.cell(r, 2).value
            if a and b:
                glossary[str(a).strip().lower()] = str(b).strip()

    fields = []
    for c in range(1, ws.max_column + 1):
        h = ws.cell(HEADER_ROW, c).value
        if not h:
            continue
        h = str(h).strip()
        f = Field(header=h, col=get_column_letter(c), idx=c, group=group_at.get(c, ""))
        hl = h.lower()
        f.mandatory = any(hl.startswith(p) for p in MANDATORY_PREFIXES)
        if "date" in hl:
            f.kind = "date"
        elif "email" in hl:
            f.kind = "email"
        elif "(days)" in hl:
            f.kind = "int"
        f.desc = glossary.get(hl, "")
        f.hint = FIELD_HINTS.get(h, "")
        fields.append(f)

    # Map dropdown validations to columns
    by_col = {f.col: f for f in fields}
    for sqref, formula in _validations_from_xml(template_path, ws.title):
        m = re.search(r"\$?([A-Z]+)\$?\d+", formula.split("!")[-1])
        if not m:
            continue
        lname = col_to_list.get(m.group(1))
        if not lname:
            continue
        for part in sqref.split():
            for col in _range_cols(part):
                if col in by_col:
                    by_col[col].list_name = lname
                    by_col[col].allowed = lists.get(lname, [])
                    by_col[col].kind = "dropdown"

    groups, seen = [], {}
    for f in fields:
        if f.group not in seen:
            seen[f.group] = []
            groups.append((f.group, seen[f.group]))
        seen[f.group].append(f.header)

    card = None
    for name in wb.sheetnames:
        if name in ("Sheet1", "Activity Card"):
            card = name
    wb.close()
    return Schema(fields=fields, lists=lists, groups=groups, ropa_sheet=ws.title, card_sheet=card,
                  list_ranges=list_ranges)


def normalize_choice(value, allowed):
    """Map a free-text value to one of the allowed dropdown values (case/space/fuzzy tolerant)."""
    if value is None:
        return ""
    v = str(value).strip()
    if not v or not allowed:
        return v
    low = {a.lower(): a for a in allowed}
    if v.lower() in low:
        return low[v.lower()]

    def squash(s):
        return re.sub(r"[^a-z0-9]", "", s.lower())

    sq = {squash(a): a for a in allowed}
    if squash(v) in sq:
        return sq[squash(v)]
    # value contains an allowed option or vice versa (e.g. "Yes - camp photos" -> "Yes")
    for a in sorted(allowed, key=len, reverse=True):
        if len(a) >= 2 and re.search(r"(?<![a-z0-9])" + re.escape(a.lower()) + r"(?![a-z0-9])", v.lower()):
            return a
    # Match by meaning first ("... - Medical Emergency"), because list labels may number Section 7 clauses differently
    for a in allowed:
        if " - " in a:
            desc = a.split(" - ", 1)[1].lower()
            keys = [k.strip() for k in re.split(r"[/,]", desc) if len(k.strip()) >= 4]
            if keys and any(k in v.lower() for k in keys):
                return a
    # Section numbers e.g. "7(1)(b)" / "Section 6"
    m = re.search(r"7\s*\(?1?\)?\s*\(([a-i])\)", v.lower())
    if m:
        for a in allowed:
            if f"({m.group(1)})" in a.lower():
                return a
    if re.search(r"\bsection\s*6\b|\bconsent\b", v.lower()):
        for a in allowed:
            if "section 6" in a.lower():
                return a
    import difflib
    best = difflib.get_close_matches(v, allowed, n=1, cutoff=0.75)
    return best[0] if best else ""
