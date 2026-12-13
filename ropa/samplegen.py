"""Generates a synthetic project folder (fictional data) used by tests and the --selftest build check.

Run: python -m ropa.samplegen <output-folder>
"""
import csv
import json
import os
import random
import sys
from email.message import EmailMessage

from PIL import Image, ImageDraw, ImageFont


def _font(size):
    for p in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def text_image(lines, w=1650, size=34):
    f = _font(size)
    h = 120 + len(lines) * int(size * 1.6)
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    y = 60
    for ln in lines:
        d.text((70, y), ln, fill="black", font=f)
        y += int(size * 1.6)
    return img


def simple_pdf(path, lines, size=10):
    """Minimal one-page text PDF (Helvetica) without extra libraries."""
    def esc(t):
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    y, ops = 790, ["BT", f"/F1 {size} Tf"]
    for ln in lines:
        ops.append(f"1 0 0 1 50 {y} Tm ({esc(ln)}) Tj")
        y -= size + 5
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    with open(path, "wb") as fh:
        fh.write(out)


def make(folder):
    os.makedirs(folder, exist_ok=True)
    import docx
    from openpyxl import Workbook
    from pptx import Presentation
    from pptx.util import Inches

    # 1. Proposal (docx)
    d = docx.Document()
    d.add_heading("TB Mukt Janjati Abhiyan (TBMJA) - Project Proposal 2026-27", 0)
    d.add_heading("1. Objective", 1)
    d.add_paragraph("The objective of the project is active case finding of tuberculosis among tribal communities (PVTG) in "
                    "Gumla, Simdega and Khunti districts of Jharkhand. We expect to screen 2,00,000 people (2 lakh individuals) "
                    "in 2026-27 through door-to-door visits and screening camps.")
    d.add_heading("2. Data collection", 1)
    d.add_paragraph("Field screeners use the ODK Collect mobile app on tablets. For each person we record name, age, sex, mobile number, "
                    "village, GPS location, TB symptoms (cough, fever, weight loss) and sputum test results (CBNAAT/Truenat). "
                    "Children below 18 years who are household contacts of TB patients are also screened, with parental consent.")
    d.add_paragraph("Informed consent is taken on the tablet before screening using consent notice PF-TB-CN version 1.2; "
                    "consent is recorded in the ODK form (question consent_given).")
    d.add_heading("3. Systems and data flow", 1)
    d.add_paragraph("Data is synced to ODK Central hosted by our technology partner Futurelabs on AWS ap-south-1 (Mumbai region). "
                    "Presumptive TB cases are entered into Nikshay and a weekly line list is shared with the District TB Officer (DTO) "
                    "under the MoU with NHM Jharkhand. Aggregated indicators feed an Apache Superset dashboard for programme review.")
    d.add_paragraph("A pilot will use CAD4TB, an AI chest X-ray reading tool, to prioritise presumptive cases; every AI result is "
                    "reviewed by the Medical Officer before referral.")
    d.add_heading("4. Data retention", 1)
    d.add_paragraph("Individual-level records will be retained for 5 years after project closure as required by the donor agreement, "
                    "after which records are purged and a deletion certificate is issued by the vendor. Dashboards use block-level aggregation.")
    d.add_heading("5. Data processing agreement", 1)
    d.add_paragraph("A Data Processing Agreement with Futurelabs is under negotiation (pending signature).")
    t = d.add_table(rows=3, cols=2)
    for i, (a, b) in enumerate([("Role", "Access"), ("Field screener", "Own records only"), ("District coordinator", "District records, read-only")]):
        t.cell(i, 0).text, t.cell(i, 1).text = a, b
    d.add_paragraph("Role-based access is configured in ODK Central. Grievances can be raised on the PF helpline 1800-123-4567 in Hindi, Santhali or Mundari.")
    d.add_paragraph("Project lead: Name: Kavita Sharma, programme.lead@piramalfoundation.org")
    d.save(os.path.join(folder, "TBMJA_Project_Proposal.docx"))

    # 2. Field staff incentive (docx) - a second processing activity
    d = docx.Document()
    d.add_heading("Sahiya / ASHA incentive payment process", 0)
    d.add_paragraph("Purpose of this process is to pay performance incentives to ASHA (Sahiya) workers who refer presumptive TB cases. "
                    "We collect the ASHA's name, mobile number, bank account number and IFSC, and Aadhaar-linked DBT status. "
                    "Payment files are prepared in Microsoft Excel by the Finance team and uploaded to the bank portal. "
                    "Records are retained for 8 years as required under the Income-tax Act.")
    d.save(os.path.join(folder, "ASHA_Incentive_Process.docx"))

    # 3. Consent notice (digital PDF)
    simple_pdf(os.path.join(folder, "Consent_Notice_v1.2.pdf"), [
        "Consent Notice PF-TB-CN version 1.2", "",
        "Piramal Foundation will collect your name, age, sex, mobile number, village, GPS location,",
        "symptoms and TB test results to screen you for tuberculosis and link you to free treatment.",
        "Your data will be shared with the District TB Officer and entered in Nikshay.",
        "You may withdraw consent at any time by telling the field screener or calling 1800-123-4567.",
        "For a child under 18, consent is given by the parent or guardian.",
        "Complaints: grievance@piramalfoundation.org. You may also complain to the Data Protection Board of India."])

    # 4. Scanned MoU (image-only PDF) -> needs OCR
    img = text_image(["MEMORANDUM OF UNDERSTANDING", "between National Health Mission Jharkhand and Piramal Foundation",
                      "Clause 4. Piramal Foundation shall share the weekly line list", "of presumptive TB patients with the District TB Officer.",
                      "Clause 6. Data shall be stored only in India.", "Clause 7. The MoU is valid till 31 March 2028."])
    img.save(os.path.join(folder, "MoU_NHM_Jharkhand_scanned.pdf"), "PDF", resolution=200)

    # 5. XLSForm
    wb = Workbook()
    ws = wb.active
    ws.title = "survey"
    ws.append(["type", "name", "label::English", "constraint", "relevant"])
    for row in [("acknowledge", "consent_given", "Consent obtained as per notice PF-TB-CN v1.2", "", ""),
                ("text", "name", "Name of person", "", ""), ("integer", "age", "Age in years", ". >= 0 and . <= 110", ""),
                ("select_one sex", "sex", "Sex", "", ""), ("text", "mobile", "Mobile number", "", ""),
                ("text", "aadhaar_last4", "Aadhaar last 4 digits (optional)", "", ""),
                ("geopoint", "gps", "Household GPS", "", ""), ("select_multiple symptoms", "symptoms", "TB symptoms", "", ""),
                ("image", "sputum_slip", "Photo of sputum slip", "", ""), ("select_one result", "naat_result", "NAAT result", "", "")]:
        ws.append(list(row))
    st = wb.create_sheet("settings")
    st.append(["form_id", "version", "form_title"])
    st.append(["tbmja_screening", "2026101", "TBMJA Screening"])
    wb.create_sheet("choices").append(["list_name", "name", "label"])
    wb.save(os.path.join(folder, "TBMJA_Screening_XLSForm.xlsx"))

    # 6. Personal-data dataset (fictional) - must be read as headers only
    random.seed(7)
    with open(os.path.join(folder, "Beneficiary_Linelist_Oct2026.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["beneficiary_id", "name", "age", "sex", "mobile", "village", "naat_result"])
        for i in range(250):
            w.writerow([f"B{i:05d}", f"Person {i}", random.randint(1, 80), random.choice("MF"),
                        f"9{random.randint(100000000, 999999999)}", f"Village {i % 17}", random.choice(["MTB detected", "Not detected"])])

    # 7. Vendor email (.eml) with attachment
    m = EmailMessage()
    m["Subject"] = "TBMJA hosting and security details"
    m["From"] = "ops@futurelabs.example"
    m["To"] = "programme.lead@piramalfoundation.org"
    m["Date"] = "Mon, 02 Nov 2026 10:00:00 +0530"
    m.set_content("Hi team,\nODK Central and PostgreSQL are hosted on AWS ap-south-1. Disks are encrypted at rest with AES-256 and all "
                  "traffic uses TLS 1.2. Automated daily backups are retained for 30 days. Our last VAPT was completed on 15/03/2026 by a "
                  "CERT-In empanelled auditor and we are ISO 27001 certified. Audit logs are kept in CloudWatch for 1 year.\nRegards, Ops")
    m.add_attachment("Sub-processor: Amazon Web Services (India). Support desk tooling: Zoho Desk.", filename="subprocessors.txt")
    with open(os.path.join(folder, "Vendor_Security_Email.eml"), "wb") as fh:
        fh.write(bytes(m))

    # 8. Dashboard deck
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "TBMJA screening cascade dashboard (Apache Superset)"
    s.placeholders[1].text = "Screened -> presumptive -> tested -> diagnosed -> on treatment\nBlock-level aggregation; no names shown\nRefreshed daily from ODK Central"
    prs.save(os.path.join(folder, "Dashboard_Design.pptx"))

    # 9. DHIS2 metadata
    with open(os.path.join(folder, "dhis2_metadata.json"), "w", encoding="utf-8") as fh:
        json.dump({"programs": [{"name": "TBMJA Case Tracking"}],
                   "trackedEntityAttributes": [{"name": "Full name", "valueType": "TEXT"}, {"name": "Date of birth", "valueType": "DATE"},
                                               {"name": "Phone number", "valueType": "PHONE_NUMBER"}],
                   "dataElements": [{"name": "Treatment outcome", "valueType": "TEXT"}]}, fh)

    # 10. Photo of a notice board (OCR)
    text_image(["PIRAMAL FOUNDATION - TB SCREENING CAMP", "Your data is used only for TB care.",
                "Helpline 1800-123-4567"], w=1300, size=40).save(os.path.join(folder, "camp_notice_photo.jpg"))
    return folder


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.getcwd(), "TBMJA_Sample_Project")
    print(make(out))
