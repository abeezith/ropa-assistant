"""Fake AI provider for tests and the build self-test. Behaves like Claude's API, answers from the prompt's own hints."""
import json
import re


class MockTransport:
    def __init__(self, fail_first=0, status=503):
        self.calls = 0
        self.fail_first = fail_first
        self.status = status
        self.prompts = []

    def get(self, url, headers, timeout):
        return 200, {}, json.dumps({"data": [{"id": "mock-model"}], "models": [{"name": "mock:latest"}]})

    def post(self, url, headers, payload, timeout):
        self.calls += 1
        if self.calls <= self.fail_first:
            return self.status, {"retry-after": "0"}, json.dumps({"error": {"message": "overloaded"}})
        user = payload["messages"][-1]["content"]
        self.prompts.append(user)
        if "Identify the distinct personal-data processing activities" in user:
            body = {"project_summary": "TB screening among tribal communities in Jharkhand with ASHA incentives.",
                    "programme": "TBMJA / StopTB", "department": "Programme - Health", "states": "Jharkhand",
                    "activities": [
                        {"name": "Presumptive TB screening and referral via ODK", "description": "Door-to-door and camp screening, Nikshay entry, DTO line list",
                         "data_principals": "Community members incl. children (household contacts)", "purpose": "Active TB case finding and linkage to treatment",
                         "key_docs": ["D6", "D7", "D3"], "matches_existing_id": ""},
                        {"name": "ASHA incentive payments", "description": "Bank details of ASHAs for DBT incentive",
                         "data_principals": "ASHA / Sahiya workers", "purpose": "Pay referral incentives", "key_docs": ["D1"], "matches_existing_id": ""}]}
        elif "Reply with JSON only" in payload.get("system", "") or "Return {\"ok\"" in user:
            body = {"ok": True, "model": "mock"}
        else:
            fields = re.findall(r'^- "([^"]+)"', user.split("FIELDS TO FILL", 1)[1].split("RULE-BASED HINTS", 1)[0], re.M)
            hints = dict(re.findall(r"^- ([^:\n]+): (.+?)  \(rule-based", user, re.M))
            ex = re.search(r"\[(D\d+) \| ([^|]+) \| ([^\]]+)\]\n(.{0,200})", user)
            out = {}
            for f in fields:
                if f in hints:
                    ev = []
                    if ex:
                        words = ex.group(4).split()[:12]
                        ev = [{"doc": ex.group(1), "loc": ex.group(3), "quote": " ".join(words)}]
                    out[f] = {"value": hints[f], "confidence": "medium", "evidence": ev, "guidance": "Verify against the source document."}
                elif f == "Retention Justification":
                    out[f] = {"value": "Donor agreement requirement", "confidence": "medium",
                              "evidence": [{"doc": "D6", "loc": "x", "quote": "as required by the donor agreement"}], "guidance": ""}
                elif f == "DPA Signed Date":
                    out[f] = {"value": "", "confidence": "low", "evidence": [], "guidance": "Upload the signed DPA with Futurelabs."}
                else:
                    out[f] = {"value": "", "confidence": "low", "evidence": [], "guidance": "Not found in documents."}
            body = {"fields": out}
        resp = {"content": [{"type": "text", "text": json.dumps(body)}]}
        if "/chat/completions" in url:
            resp = {"choices": [{"message": {"content": json.dumps(body)}}]}
        if "/api/chat" in url:
            resp = {"message": {"content": json.dumps(body)}}
        return 200, {}, json.dumps(resp)
