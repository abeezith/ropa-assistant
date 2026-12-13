"""Generic stand-in ROPA template (same 72-column layout, neutral dropdown lists).

Used by tests and the CI self-test so the organisation's own template never has to live in a
public repository. Real users point the app at their organisation's template in Settings.
"""
from __future__ import annotations

import sys

GROUPS = [
    ("A. Basic Process Information", ["Activity ID", "Activity Name", "Department / Function", "Programme", "State(s) / Geography",
                                      "Owner Name", "Owner Role", "Owner Email", "Approval Status", "Version", "Last Reviewed Date",
                                      "Next Review Date"]),
    ("B. Data Principal & Data Categories", ["Data Principal Categories", "Children's Data?", "Vulnerable Group?",
                                             "Vulnerable Group - Description", "Approx Record Volume", "Categories of Personal Data",
                                             "Sensitivity Classification", "Source of Data", "Collection Channel"]),
    ("C. Purpose & Lawful Basis", ["Purpose of Processing", "Lawful Basis", "Notice ID + Version", "Consent Artifact ID",
                                   "Consent Manager Used?", "Mechanism for Withdrawal"]),
    ("D. Systems & Data Flow", ["System(s) Used", "Storage Location", "Data Flow Diagram Ref", "Feeds Dashboard?",
                                "Dashboard / BI System Name", "Feeds AI Model?", "AI Model / Vendor Name", "Automated Decision-Making?",
                                "Human-in-the-Loop Point"]),
    ("E. Sharing & Processors", ["Internal Sharing (teams)", "External Sharing (entities)", "Government Sharing", "Processor(s)",
                                 "Sub-processor(s)", "DPA Status", "DPA Signed Date", "Cross-border Transfer?", "Cross-border Countries",
                                 "Public Disclosure?"]),
    ("F. Security & Access", ["Encryption at Rest", "Encryption in Transit", "Access Roles (RBAC)", "Access Review Cadence",
                              "Audit Log Location", "Backup Strategy", "Vendor Security Attestation", "Last VAPT Date"]),
    ("G. Retention & Deletion", ["Retention Period", "Retention Justification", "Deletion Mechanism", "Deletion Evidence Type",
                                 "Anonymisation Standard", "Backup Retention"]),
    ("H. Rights & Grievance Handling", ["Rights Mechanism (Access/Correct/Erase/Nominate)", "Grievance Channel", "Grievance Languages",
                                        "Grievance TAT (days)", "Escalation Path"]),
    ("I. Risk & Review", ["DPIA Required?", "DPIA ID", "SDF Threshold Flag", "Risk Rating", "Open Mitigation Actions",
                          "Breach Playbook Ref", "Last Audit / Review Notes"]),
]

LISTS = {
    "dept": ["Programme", "Operations", "HR", "Finance", "IT", "Admin", "Other"],
    "programme": ["Programme A", "Programme B", "Other"],
    "approval": ["Draft", "Under Review", "Reviewed", "Approved", "Needs Revision", "Retired"],
    "yn": ["Yes", "No", "N/A"],
    "volume": ["<1,000", "1,000–10,000", "10,000–100,000", "100,000–1M", "1M–10M", ">10M"],
    "sensitivity": ["General", "Aadhaar", "Financial", "Health", "Biometric", "Children", "Location", "Mixed-Sensitive"],
    "source": ["Direct from DP", "Observed", "Derived/Inferred", "Third-party", "Government System"],
    "channel": ["Mobile App", "Web Form", "Paper Form", "IVR / Phone", "Field Camp", "Email", "API", "Manual Upload"],
    "lawful": ["Section 6 - Consent", "Section 7(a) - Voluntarily Provided", "Section 7(b) - State Benefit / Service",
               "Section 7(c) - State Function under Law", "Section 7(d) - Legal Obligation to Disclose",
               "Section 7(e) - Court Order / Judgment", "Section 7(f) - Medical Emergency", "Section 7(g) - Epidemic / Public Health",
               "Section 7(h) - Disaster / Public Order", "Section 7(i) - Employment", "Hybrid (multiple bases)"],
    "storage_loc": ["India - On-Prem", "India - Cloud (AWS)", "India - Cloud (Azure)", "India - Cloud (GCP)", "India - Other Cloud",
                    "Outside India", "Mixed"],
    "dpa": ["Signed", "Pending", "Not Required", "Not Applicable", "Expired"],
    "enc": ["AES-256", "TLS 1.2", "TLS 1.3", "Other", "None", "N/A"],
    "cadence": ["Monthly", "Quarterly", "Half-Yearly", "Annually", "Ad-hoc", "Never"],
    "risk": ["High", "Medium", "Low"],
}

COLUMN_LIST = {
    "Department / Function": "dept", "Programme": "programme", "Approval Status": "approval", "Approx Record Volume": "volume",
    "Sensitivity Classification": "sensitivity", "Source of Data": "source", "Collection Channel": "channel", "Lawful Basis": "lawful",
    "Storage Location": "storage_loc", "DPA Status": "dpa", "Encryption at Rest": "enc", "Encryption in Transit": "enc",
    "Access Review Cadence": "cadence", "Risk Rating": "risk",
    **{h: "yn" for h in ["Children's Data?", "Vulnerable Group?", "Consent Manager Used?", "Feeds Dashboard?", "Feeds AI Model?",
                         "Automated Decision-Making?", "Cross-border Transfer?", "Public Disclosure?", "DPIA Required?", "SDF Threshold Flag"]},
}


def make_template(path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wb = Workbook()
    ins = wb.active
    ins.title = "Instructions"
    ins["A1"] = "Record of Processing Activities (ROPA) - generic test template"
    ins["A3"] = "Note"
    ins["B3"] = "Stand-in template for automated tests. Use your organisation's template in production."
    ins["A5"] = "Column Glossary"

    ws = wb.create_sheet("ROPA")
    headers = []
    col = 1
    for title, hs in GROUPS:
        ws.cell(1, col).value = title
        ws.cell(1, col).font = Font(bold=True, color="FFFFFF")
        ws.cell(1, col).fill = PatternFill("solid", fgColor="2E75B6")
        ws.merge_cells(start_row=1, start_column=col, end_row=1, end_column=col + len(hs) - 1)
        for h in hs:
            c = ws.cell(2, col)
            c.value = h
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3864")
            c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(col)].width = 22
            headers.append((h, get_column_letter(col)))
            col += 1
    for r in range(3, 61):
        for c in range(1, col):
            cell = ws.cell(r, c)
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C3"

    lists = wb.create_sheet("Lists")
    lists["A1"] = "Dropdown Lists (do not delete)"
    ranges = {}
    for i, (name, vals) in enumerate(LISTS.items(), 1):
        letter = get_column_letter(i)
        lists.cell(2, i).value = name
        for j, v in enumerate(vals, 3):
            lists.cell(j, i).value = v
        ranges[name] = f"Lists!${letter}$3:${letter}${2 + len(vals)}"
    by_list = {}
    for h, letter in headers:
        if h in COLUMN_LIST:
            by_list.setdefault(COLUMN_LIST[h], []).append(letter)
    for name, cols in by_list.items():
        dv = DataValidation(type="list", formula1="=" + ranges[name], allow_blank=True)
        for letter in cols:
            dv.add(f"{letter}3:{letter}60")
        ws.add_data_validation(dv)

    card = wb.create_sheet("Sheet1", 2)
    r = 1
    for title, hs in GROUPS:
        card.cell(r, 1).value = title
        for h in hs:
            card.cell(r, 2).value = h
            r += 1
    cl = wb.create_sheet("Change Log", 3)
    cl.append(["Version", "Date", "Change Summary", "Changed By", "Approved By"])
    wb.move_sheet("Lists", offset=10)
    wb.save(path)
    return path


if __name__ == "__main__":
    print(make_template(sys.argv[1] if len(sys.argv) > 1 else "ROPA_Template_TEST.xlsx"))
