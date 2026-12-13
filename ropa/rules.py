"""DPDP consistency checks for one ROPA row.

Sources: DPDP Act 2023, DPDP Rules 2025 (G.S.R. 846(E), 13 Nov 2025) and the rules written in the
template's Instructions tab. Findings are guidance for the owner, not legal advice.
"""
from __future__ import annotations

import datetime as dt
import re

ID_RE = re.compile(r"^PF-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d{3}$")
NONE_WORDS = {"", "none", "no", "n/a", "na", "nil", "not applicable", "-", "not known", "unknown", "tbd"}
FOREIGN_HINTS = re.compile(r"openai|chatgpt|gpt-|claude|anthropic|gemini|google analytics|mailchimp|zoom|salesforce|twilio|surveycto|commcare", re.I)
VOLUME_ORDER = ["<1,000", "1,000–10,000", "10,000–100,000", "100,000–1M", "1M–10M", ">10M"]


def _v(f, h):
    v = f.get(h, "")
    return "" if v is None else str(v).strip()


def _empty(x):
    return x.strip().lower() in NONE_WORDS


def _yes(x):
    return x.strip().lower() == "yes"


def _date(x):
    if not x:
        return None
    if isinstance(x, (dt.date, dt.datetime)):
        return x if isinstance(x, dt.date) and not isinstance(x, dt.datetime) else x.date()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%b %Y", "%B %Y"):
        try:
            return dt.datetime.strptime(x.strip()[:20], fmt).date()
        except ValueError:
            continue
    return None


def suggested_risk(f):
    """High / Medium / Low from sensitivity, children, volume, AI/ADM and external exposure."""
    sens = _v(f, "Sensitivity Classification")
    vol = _v(f, "Approx Record Volume")
    big = vol in VOLUME_ORDER[3:]
    score = 0
    if _yes(_v(f, "Children's Data?")):
        score += 3
    if sens in ("Biometric", "Aadhaar", "Children"):
        score += 3
    elif sens in ("Health", "Financial", "Mixed-Sensitive"):
        score += 2
    elif sens == "Location":
        score += 1
    if _yes(_v(f, "Vulnerable Group?")):
        score += 1
    if big:
        score += 2
    elif vol in VOLUME_ORDER[2:3]:
        score += 1
    if _yes(_v(f, "Automated Decision-Making?")):
        score += 2
    if _yes(_v(f, "Feeds AI Model?")):
        score += 1
    if _yes(_v(f, "Cross-border Transfer?")):
        score += 1
    if not _empty(_v(f, "External Sharing (entities)")):
        score += 1
    if score >= 5:
        return "High"
    if score >= 2:
        return "Medium"
    return "Low"


def check(f: dict, schema, all_ids=None, today=None) -> list:
    """Return findings: [{severity, field, message, ref, fix}] (severity: blocker|warning|info)."""
    today = today or dt.date.today()
    out = []

    def add(sev, field, msg, ref="", fix=None):
        out.append({"severity": sev, "field": field, "message": msg, "ref": ref, "fix": fix})

    by = schema.by_header
    # 1. mandatory + dropdown validity
    for fd in schema.fields:
        val = _v(f, fd.header)
        if fd.mandatory and not val:
            add("blocker", fd.header, f"'{fd.header}' is mandatory.", "Template: mandatory columns")
        if fd.kind == "dropdown" and val and fd.allowed and val not in fd.allowed:
            add("blocker", fd.header, f"'{val}' is not an allowed value. Pick one of: {', '.join(fd.allowed)}.", "Template dropdown")
        if fd.kind == "date" and val and not _date(val):
            add("warning", fd.header, "Use date format YYYY-MM-DD.", "")
        if fd.kind == "email" and val and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", val):
            add("warning", fd.header, "Not a valid email address.", "")

    # 2. Activity ID
    aid = _v(f, "Activity ID")
    if aid and not ID_RE.match(aid):
        add("warning", "Activity ID", "Activity ID should follow PF-<FUNCTION>-<###>, e.g. PF-TB-ODK-001.", "Template convention")
    if aid and all_ids and all_ids.count(aid) > 1:
        add("blocker", "Activity ID", f"Duplicate Activity ID {aid} in the register.", "")

    lawful = _v(f, "Lawful Basis")
    children = _yes(_v(f, "Children's Data?"))
    sens = _v(f, "Sensitivity Classification")
    ai = _yes(_v(f, "Feeds AI Model?"))
    adm = _yes(_v(f, "Automated Decision-Making?"))
    risk = _v(f, "Risk Rating")
    vol = _v(f, "Approx Record Volume")

    # 3. Consent
    if lawful.lower().startswith("section 6"):
        if _empty(_v(f, "Consent Artifact ID")):
            add("blocker", "Consent Artifact ID", "Consent is the lawful basis, so the consent record (form ID, audio log, register) must be referenced. PF bears the burden of proof that consent was obtained.",
                "DPDP s.6(10); Template rule")
        if _empty(_v(f, "Notice ID + Version")):
            add("warning", "Notice ID + Version", "Reference the notice served before consent (itemised data, purpose, how to withdraw, how to complain to the Board).",
                "DPDP s.5; Rule 3")
        if _empty(_v(f, "Mechanism for Withdrawal")):
            add("blocker", "Mechanism for Withdrawal", "Describe how consent is withdrawn; it must be as easy as giving consent.", "DPDP s.6(4)")
    if lawful.lower().startswith("hybrid"):
        add("info", "Lawful Basis", "Multiple bases: note in Purpose which data/purpose relies on which basis.", "DPDP s.4")

    # 4. Children
    if children:
        if not _yes(_v(f, "DPIA Required?")):
            add("blocker", "DPIA Required?", "Children's data is processed, so the template requires a DPIA.", "Template DPIA trigger", "Yes")
        add("warning", "Children's Data?", "Link the verifiable parental-consent SOP, unless a Fourth Schedule exemption applies (e.g. health services by clinical establishments, education, State welfare). No tracking, behavioural monitoring or targeted advertising of children.",
            "DPDP s.9; Rule 10; Fourth Schedule")
        if ai or adm:
            add("warning", "Feeds AI Model?", "AI/automated processing of children's data: confirm it cannot cause detrimental effect or amount to behavioural monitoring/profiling.", "DPDP s.9(2)-(3)")

    # 5. DPIA triggers
    triggers = []
    if sens in ("Biometric", "Children"):
        triggers.append(sens.lower() + " data")
    if sens in ("Health", "Mixed-Sensitive") and vol in VOLUME_ORDER[3:]:
        triggers.append("large-scale health data")
    if adm:
        triggers.append("automated decision-making")
    if ai:
        triggers.append("AI model")
    if risk == "High":
        triggers.append("High risk rating")
    if triggers and not _yes(_v(f, "DPIA Required?")) and not children:
        add("blocker", "DPIA Required?", "DPIA needed because of: " + ", ".join(triggers) + ".", "Template DPIA trigger", "Yes")
    if _yes(_v(f, "DPIA Required?")) and _empty(_v(f, "DPIA ID")):
        add("warning", "DPIA ID", "Link the DPIA document.", "Template")

    # 6. Processors / DPA
    procs = _v(f, "Processor(s)")
    dpa = _v(f, "DPA Status")
    if not _empty(procs):
        if dpa in ("", "Pending", "Expired", "Not Required", "Not Applicable"):
            add("blocker", "DPA Status", f"Processor(s) listed ({procs[:60]}) but DPA status is '{dpa or 'blank'}'. A signed DPA is required before sharing data.",
                "DPDP s.8(2); Rule 6; Template vendor governance")
        if dpa == "Signed" and _empty(_v(f, "DPA Signed Date")):
            add("warning", "DPA Signed Date", "Record the DPA signing date.", "")
    if not _empty(_v(f, "Sub-processor(s)")) and _empty(procs):
        add("warning", "Processor(s)", "Sub-processors listed but no processor.", "")

    # 7. Cross-border
    xb = _v(f, "Cross-border Transfer?")
    if _yes(xb) and _empty(_v(f, "Cross-border Countries")):
        add("blocker", "Cross-border Countries", "List the countries data goes to.", "DPDP s.16; Rule 15")
    if _yes(xb):
        add("info", "Cross-border Transfer?", "Transfer is currently allowed (no restricted-country list notified yet); keep the country list current and re-check if MeitY notifies restrictions.", "DPDP s.16; Rule 15")
    mention = " ".join(_v(f, h) for h in ("System(s) Used", "AI Model / Vendor Name", "Processor(s)", "Sub-processor(s)"))
    if not _yes(xb) and FOREIGN_HINTS.search(mention):
        add("warning", "Cross-border Transfer?", "Foreign-hosted services are listed (" + ", ".join(sorted(set(m.group(0) for m in FOREIGN_HINTS.finditer(mention))))
            + "). If personal data reaches them, mark cross-border transfer Yes.", "DPDP s.16", "Yes")

    # 8. AI / ADM / dashboards
    if ai and _empty(_v(f, "AI Model / Vendor Name")):
        add("blocker", "AI Model / Vendor Name", "Name the AI model/vendor that receives the data.", "Template")
    if adm and _empty(_v(f, "Human-in-the-Loop Point")):
        add("blocker", "Human-in-the-Loop Point", "Automated decisions about a person need a defined human-review point.", "Template; DPDP s.8(3) accuracy")
    if _yes(_v(f, "Feeds Dashboard?")):
        if _empty(_v(f, "Dashboard / BI System Name")):
            add("warning", "Dashboard / BI System Name", "Name the dashboard/BI system.", "")
        if _empty(_v(f, "Anonymisation Standard")):
            add("warning", "Anonymisation Standard", "Dashboards should show aggregated or pseudonymised data; record the technique.", "DPDP s.8(5); Rule 6")

    # 9. Security
    if sens and sens != "General":
        if _v(f, "Encryption at Rest") in ("", "None", "N/A"):
            add("blocker", "Encryption at Rest", "Sensitive personal data must be protected at rest (encryption, masking or tokenisation).", "Rule 6")
        if _v(f, "Encryption in Transit") in ("", "None", "N/A"):
            add("blocker", "Encryption in Transit", "Use TLS 1.2+ for data in transit.", "Rule 6")
        if _v(f, "Access Review Cadence") in ("", "Never"):
            add("warning", "Access Review Cadence", "Review access to sensitive data at least quarterly.", "Rule 6")
    if _empty(_v(f, "Audit Log Location")):
        add("warning", "Audit Log Location", "Record where access logs are kept; logs must be retained at least 1 year.", "Rule 6")
    if _empty(_v(f, "Backup Strategy")):
        add("warning", "Backup Strategy", "Describe backups (needed for continuity if data is compromised).", "Rule 6")
    vapt = _date(_v(f, "Last VAPT Date"))
    if vapt and (today - vapt).days > 365:
        add("warning", "Last VAPT Date", f"Last VAPT was {vapt.isoformat()} (over 12 months ago).", "Rule 6")

    # 10. Retention / deletion
    if not _empty(_v(f, "Retention Period")):
        if _empty(_v(f, "Retention Justification")):
            add("warning", "Retention Justification", "Justify the retention period (law, programme guideline, donor requirement).", "DPDP s.8(7)")
        if _empty(_v(f, "Deletion Mechanism")):
            add("warning", "Deletion Mechanism", "Describe how data is erased when the purpose ends or consent is withdrawn.", "DPDP s.8(7); Rule 8")
        if _empty(_v(f, "Deletion Evidence Type")):
            add("warning", "Deletion Evidence Type", "Record how deletion is proven (purge log, system report, certificate).", "Template")
    if re.search(r"indefinite|forever|permanent|lifetime", _v(f, "Retention Period"), re.I):
        add("blocker", "Retention Period", "Indefinite retention is not allowed; data must be erased once the purpose is served.", "DPDP s.8(7)")

    # 11. Rights & grievance
    tat = _v(f, "Grievance TAT (days)")
    if tat:
        try:
            if float(tat) > 90:
                add("blocker", "Grievance TAT (days)", "Grievances must be resolved within 90 days.", "Rule 14(3)", "90")
        except ValueError:
            add("warning", "Grievance TAT (days)", "Enter a number of days.", "")
    if _empty(_v(f, "Grievance Channel")):
        add("warning", "Grievance Channel", "Name the grievance channel data principals can use.", "DPDP s.8(10), s.13")
    if _empty(_v(f, "Rights Mechanism (Access/Correct/Erase/Nominate)")):
        add("warning", "Rights Mechanism (Access/Correct/Erase/Nominate)", "Describe how access, correction, erasure and nomination requests are handled.", "DPDP s.11-14")
    if _empty(_v(f, "Breach Playbook Ref")):
        add("warning", "Breach Playbook Ref", "Link the breach playbook: notify affected people immediately and the Board without delay, with a detailed report within 72 hours.",
            "DPDP s.8(6); Rule 7")

    # 12. Other
    if _yes(_v(f, "Vulnerable Group?")) and _empty(_v(f, "Vulnerable Group - Description")):
        add("warning", "Vulnerable Group - Description", "Describe the vulnerable group.", "Template")
    if _yes(_v(f, "Public Disclosure?")):
        add("warning", "Public Disclosure?", "Publishing identifiable people (photos, case stories) needs specific consent; never publish children's or health details without it.", "DPDP s.6")
    if re.search(r"aadh?aar", _v(f, "Categories of Personal Data"), re.I) or sens == "Aadhaar":
        add("warning", "Categories of Personal Data", "Aadhaar: collect only where legally permitted; store masked (last 4 digits) or in an Aadhaar Data Vault.", "Aadhaar Act s.29; UIDAI regulations")
    sr = suggested_risk(f)
    order = {"Low": 0, "Medium": 1, "High": 2}
    if risk in order and order[risk] < order[sr]:
        add("warning", "Risk Rating", f"Rating '{risk}' looks low for this profile; suggested '{sr}'.", "Template risk method", sr)
    if not risk:
        add("info", "Risk Rating", f"Suggested risk rating: {sr}.", "Template risk method", sr)
    if vol in VOLUME_ORDER[4:] and sens not in ("", "General") and not _yes(_v(f, "SDF Threshold Flag")):
        add("info", "SDF Threshold Flag", "Large volume of sensitive data; consider flagging for Significant Data Fiduciary assessment.", "DPDP s.10", "Yes")

    last = _date(_v(f, "Last Reviewed Date"))
    nxt = _date(_v(f, "Next Review Date"))
    if nxt and nxt < today:
        add("warning", "Next Review Date", f"Review overdue since {nxt.isoformat()}.", "Template review cadence")
    if last and nxt and (nxt - last).days > 100:
        add("warning", "Next Review Date", "Activities must be reviewed at least quarterly.", "Template review cadence")
    return out


def mitigation_text(findings, limit=12):
    lines = []
    for x in findings:
        if x["severity"] in ("blocker", "warning") and x["field"] not in ("Open Mitigation Actions", "Last Audit / Review Notes"):
            lines.append(f"• {x['field']}: {x['message']}")
    return "\n".join(lines[:limit])
