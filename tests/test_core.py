import json
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ropa import llm, register, rules  # noqa: E402
from ropa.pii import mask_text, verhoeff_ok  # noqa: E402
from ropa.schema import load_schema, normalize_choice  # noqa: E402
from ropa.templategen import make_template  # noqa: E402
from ropa.xlsxcheck import lint  # noqa: E402
import tempfile  # noqa: E402

# Generic stand-in template: the organisation's own template is not kept in the repository.
TEMPLATE = make_template(os.path.join(tempfile.mkdtemp(prefix="ropa_tpl_"), "ROPA_Template_TEST.xlsx"))


@pytest.fixture(scope="module")
def schema():
    return load_schema(TEMPLATE)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(llm, "_sleep", lambda s: slept.append(s))
    return slept


class Seq(llm.Transport):
    """Returns scripted (status, headers, body) tuples or raises exceptions."""

    def __init__(self, script):
        self.script = list(script)
        self.urls = []

    def post(self, url, headers, payload, timeout):
        self.urls.append(url)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


OK_ANTHROPIC = (200, {}, json.dumps({"content": [{"type": "text", "text": '{"a": 1}'}]}))
OK_OPENAI = (200, {}, json.dumps({"choices": [{"message": {"content": '{"b": 2}'}}]}))


def cfg(p="anthropic", **k):
    return llm.ProviderConfig(provider=p, api_key="k", **k)


# ---------------------------------------------------------------- LLM reliability

def test_retry_then_success(no_sleep):
    t = Seq([(429, {"retry-after": "3"}, "{}"), (529, {}, "{}"), OK_ANTHROPIC])
    assert llm.Client(cfg(), t).complete_json("s", "u") == {"a": 1}
    assert len(t.urls) == 3
    assert no_sleep[0] >= 3  # honours Retry-After


def test_no_retry_on_400():
    t = Seq([(400, {}, json.dumps({"error": {"message": "bad"}}))])
    with pytest.raises(llm.LLMError) as e:
        llm.Client(cfg(), t).complete("s", "u")
    assert e.value.status == 400 and len(t.urls) == 1


def test_timeout_is_retryable():
    t = Seq([TimeoutError("read timed out"), OK_ANTHROPIC])
    assert llm.Client(cfg(), t).complete_json("s", "u") == {"a": 1}


def test_fallback_after_retries_exhausted():
    t = Seq([(503, {}, "{}")] * 3 + [OK_OPENAI])
    r = llm.Router(chain=[cfg("anthropic"), cfg("openai")], transport=t)
    assert r.complete_json("s", "u") == {"b": 2}
    assert t.urls[-1].endswith("/chat/completions") and "openai" in r.last_used.lower()


def test_auth_error_does_not_fall_back():
    t = Seq([(401, {}, "{}"), OK_OPENAI])
    r = llm.Router(chain=[cfg("anthropic"), cfg("openai")], transport=t)
    with pytest.raises(llm.LLMError):
        r.complete_json("s", "u")
    assert len(t.urls) == 1


def test_no_cross_border_fallback_from_local():
    t = Seq([(503, {}, "{}")] * 3)
    r = llm.Router(chain=[llm.ProviderConfig(provider="ollama"), cfg("anthropic")], transport=t)
    with pytest.raises(llm.LLMError) as e:
        r.complete_json("s", "u")
    assert "outside India" in str(e.value) and len(t.urls) == 3


def test_invalid_json_is_retried_once():
    bad = (200, {}, json.dumps({"content": [{"type": "text", "text": "Sure! here you go"}]}))
    t = Seq([bad, OK_ANTHROPIC])
    assert llm.Client(cfg(), t).complete_json("s", "u") == {"a": 1}


def test_parse_json_variants():
    assert llm.parse_json('```json\n{"x": [1,2,],}\n```') == {"x": [1, 2]}
    assert llm.parse_json("<think>hmm</think> result: {\"y\": 1}") == {"y": 1}


def test_request_shapes():
    c = llm.Client(llm.ProviderConfig(provider="sarvam", api_key="sk"), Seq([]))
    url, h, p = c._request("s", "u", 100)
    assert url == "https://api.sarvam.ai/v1/chat/completions" and h["api-subscription-key"] == "sk"
    c = llm.Client(llm.ProviderConfig(provider="openai", api_key="sk"), Seq([]))
    _, _, p = c._request("s", "u", 100)
    assert "max_completion_tokens" in p and "temperature" not in p
    c = llm.Client(llm.ProviderConfig(provider="ollama", model="qwen3:8b"), Seq([]))
    url, _, p = c._request("s", "u", 100)
    assert url.endswith("/api/chat") and p["format"] == "json"


# ---------------------------------------------------------------- PII

def test_masking():
    t = ("Name: Ramesh Kumar mobile 9876543210, +91 98765 43210, PAN ABCDE1234F, ABHA 12-3456-7890-1234, "
         "GPS 23.34410, 85.30960, mail a@gmail.com, staff x@piramalfoundation.org, helpline 1800-123-4567")
    m = mask_text(t)
    for raw in ("Ramesh", "9876543210", "98765 43210", "ABCDE1234F", "12-3456-7890-1234", "23.34410", "a@gmail.com"):
        assert raw not in m
    assert "x@piramalfoundation.org" in m and "1800-123-4567" in m


def test_aadhaar_checksum():
    assert verhoeff_ok("234567890124") in (True, False)
    good = "499118665246"  # synthetic number with a valid Verhoeff check digit
    assert verhoeff_ok(good)
    assert "[AADHAAR]" in mask_text("Aadhaar 4991 1866 5246")
    assert "[AADHAAR]" not in mask_text("Invoice 4991 1866 5247")


# ---------------------------------------------------------------- rules

def base_row():
    return {"Activity ID": "PF-TB-ODK-001", "Activity Name": "Screening", "Department / Function": "Programme",
            "Owner Name": "A", "Lawful Basis": "Section 6 - Consent", "Purpose of Processing": "TB screening",
            "Data Principal Categories": "Community members", "Categories of Personal Data": "Name, age",
            "Retention Period": "5 years", "Risk Rating": "Medium"}


def test_rules_consent_and_children(schema):
    r = dict(base_row(), **{"Children's Data?": "Yes", "DPIA Required?": "No"})
    f = rules.check(r, schema)
    fields = {(x["field"], x["severity"]) for x in f}
    assert ("Consent Artifact ID", "blocker") in fields
    assert ("Mechanism for Withdrawal", "blocker") in fields
    assert ("DPIA Required?", "blocker") in fields


def test_rules_processor_needs_dpa_and_tat(schema):
    r = dict(base_row(), **{"Processor(s)": "Futurelabs", "DPA Status": "Pending", "Grievance TAT (days)": "120"})
    sev = {x["field"]: x["severity"] for x in rules.check(r, schema)}
    assert sev["DPA Status"] == "blocker" and sev["Grievance TAT (days)"] == "blocker"


def test_rules_dropdown_and_foreign_ai(schema):
    r = dict(base_row(), **{"Risk Rating": "Severe", "System(s) Used": "ODK, OpenAI GPT", "Cross-border Transfer?": "No"})
    f = rules.check(r, schema)
    assert any(x["field"] == "Risk Rating" and "not an allowed value" in x["message"] for x in f)
    assert any(x["field"] == "Cross-border Transfer?" and x["fix"] == "Yes" for x in f)


def test_normalize_choice(schema):
    lb = schema.by_header["Lawful Basis"].allowed
    assert normalize_choice("section 6 consent", lb) == "Section 6 - Consent"
    assert normalize_choice("Section 7(f) medical emergency", lb) == "Section 7(f) - Medical Emergency"
    assert normalize_choice("yes", ["Yes", "No", "N/A"]) == "Yes"
    assert normalize_choice("purple", ["Yes", "No"]) == ""


# ---------------------------------------------------------------- register

def test_register_lock_blocks_second_writer(tmp_path):
    p = str(tmp_path / "m.xlsx")
    with register.RegisterLock(p):
        with pytest.raises(register.RegisterBusy):
            with register.RegisterLock(p, wait_seconds=0):
                pass
    with register.RegisterLock(p, wait_seconds=0):
        pass


def test_commit_update_by_id_and_validations(tmp_path, schema):
    p = str(tmp_path / "shared" / "master.xlsx")
    row = dict(base_row(), **{"Approval Status": "Draft", "Next Review Date": "2027-03-13", "Programme": "Programme A"})
    r1 = register.commit(p, TEMPLATE, schema, [row])
    assert r1["created"] and r1["results"][0]["action"] == "added"
    row2 = dict(row, **{"Retention Period": "3 years"})
    r2 = register.commit(p, TEMPLATE, schema, [row2])
    assert r2["results"][0]["action"] == "updated" and r2["backup"]
    rows, ids = register.read_rows(p, schema)
    assert ids == ["PF-TB-ODK-001"] and rows["PF-TB-ODK-001"]["Retention Period"] == "3 years"
    assert str(rows["PF-TB-ODK-001"]["Version"]) == "1.1"
    import zipfile
    x = zipfile.ZipFile(p).read("xl/worksheets/sheet2.xml").decode()
    assert x.count("<dataValidation ") >= 10
    s2 = load_schema(p)  # dropdown mapping survives a round trip through our writer
    assert s2.by_header["Lawful Basis"].kind == "dropdown"
    assert lint(p) == []


def test_concurrent_commits_do_not_lose_rows(tmp_path, schema):
    p = str(tmp_path / "master.xlsx")
    register.ensure_master(p, TEMPLATE)
    errs = []

    def w(i):
        try:
            register.commit(p, TEMPLATE, schema, [dict(base_row(), **{"Activity ID": f"PF-T-{i:03d}"})], wait_seconds=60)
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=w, args=(i,)) for i in range(1, 5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    _, ids = register.read_rows(p, schema)
    assert sorted(ids) == [f"PF-T-{i:03d}" for i in range(1, 5)]


def test_activity_id_generation():
    org = {"function_codes": {"Programme - Health": "PH"}, "programme_codes": {"TBMJA / StopTB": "TB"},
           "activity_id_pattern": "PF-{FUNC}-{PROG}-{NUM}"}
    assert register.make_activity_id(["PF-PH-TB-001", "PF-PH-TB-007"], "Programme - Health", "TBMJA / StopTB", org) == "PF-PH-TB-008"
    assert register.make_activity_id([], "HR", "Other", {"function_codes": {"HR": "HR"}, "activity_id_pattern": "PF-{FUNC}-{PROG}-{NUM}"}) == "PF-HR-001"


def test_draft_from_filled_register_does_not_leak_rows(tmp_path, schema):
    p = str(tmp_path / "master.xlsx")
    register.commit(p, TEMPLATE, schema, [dict(base_row(), **{"Activity ID": "PF-X-001", "Activity Name": "Other project"})])
    act = {"fields": {h: {"value": v} for h, v in dict(base_row(), **{"Activity ID": "PF-Y-001"}).items()}, "findings": []}
    out = register.export_draft(str(tmp_path / "draft.xlsx"), p, schema, [act])  # template = the filled register
    rows = register.import_draft(out, schema)
    assert [r["Activity ID"] for r in rows] == ["PF-Y-001"]
    assert lint(out) == []


def test_frozen_template_written_twice_stays_valid(tmp_path, schema):
    """Regression: v1.0.0/1.0.1 added duplicate pane selections and '=Lists!..' formulas (Excel: 'damaged file')."""
    from openpyxl import load_workbook
    from openpyxl.worksheet.views import Selection
    src = str(tmp_path / "tpl.xlsx")
    wb = load_workbook(TEMPLATE)
    ws = wb["ROPA"]
    ws.sheet_view.pane.topLeftCell = "BP3"  # like the PF template: frozen at C3, scrolled to BP
    ws.sheet_view.selection = [Selection(pane="topRight", activeCell="C1", sqref="C1"),
                               Selection(pane="bottomLeft", activeCell="A3", sqref="A3"),
                               Selection(pane="bottomRight", activeCell="A16", sqref="A3:BT16")]
    wb.save(src)
    p = str(tmp_path / "m.xlsx")
    for i in range(3):
        register.commit(p, src, schema, [dict(base_row(), **{"Retention Period": f"{i + 1} years"})])
    assert lint(p) == []
    assert lint(register.export_draft(str(tmp_path / "d.xlsx"), p, schema, [])) == []


def test_repair_broken_file(tmp_path, schema):
    from openpyxl import load_workbook
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.worksheet.views import Selection
    p = str(tmp_path / "broken.xlsx")
    register.commit(p, TEMPLATE, schema, [base_row()])
    wb = load_workbook(p)
    ws = wb["ROPA"]
    ws.sheet_view.selection += [Selection(pane="bottomRight", activeCell="A1", sqref="A1"), Selection(pane="bottomLeft", activeCell="A1", sqref="A1")]
    dv = DataValidation(type="list", formula1="=Lists!$A$3:$A$5")
    dv.add("C3:C10")
    ws.add_data_validation(dv)
    wb.save(p)
    assert lint(p)
    register.repair_workbook(p, schema)
    assert lint(p) == []
    rows, ids = register.read_rows(p, schema)
    assert ids == ["PF-TB-ODK-001"]
