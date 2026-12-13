"""Offline, rule-based detection of ROPA facts from document text (works with no AI at all).

Each detector returns evidence (doc, location, snippet) so the owner can verify it. When an AI
provider is used, these signals are also given to the model as hints.
"""
from __future__ import annotations

import re
from collections import OrderedDict

from .extract import Doc

STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
          "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
          "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh",
          "Puducherry", "Chandigarh", "Andaman and Nicobar", "Lakshadweep", "Dadra and Nagar Haveli", "Daman and Diu"]

SYSTEMS = OrderedDict([
    ("ODK", r"\bodk\b|open data kit|odk collect|odk central"), ("KoboToolbox", r"kobo ?toolbox|\bkobo collect"),
    ("DHIS2", r"\bdhis ?2\b"), ("AMRIT", r"\bamrit\b"), ("Nikshay", r"\bni-?kshay\b"),
    ("ABDM", r"\babdm\b|\babha\b|health information exchange|\bhie-?cm\b"),
    ("RCH Portal", r"\brch portal\b|\banmol\b"), ("HMIS", r"\bhmis\b"), ("U-WIN", r"\bu-?win\b"),
    ("e-Sanjeevani", r"e-?sanjeevani"), ("Apache Superset", r"\bsuperset\b"), ("Power BI", r"power ?bi\b"),
    ("Metabase", r"\bmetabase\b"), ("Tableau", r"\btableau\b"), ("Looker Studio", r"looker studio|data studio"),
    ("DRISHTI", r"\bdrishti\b"), ("PostgreSQL", r"\bpostgres(ql)?\b"), ("MySQL", r"\bmysql\b"),
    ("MongoDB", r"\bmongo ?db\b"), ("Google Drive", r"google drive|\bgdrive\b"), ("Google Sheets", r"google sheets?"),
    ("Google Forms", r"google forms?"), ("Microsoft Excel", r"\bexcel\b|\.xlsx\b"),
    ("SharePoint/OneDrive", r"sharepoint|onedrive"), ("Salesforce", r"salesforce"), ("FellowConnect", r"fellow ?connect"),
    ("Zoho", r"\bzoho\b"), ("WhatsApp", r"whats ?app"), ("Gupshup", r"gupshup"), ("Twilio", r"twilio"),
    ("Exotel", r"exotel"), ("SMS gateway", r"sms gateway|bulk sms"), ("IVR system", r"\bivr\b"),
    ("AWS", r"\baws\b|amazon web services|\bs3 bucket|\bec2\b"), ("Microsoft Azure", r"\bazure\b"),
    ("Google Cloud", r"google cloud|\bgcp\b|bigquery"), ("Zoom", r"\bzoom\b"), ("SurveyCTO", r"surveycto"),
    ("CommCare", r"commcare"), ("Mailchimp", r"mailchimp"), ("Google Analytics", r"google analytics|\bga4\b"),
])
DASHBOARDS = ["Apache Superset", "Power BI", "Metabase", "Tableau", "Looker Studio", "DRISHTI"]
DASH_RE = r"dashboard|\bbi\b|business intelligence|\bmis report"
AI_TERMS = OrderedDict([
    ("OpenAI / ChatGPT", r"openai|chat ?gpt|\bgpt-?\d"), ("Anthropic Claude", r"\bclaude\b|anthropic"),
    ("Google Gemini", r"\bgemini\b"), ("Sarvam AI", r"\bsarvam\b"), ("Bhashini", r"bhashini"),
    ("Azure OpenAI", r"azure openai"), ("Llama", r"\bllama\b"), ("Whisper (speech-to-text)", r"\bwhisper\b"),
    ("CAD4TB / qXR (chest X-ray AI)", r"cad4tb|\bqxr\b|computer[- ]aided detection"),
    ("AI Didi", r"ai didi"), ("MITRAM", r"\bmitram\b"), ("Chatbot", r"chat ?bot|virtual assistant"),
    ("LLM", r"\bllms?\b|large language model|generative ai|gen ?ai"),
    ("ML model", r"machine learning|\bml model|predictive model|risk (?:score|model)|classifier"),
])
FOREIGN_VENDORS = {"OpenAI / ChatGPT": "USA", "Anthropic Claude": "USA", "Google Gemini": "USA",
                   "Azure OpenAI": "Depends on Azure region", "Google Analytics": "USA", "Mailchimp": "USA",
                   "Zoom": "USA", "Salesforce": "USA", "Twilio": "USA", "SurveyCTO": "USA", "CommCare": "USA"}
COUNTRIES = ["United States", "USA", "Singapore", "Ireland", "Germany", "Netherlands", "United Kingdom", "UK",
             "Switzerland", "Japan", "Australia", "Canada", "France", "Sweden", "UAE", "Hong Kong"]

DATA_CATS = OrderedDict([
    ("Name", r"\bname\b|\bnaam\b|नाम"), ("Age", r"\bage\b|\bumar\b|आयु|उम्र"), ("Date of birth", r"date of birth|\bdob\b"),
    ("Sex/gender", r"\bsex\b|\bgender\b|लिंग"), ("Mobile number", r"mobile|phone|contact (?:no|number)|मोबाइल"),
    ("Address/village", r"\baddress\b|\bvillage\b|\bhamlet\b|\bward\b|\bpin ?code\b|गांव|पता"),
    ("GPS location", r"\bgps\b|geo-?point|geo-?location|latitude|longitude|geotag"),
    ("Photograph", r"photo(graph)?s?\b|\bimage\b|\bselfie\b|फोटो"),
    ("Audio/voice recording", r"audio|voice (?:note|recording)|call recording|recorded call"),
    ("Video", r"\bvideo"), ("Aadhaar number", r"aadh?aar|\buid\b|आधार"), ("ABHA ID", r"\babha\b|health id"),
    ("PAN", r"\bpan (?:card|number|no)\b"), ("Bank account/IFSC", r"bank account|\bifsc\b|account number|\bdbt\b"),
    ("Income/socio-economic status", r"income (?:level|details|group|of the household)|(?:monthly|annual|household) income|\bbpl\b|ration card|socio-?economic"),
    ("Caste/category", r"\bcaste\b|\bsc/st\b|scheduled (?:caste|tribe)|\bobc\b"), ("Religion", r"\breligion\b"),
    ("Disability status", r"disabilit|\bpwd\b|divyang"), ("Marital status", r"marital status|married"),
    ("Household members", r"household member|family member|household roster|contacts? of (?:the )?patient|contact tracing"),
    ("Health symptoms", r"symptom|cough|fever|weight loss|night sweats|खांसी|बुखार"),
    ("TB status/test results", r"tuberculosis|\btb\b|sputum|cbnaat|truenat|naat|x-?ray|\bdrtb\b|टीबी"),
    ("HIV status", r"\bhiv\b|\bplhiv\b|\bart centre"), ("Pregnancy/maternal health", r"pregnan|\banc\b|antenatal|delivery|गर्भवती"),
    ("NCD measurements (BP/sugar)", r"blood pressure|\bbp\b|blood sugar|diabet|hypertension|\bncd\b"),
    ("Mental health", r"mental health|depression|\bphq-?9\b|anxiety"), ("Treatment/medication", r"treatment|medication|medicine|regimen|\bdots\b|adherence"),
    ("Lab reports", r"lab(oratory)? (?:report|result)|test result|haemoglobin|\bhb\b"),
    ("Nutrition/anthropometry", r"\bmuac\b|\bheight\b|weight-for|body weight|\bbmi\b|nutrition|stunting|wasting"),
    ("Biometric (fingerprint/iris/face)", r"biometric|fingerprint|\biris\b|face (?:recognition|authentication)"),
    ("Education/school details", r"\bschool\b|\bclass \d|\bgrade\b|\bstudent"), ("Employment details", r"occupation|employment|salary|payroll|employee id"),
    ("Email address", r"e-?mail (?:address|id)\b"), ("Signature/thumb impression", r"signature of (?:the )?(?:beneficiary|participant|patient|respondent|parent|guardian)|thumb impression"),
])
SENS_MAP = {"Aadhaar number": "Aadhaar", "Bank account/IFSC": "Financial", "PAN": "Financial", "Income/socio-economic status": "Financial",
            "Biometric (fingerprint/iris/face)": "Biometric", "GPS location": "Location"}
HEALTH_CATS = {"Health symptoms", "TB status/test results", "HIV status", "Pregnancy/maternal health", "NCD measurements (BP/sugar)",
               "Mental health", "Treatment/medication", "Lab reports", "Nutrition/anthropometry", "ABHA ID"}

CHILD_RE = r"\bchild(ren)?\b|under[- ]?18|below 18|< ?18|\bminors?\b|adolescent|\bpaediatric|\bpediatric|\binfants?\b|newborn|\bstudents?\b|school children|anganwadi|बच्चे|बालक|बालिका"
VULN = OrderedDict([("Tribal communities / PVTG", r"tribal|\bpvtg\b|janjati|adivasi|जनजाति"), ("Pregnant women", r"pregnan|गर्भवती"),
                    ("People living with HIV", r"\bplhiv\b|hiv positive|living with hiv"), ("Persons with disabilities", r"disabilit|\bpwd\b|divyang"),
                    ("Elderly", r"elderly|senior citizen|aged 60|geriatric"), ("Migrants", r"migrant"),
                    ("TB patients (stigma risk)", r"tb patients?|presumptive tb|tuberculosis patients?"),
                    ("Children", CHILD_RE), ("Economically vulnerable (BPL)", r"\bbpl\b|below poverty")])
PRINCIPALS = OrderedDict([("Beneficiaries / community members", r"beneficiar|community members?|villagers|लाभार्थी"),
                          ("Patients", r"\bpatients?\b|presumptive"), ("Household members / contacts", r"household|family members|contacts? of"),
                          ("Frontline health workers (ASHA/ANM/CHO)", r"\basha\b|\banm\b|\bcho\b|frontline worker|sahiya"),
                          ("Employees / staff", r"\bemployees?\b|\bstaff\b"), ("Gandhi/Karuna Fellows", r"\bfellows?\b"),
                          ("Applicants / candidates", r"applicants?|candidates?"), ("Donors", r"\bdonors?\b"),
                          ("Students", r"\bstudents?\b"), ("Teachers", r"\bteachers?\b"), ("Government officials", r"\bofficials?\b|\bdto\b|\bcmo\b|block officer"),
                          ("Vendors / consultants", r"\bvendors?\b|consultants?")])
CHANNEL = OrderedDict([("Mobile App", r"mobile app|android app|\bodk collect|\bapp\b|tablet"), ("Web Form", r"web form|google form|online form|portal"),
                       ("Paper Form", r"paper form|register|\bcrf\b|printed form|hard ?copy"), ("IVR / Phone", r"\bivr\b|call cent(er|re)|telephonic|phone (?:call|survey|interview)"),
                       ("Field Camp", r"\bcamps?\b|screening drive|door[- ]to[- ]door|house[- ]to[- ]house|field visit"),
                       ("Email", r"via e-?mail|by e-?mail"), ("API", r"\bapi\b|integration|interoperab"), ("Manual Upload", r"upload|import(ed)? (?:from|into)|bulk upload")])
STORAGE = [("India - Cloud (AWS)", r"ap-south-1|aws mumbai|mumbai region|aws hyderabad|ap-south-2"),
           ("India - Cloud (Azure)", r"central india|south india|west india|azure india"),
           ("India - Cloud (GCP)", r"asia-south1|asia-south2|gcp mumbai|gcp delhi"),
           ("India - On-Prem", r"on-?prem|state data cent(re|er)|\bsdc\b|\bnic\b cloud|meghraj|own server|local server"),
           ("Outside India", r"us-east|us-west|eu-west|europe-west|outside india|hosted in the us|singapore region")]

CONSENT_RE = r"informed consent|consent form|written consent|verbal consent|audio consent|e-?consent|parental consent|\bassent\b|सहमति|consent"
RETENTION_RE = re.compile(r"(?i)(?:retain\w*|retention|kept|stored|preserv\w*|archiv\w*|delet\w*|purg\w*)[^.\n]{0,90}?(\d+)\s*(years?|yrs?|months?|days?)")
VOLUME_RE = re.compile(r"(?i)(\d[\d,]*(?:\.\d+)?)\s*(lakh|lac|crore|million|k\b)?\s*(?:\+\s*)?(beneficiar\w*|patients?|households?|people|individuals|records|participants|persons|presumptive|screened|population|students|women|children)")
ENC_REST = [("AES-256", r"aes[- ]?256|encrypted at rest|encryption at rest|disk encryption|bitlocker")]
ENC_TRANSIT = [("TLS 1.3", r"tls ?1\.3"), ("TLS 1.2", r"tls ?1\.2|https|\bssl\b|encrypted in transit")]
DPA_RE = r"data processing agreement|\bdpa\b|data sharing agreement|\bdsa\b|non[- ]disclosure|\bnda\b|confidentiality agreement"
ADM_RE = r"automated decision|auto-?assign|algorithm(?:ic)? decision|eligibility (?:is )?determined|risk scor|triage algorithm|ai-based screening|auto-?approv|cad4tb|\bqxr\b"
HITL_RE = r"(?:reviewed|verified|validated|confirmed|approved) by (?:a |the )?(?:medical officer|doctor|clinician|supervisor|human|programme officer|mo\b|sts\b|dto\b)|human review|human-in-the-loop"
GOV_RE = r"\bnhm\b|state health society|district tb officer|\bdto\b|\bctd\b|\bmohfw\b|\bntep\b|\bnikshay\b|government of|state government|district administration|\bcmo\b|civil surgeon"
EXT_RE = r"\bcegis\b|stop ?tb partnership|(?-i:\bWHO\b)|usaid|global fund|gates foundation|\bdonors?\b|\bfunders?\b|research partner|university|\biit\b|\bicmr\b|implementing partner"
PROCESSOR_RE = r"vendor|service provider|futurelabs?|aikyam|technology partner|it partner|hosting provider|gupshup|twilio|exotel|\baws\b|azure|google cloud"
PUBLIC_RE = r"publish(ed)? (?:photos|case stor|names)|case stor(y|ies)|success stor|social media|public dashboard|open data|annual report|newsletter"
ATTEST_RE = r"iso ?27001|soc ?2|cert-?in|stqc|iso ?9001"
VAPT_RE = re.compile(r"(?i)(?:vapt|penetration test|vulnerability assessment|security audit)[^.\n]{0,80}?(\d{1,2}[/\-. ](?:\d{1,2}|[A-Za-z]{3,9})[/\-. ]\d{2,4}|\b(?:19|20)\d{2}-\d{2}-\d{2}\b|[A-Za-z]{3,9}\s+(?:19|20)\d{2})")
AUDIT_RE = r"audit (?:log|trail)|access log|activity log|login history"
BACKUP_RE = re.compile(r"(?i)(daily|weekly|monthly|nightly|automated|incremental|snapshot)[^.\n]{0,40}backups?|backups?[^.\n]{0,60}(daily|weekly|monthly|retained[^.\n]{0,30})")
GRIEV_RE = r"grievance|complaint|helpline|toll[- ]free|\b104\b|1800[- ]?\d"
RBAC_RE = r"role-?based access|\brbac\b|access (?:rights|roles|control)|user roles|permissions"
DELETE_RE = r"purged?|deleted? (?:after|at|on|when)|erased?|destroyed|shredd|deletion certificate"
NOTICE_RE = re.compile(r"(?i)((?:privacy|consent) notice[^.\n]{0,40}?(?:v(?:ersion)?\.?\s*\d+(?:\.\d+)*|id[:\s]+[\w\-/.]+))")
FLOW_RE = r"data flow diagram|\bdfd\b|data[- ]flow (?:map|chart)"


def _snip(text, m, width=110):
    a = max(0, m.start() - width // 2)
    b = min(len(text), m.end() + width // 2)
    s = text[a:b].replace("\n", " ")
    return ("…" if a else "") + s.strip() + ("…" if b < len(text) else "")


def _sentence(text, m, maxlen=220):
    """The sentence (or table line) containing the match - used as a field value."""
    a = max(text.rfind(". ", 0, m.start()), text.rfind("\n", 0, m.start()), text.rfind("? ", 0, m.start()))
    a = 0 if a < 0 else a + 1
    ends = [i for i in (text.find(". ", m.end()), text.find("\n", m.end())) if i >= 0]
    b = min(ends) + 1 if ends else len(text)
    out = text[a:b].strip()
    if len(out) > maxlen:
        out = _snip(text, m, maxlen).strip("…").strip()
    return out


class Hits:
    def __init__(self):
        self.items = OrderedDict()  # key -> {"value", "evidence": []}

    def add(self, key, value, doc, seg, m, text):
        it = self.items.setdefault(key, {"value": value, "evidence": []})
        if len(it["evidence"]) < 4 and not any(e["doc"] == doc.rel and e["loc"] == seg.loc for e in it["evidence"]):
            it["evidence"].append({"doc": doc.rel, "loc": seg.loc, "quote": _snip(text, m)})


def _find(pattern, docs, flags=re.I):
    rx = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
    for d in docs:
        for s in d.segments:
            for m in rx.finditer(s.text):
                yield d, s, m


def _bucket(n):
    if n < 1000:
        return "<1,000"
    if n < 10_000:
        return "1,000–10,000"
    if n < 100_000:
        return "10,000–100,000"
    if n < 1_000_000:
        return "100,000–1M"
    if n < 10_000_000:
        return "1M–10M"
    return ">10M"


def detect(docs: list) -> dict:
    """Return {header: {"value", "confidence", "evidence", "note"}} suggestions plus "_meta" details."""
    docs = [d for d in docs if d.include and d.segments]
    out = {}

    def put(header, value, evidence, confidence="medium", note=""):
        if value in (None, "", []):
            return
        out[header] = {"value": value, "confidence": confidence, "evidence": evidence[:5], "note": note, "source": "rules"}

    def multi(table, docs_, limit=2):
        h = Hits()
        for key, pat in table.items():
            for d, s, m in _find(pat, docs_):
                h.add(key, key, d, s, m, s.text)
        return h

    # Systems
    sysh = multi(SYSTEMS, docs)
    names = list(sysh.items)
    if names:
        put("System(s) Used", ", ".join(names), [e for k in names for e in sysh.items[k]["evidence"][:1]])
    # Dashboards
    dash = [n for n in names if n in DASHBOARDS]
    dash_ev = [e for k in dash for e in sysh.items[k]["evidence"][:1]]
    if not dash:
        for d, s, m in _find(DASH_RE, docs):
            dash_ev.append({"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)})
            break
    if dash or dash_ev:
        put("Feeds Dashboard?", "Yes", dash_ev, "medium")
        if dash:
            put("Dashboard / BI System Name", ", ".join(dash), dash_ev)
    # AI
    aih = multi(AI_TERMS, docs)
    if aih.items:
        ev = [e for k in aih.items for e in aih.items[k]["evidence"][:1]]
        put("Feeds AI Model?", "Yes", ev, "low", "AI terms found - confirm personal data actually reaches the model.")
        put("AI Model / Vendor Name", ", ".join(aih.items), ev, "low")
    adm = list(_find(ADM_RE, docs))
    if adm:
        put("Automated Decision-Making?", "Yes", [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)} for d, s, m in adm[:3]], "low")
    hitl = list(_find(HITL_RE, docs))
    if hitl:
        d, s, m = hitl[0]
        put("Human-in-the-Loop Point", _sentence(s.text, m), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")

    # Data categories (XLSForm / DHIS2 / dataset headers count strongly)
    cat_h = multi(DATA_CATS, docs)
    for d in docs:
        if d.kind in ("xlsform", "dhis2", "dataset"):
            for q in d.meta.get("questions", []) or []:
                qt = (q.get("type", "") + " " + q.get("name", "") + " " + q.get("label", "")) if isinstance(q, dict) else str(q)
                if isinstance(q, dict):
                    t = q.get("type", "")
                    if t.startswith("geopoint") or t.startswith("geotrace"):
                        cat_h.items.setdefault("GPS location", {"value": "GPS location", "evidence": [{"doc": d.rel, "loc": "form", "quote": qt}]})
                    if t.startswith("image"):
                        cat_h.items.setdefault("Photograph", {"value": "Photograph", "evidence": [{"doc": d.rel, "loc": "form", "quote": qt}]})
                    if t.startswith("audio"):
                        cat_h.items.setdefault("Audio/voice recording", {"value": "Audio/voice recording", "evidence": [{"doc": d.rel, "loc": "form", "quote": qt}]})
    cats = list(cat_h.items)
    if cats:
        put("Categories of Personal Data", ", ".join(cats), [e for k in cats[:6] for e in cat_h.items[k]["evidence"][:1]], "medium")
        sens = set()
        for c in cats:
            if c in SENS_MAP:
                sens.add(SENS_MAP[c])
            if c in HEALTH_CATS:
                sens.add("Health")
    else:
        sens = set()

    # Children / vulnerable
    ch = list(_find(CHILD_RE, docs))
    if ch:
        put("Children's Data?", "Yes", [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)} for d, s, m in ch[:3]], "low",
            "Children mentioned - confirm whether under-18s' personal data is actually collected.")
        sens.add("Children")
    for d in docs:
        if d.kind == "xlsform":
            for q in d.meta.get("questions", []):
                if re.search(r"\bage\b", q.get("name", "") + " " + q.get("label", ""), re.I) and re.search(r"\.\s*>=?\s*(0|1|5|10|15)\b", q.get("constraint", "")):
                    put("Children's Data?", "Yes", [{"doc": d.rel, "loc": "form", "quote": f"{q['name']}: constraint {q['constraint']}"}], "medium",
                        "Age field accepts values under 18.")
                    sens.add("Children")
    vh = multi(VULN, docs)
    if vh.items:
        groups = [k for k in vh.items if k != "Children" or "Children" in sens]
        if groups:
            put("Vulnerable Group?", "Yes", [e for k in groups for e in vh.items[k]["evidence"][:1]], "medium")
            put("Vulnerable Group - Description", ", ".join(groups), [e for k in groups for e in vh.items[k]["evidence"][:1]], "low")
    if sens:
        sv = list(sens)[0] if len(sens) == 1 else "Mixed-Sensitive"
        put("Sensitivity Classification", sv, [], "medium", "Derived from data categories: " + ", ".join(sorted(sens)))
    elif cats:
        put("Sensitivity Classification", "General", [], "low")

    ph = multi(PRINCIPALS, docs)
    if ph.items:
        put("Data Principal Categories", ", ".join(ph.items), [e for k in list(ph.items)[:4] for e in ph.items[k]["evidence"][:1]], "low")

    # Volume
    best, best_ev = 0, None
    for d in docs:
        if d.kind == "dataset" and d.meta.get("rows"):
            if d.meta["rows"] > best:
                best, best_ev = d.meta["rows"], {"doc": d.rel, "loc": "rows", "quote": f"{d.meta['rows']} data rows"}
    for d, s, m in _find(VOLUME_RE, docs):
        try:
            n = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        mult = {"lakh": 1e5, "lac": 1e5, "crore": 1e7, "million": 1e6, "k": 1e3}.get((m.group(2) or "").lower(), 1)
        n *= mult
        if 10 <= n < 5e8 and not (1990 <= n <= 2100 and mult == 1) and n > best:
            best, best_ev = n, {"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}
    if best:
        put("Approx Record Volume", _bucket(int(best)), [best_ev], "low", f"Largest figure found: {int(best):,}")

    # Channel / storage / states
    chh = multi(CHANNEL, docs)
    counts = {k: sum(1 for _ in _find(p, docs)) for k, p in CHANNEL.items()}
    if any(d.kind == "xlsform" for d in docs):
        counts["Mobile App"] = counts.get("Mobile App", 0) + 10
        chh.items.setdefault("Mobile App", {"value": "Mobile App", "evidence": [{"doc": next(d.rel for d in docs if d.kind == "xlsform"), "loc": "form", "quote": "ODK XLSForm"}]})
    if chh.items:
        top = max(chh.items, key=lambda k: counts.get(k, 0))
        put("Collection Channel", top, chh.items[top]["evidence"], "low", "Other channels seen: " + ", ".join(k for k in chh.items if k != top))
    for val, pat in STORAGE:
        hits = list(_find(pat, docs))
        if hits:
            d, s, m = hits[0]
            put("Storage Location", val, [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "medium")
            break
    st = Hits()
    for name in STATES:
        for d, s, m in _find(r"\b" + re.escape(name) + r"\b", docs):
            st.add(name, name, d, s, m, s.text)
    if st.items:
        put("State(s) / Geography", ", ".join(st.items), [e for k in st.items for e in st.items[k]["evidence"][:1]], "medium")

    # Consent / notice / lawful basis hints
    cons = list(_find(CONSENT_RE, docs))
    form_consent = []
    for d in docs:
        if d.kind == "xlsform":
            for q in d.meta.get("questions", []):
                if re.search(r"consent|sahmati|assent", q.get("name", "") + " " + q.get("label", ""), re.I):
                    form_consent.append((d, q))
    if form_consent:
        d, q = form_consent[0]
        fid = d.meta.get("form_id") or d.name
        ver = d.meta.get("form_version")
        put("Consent Artifact ID", f"ODK form {fid}" + (f" v{ver}" if ver else "") + f", question '{q['name']}'",
            [{"doc": d.rel, "loc": "form", "quote": f"{q['type']} | {q['name']} | {q.get('label', '')}"}], "medium")
    if cons or form_consent:
        ev = [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)} for d, s, m in cons[:3]]
        put("Lawful Basis", "Section 6 - Consent", ev, "low", "Consent language found; confirm consent (not a Section 7 legitimate use) is the basis.")
    nm = list(_find(NOTICE_RE, docs))
    if nm:
        d, s, m = nm[0]
        put("Notice ID + Version", m.group(1).strip(), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "medium")
    wd = list(_find(r"withdraw\w*[^.\n]{0,120}", docs))
    if wd:
        d, s, m = wd[0]
        put("Mechanism for Withdrawal", _sentence(s.text, m), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")

    # Sharing
    canon = {"nhm": "NHM", "dto": "District TB Officer", "district tb officer": "District TB Officer", "nikshay": "Nikshay (NTEP)",
             "ntep": "NTEP", "ctd": "Central TB Division", "mohfw": "MoHFW", "cmo": "CMO", "civil surgeon": "Civil Surgeon",
             "state health society": "State Health Society", "aws": "AWS", "azure": "Microsoft Azure", "google cloud": "Google Cloud",
             "futurelab": "Futurelabs", "futurelabs": "Futurelabs", "aikyam": "Aikyam", "gupshup": "Gupshup", "twilio": "Twilio", "exotel": "Exotel"}
    gov = Hits()
    for d, s, m in _find(GOV_RE, docs):
        gov.add(canon.get(m.group(0).lower(), m.group(0).title()), "", d, s, m, s.text)
    if gov.items:
        put("Government Sharing", ", ".join(list(gov.items)[:6]), [e for k in list(gov.items)[:3] for e in gov.items[k]["evidence"][:1]], "low",
            "Government bodies mentioned - confirm personal (not only aggregate) data is shared.")
    ext = Hits()
    for d, s, m in _find(EXT_RE, docs):
        ext.add(m.group(0).title() if not m.group(0).isupper() else m.group(0), "", d, s, m, s.text)
    if ext.items:
        put("External Sharing (entities)", ", ".join(list(ext.items)[:6]), [e for k in list(ext.items)[:3] for e in ext.items[k]["evidence"][:1]], "low",
            "External entities mentioned - confirm what personal data, if any, they receive.")
    proc = Hits()
    for d, s, m in _find(PROCESSOR_RE, docs):
        proc.add(canon.get(m.group(0).lower(), m.group(0).title()), "", d, s, m, s.text)
    vendor_names = [k for k in proc.items if k.lower() not in ("vendor", "service provider", "technology partner", "it partner", "hosting provider")]
    if vendor_names:
        put("Processor(s)", ", ".join(vendor_names[:6]), [e for k in vendor_names[:3] for e in proc.items[k]["evidence"][:1]], "low")
    dpa = list(_find(DPA_RE, docs))
    if dpa:
        d, s, m = dpa[0]
        ctx = s.text[max(0, m.start() - 100):m.end() + 120]
        pending = re.search(r"pending|negotiat|not yet|to be signed|draft|under review|awaiting", ctx, re.I)
        signed = re.search(r"\bsigned\b|executed", ctx, re.I)
        put("DPA Status", "Pending" if pending or not signed else "Signed", [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low",
            "Agreement mentioned; verify a signed DPA covers each processor.")
    xb = [k for k in list(aih.items) + names if k in FOREIGN_VENDORS]
    cn = Hits()
    for c in COUNTRIES:
        for d, s, m in _find(r"\b" + re.escape(c) + r"\b", docs, 0):
            cn.add(c, c, d, s, m, s.text)
    if xb or cn.items:
        ev = [e for k in cn.items for e in cn.items[k]["evidence"][:1]]
        ev += [e for k in xb for e in (aih.items.get(k) or sysh.items.get(k) or {"evidence": []})["evidence"][:1]]
        put("Cross-border Transfer?", "Yes", ev, "low", "Foreign-hosted services or countries mentioned: " + ", ".join(xb + list(cn.items)))
        countries = sorted(set(list(cn.items) + [FOREIGN_VENDORS[k] for k in xb if FOREIGN_VENDORS[k] == "USA"]))
        if countries:
            put("Cross-border Countries", ", ".join(countries), ev, "low")
    pub = list(_find(PUBLIC_RE, docs))
    if pub:
        put("Public Disclosure?", "Yes", [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)} for d, s, m in pub[:2]], "low",
            "Publication mentioned - confirm whether identifiable people/photos are published.")

    # Security
    for header, table in (("Encryption at Rest", ENC_REST), ("Encryption in Transit", ENC_TRANSIT)):
        for val, pat in table:
            hits = list(_find(pat, docs))
            if hits:
                d, s, m = hits[0]
                put(header, val, [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "medium")
                break
    for header, pat in (("Access Roles (RBAC)", RBAC_RE), ("Audit Log Location", AUDIT_RE), ("Vendor Security Attestation", ATTEST_RE),
                        ("Data Flow Diagram Ref", FLOW_RE)):
        hits = list(_find(pat, docs))
        if hits:
            d, s, m = hits[0]
            val = _sentence(s.text, m)
            if header == "Vendor Security Attestation":
                found = []
                for _d, _s, _m in hits:
                    t = {"iso27001": "ISO 27001", "iso 27001": "ISO 27001", "soc2": "SOC 2", "soc 2": "SOC 2", "cert-in": "CERT-In empanelled audit",
                         "certin": "CERT-In empanelled audit", "stqc": "STQC", "iso 9001": "ISO 9001", "iso9001": "ISO 9001"}.get(_m.group(0).lower(), _m.group(0))
                    if t not in found:
                        found.append(t)
                val = ", ".join(found)
            if header == "Data Flow Diagram Ref":
                val = f"See {d.rel} ({s.loc})"
            put(header, val, [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")
    bk = list(_find(BACKUP_RE, docs))
    if bk:
        d, s, m = bk[0]
        put("Backup Strategy", _sentence(s.text, m), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")
    vp = list(_find(VAPT_RE, docs))
    if vp:
        d, s, m = vp[0]
        raw = m.group(1)
        iso = ""
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d/%m/%y", "%B %Y", "%b %Y"):
            try:
                import datetime as _dt
                iso = _dt.datetime.strptime(raw.strip(), fmt).date().isoformat()
                break
            except ValueError:
                continue
        put("Last VAPT Date", iso or raw, [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low", "" if iso else "Convert to YYYY-MM-DD.")

    # Retention / deletion
    rt = list(_find(RETENTION_RE, docs))
    if rt:
        periods = []
        for d, s, m in rt:
            p = f"{m.group(1)} {m.group(2)}"
            if p not in periods:
                periods.append(p)
        d, s, m = rt[0]
        put("Retention Period", periods[0], [{"doc": dd.rel, "loc": ss.loc, "quote": _snip(ss.text, mm)} for dd, ss, mm in rt[:3]], "medium",
            ("Different periods found: " + ", ".join(periods) + " - they may belong to different activities.") if len(periods) > 1 else "")
    dl = list(_find(DELETE_RE, docs))
    if dl:
        d, s, m = dl[0]
        put("Deletion Mechanism", _sentence(s.text, m), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")
    an = list(_find(r"anonymi[sz]\w*|pseudonymi[sz]\w*|de-?identif\w*|k-?anonymity|aggregat\w* (?:data|level|reports?)", docs))
    if an:
        d, s, m = an[0]
        put("Anonymisation Standard", _sentence(s.text, m), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")
    gr = list(_find(r"grievance|complaint", docs)) or list(_find(GRIEV_RE, docs))
    if gr:
        d, s, m = gr[0]
        put("Grievance Channel", _sentence(s.text, m), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m)}], "low")

    # Purpose: first sentence mentioning objective/purpose
    pu = list(_find(r"(?:purpose|objective|aim)s?\s+(?:of|is|are|:)[^.\n]{10,220}", docs))
    if pu:
        d, s, m = pu[0]
        put("Purpose of Processing", m.group(0).strip(), [{"doc": d.rel, "loc": s.loc, "quote": _snip(s.text, m, 160)}], "low")

    # Personal-data datasets inside the project docs folder (hygiene finding)
    datasets = [{"doc": d.rel, "rows": d.meta.get("rows"), "personal_columns": d.meta.get("personal_columns", [])}
                for d in docs if d.kind == "dataset" and d.meta.get("personal_columns")]
    out["_meta"] = {"datasets_with_personal_data": datasets, "systems": names, "ai_terms": list(aih.items),
                    "data_categories": cats, "foreign_services": xb}
    return out
