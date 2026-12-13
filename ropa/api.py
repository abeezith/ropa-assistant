"""Backend API used by the UI (pywebview js_api or the local HTTP fallback). All methods take/return JSON-able data."""
from __future__ import annotations

import datetime as dt
import glob
import json
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections import Counter

from . import __version__, register, settings as S
from .analyze import Analyzer, finalize, iso_val, session_id
from .extract import Doc, scan_folder
from .llm import PROVIDERS, Client, LLMError, ProviderConfig, Router
from .ocr import OCR
from .schema import load_schema

log = logging.getLogger("ropa.api")


class Job:
    def __init__(self, kind):
        self.id = uuid.uuid4().hex[:8]
        self.kind = kind
        self.progress = 0.0
        self.log = []
        self.done = False
        self.error = ""
        self.result = None
        self.cancelled = False
        self.started = time.time()

    def to_dict(self, since=0):
        return {"id": self.id, "kind": self.kind, "progress": round(self.progress, 3), "log": self.log[since:],
                "log_len": len(self.log), "done": self.done, "error": self.error, "result": self.result,
                "elapsed": round(time.time() - self.started, 1)}


class Api:
    def __init__(self, transport=None):
        self.window = None
        self.transport = transport        # injected in tests/selftest
        self.dialog_broker = None         # browser mode: runs dialogs on the Tk main thread
        self.ui_mode = "window"
        self.webview_error = ""
        self.settings = S.load_settings()
        self._load_schema()
        self.org, self.org_path = S.load_org_defaults(self.settings)
        self.docs: list[Doc] = []
        self.session = None
        self.jobs = {}
        self._lock = threading.RLock()
        self._purge_outbound()

    # ------------------------------------------------------------------ basics
    def _load_schema(self):
        self.template, self.template_kind = S.template_path(self.settings)
        self.schema = None
        self.schema_error = ""
        if self.template:
            try:
                self.schema = load_schema(self.template)
            except Exception as e:
                self.schema_error = f"Could not read template {self.template}: {e}"

    def _need_schema(self):
        if self.schema is None:
            raise RuntimeError(self.schema_error or "Choose your organisation's ROPA template in Settings → Register & template first.")

    def choose_template(self, path=None):
        if not path:
            path = self.pick_file("template_open")
        if not path:
            return {"ok": False, "message": "Cancelled"}
        path = path.strip().strip('"')
        if not os.path.isfile(path):
            return {"ok": False, "message": f"File not found: {path}"}
        st = self.save_settings({"template_path": path})
        return {"ok": self.schema is not None, "message": self.schema_error, "state": st}

    def _master_info(self):
        p = self.settings.get("master_path") or ""
        info = {"path": p, "exists": bool(p and os.path.exists(p)), "rows": 0, "overdue": 0}
        if info["exists"] and self.schema is not None:
            try:
                rows, ids = register.read_rows(p, self.schema)
                info["rows"] = len(ids)
                today = dt.date.today()
                for r in rows.values():
                    n = r.get("Next Review Date")
                    n = n.date() if isinstance(n, dt.datetime) else n
                    if isinstance(n, dt.date) and n < today:
                        info["overdue"] += 1
            except Exception as e:
                info["error"] = str(e)
        return info

    def get_state(self):
        provs = {}
        for pid, p in PROVIDERS.items():
            provs[pid] = {"label": p["label"], "residency": p["residency"], "needs_key": p.get("needs_key", False),
                          "default_model": p.get("model", ""), "default_base_url": p.get("base_url", ""),
                          "key_set": bool(S.get_key(pid)) if p.get("needs_key") else None}
        return {"version": __version__, "settings": self.settings, "providers": provs,
                "schema": self.schema.to_dict() if self.schema else None, "schema_error": self.schema_error,
                "template_kind": self.template_kind,
                "org_defaults": self.org, "org_defaults_path": self.org_path, "template": self.template,
                "master": self._master_info(), "keyring": S.keyring_backend_name(), "platform": sys.platform,
                "session": self._session_brief(), "app_dir": S.app_dir(),
                "ui_mode": self.ui_mode, "webview_error": self.webview_error}

    def save_settings(self, patch):
        for k, v in (patch or {}).items():
            if isinstance(v, dict) and isinstance(self.settings.get(k), dict):
                self.settings[k].update(v)
            else:
                self.settings[k] = v
        S.save_settings(self.settings)
        if "template_path" in (patch or {}) or "master_path" in (patch or {}):
            self._load_schema()
        if "master_path" in (patch or {}):
            self.org, self.org_path = S.load_org_defaults(self.settings)
        return self.get_state()

    def set_api_key(self, provider, key):
        if not key or not key.strip():
            return {"ok": False, "message": "Empty key"}
        S.set_key(provider, key)
        return {"ok": True, "message": f"Saved in {S.keyring_backend_name()}"}

    def delete_api_key(self, provider):
        S.delete_key(provider)
        return {"ok": True}

    def _cfg(self, provider):
        s = self.settings
        return ProviderConfig(provider=provider, model=(s.get("models") or {}).get(provider, ""),
                              base_url=(s.get("base_urls") or {}).get(provider, ""), api_key=S.get_key(provider),
                              residency=s.get("custom_residency", "outside_india") if provider == "custom" else "",
                              num_ctx=int(s.get("ollama_num_ctx", 16384)),
                              timeout=600.0 if provider == "ollama" else 180.0)

    def test_provider(self, provider):
        if provider == "none":
            return {"ok": True, "message": "Rules-only mode needs no AI."}
        cfg = self._cfg(provider)
        if PROVIDERS.get(provider, {}).get("needs_key") and not cfg.api_key:
            return {"ok": False, "message": "No API key saved for this provider."}
        try:
            res = Client(cfg, self.transport, max_attempts=1).complete_json(
                "Reply with JSON only.", 'Return {"ok": true, "model": "<your model name>"}', 200)
            return {"ok": True, "message": f"Connected: {cfg.label}", "reply": res}
        except Exception as e:
            return {"ok": False, "message": str(e)[:400]}

    def list_models(self, provider):
        try:
            return {"ok": True, "models": Client(self._cfg(provider), self.transport).list_models()}
        except Exception as e:
            return {"ok": False, "models": [], "message": str(e)[:300]}

    def save_org_defaults(self, data):
        self.org = data
        self.org_path = S.save_org_defaults(self.settings, data)
        return {"ok": True, "path": self.org_path}

    # ------------------------------------------------------------------ dialogs / OS
    @staticmethod
    def _dlg(kind):
        import webview
        fd = getattr(webview, "FileDialog", None)
        if fd is not None:
            return getattr(fd, kind)
        return getattr(webview, f"{kind}_DIALOG")

    def pick_folder(self):
        if self.window is not None:
            r = self.window.create_file_dialog(self._dlg("FOLDER"))
            return r[0] if r else None
        return self._tk_dialog("folder")

    def pick_file(self, purpose):
        save = purpose in ("master_new", "draft_export")  # others: master_open, template_open, draft_import
        types = ("Excel workbook (*.xlsx)",)
        if self.window is not None:
            if save:
                name = "PF_ROPA_Master_Register.xlsx" if purpose == "master_new" else self._draft_name()
                r = self.window.create_file_dialog(self._dlg("SAVE"), save_filename=name, file_types=types)
                p = r if isinstance(r, str) else (r[0] if r else None)
            else:
                r = self.window.create_file_dialog(self._dlg("OPEN"), file_types=types)
                p = r[0] if r else None
            if p and save and not p.lower().endswith(".xlsx"):
                p += ".xlsx"
            return p
        name = None
        if save:
            name = "PF_ROPA_Master_Register.xlsx" if purpose == "master_new" else self._draft_name()
        return self._tk_dialog("save" if save else "open", name)

    def _tk_dialog(self, kind, initialfile=None):
        if self.dialog_broker is not None:
            return self.dialog_broker.ask(kind, initialfile)
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            if kind == "folder":
                p = filedialog.askdirectory()
            elif kind == "save":
                p = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile=initialfile or "", filetypes=[("Excel", "*.xlsx")])
            else:
                p = filedialog.askopenfilename(filetypes=[("Excel", "*.xlsx")])
            root.destroy()
            return p or None
        except Exception:
            log.error("dialog failed: %s", traceback.format_exc())
            return None

    def open_path(self, path):
        if not path or not os.path.exists(path):
            return {"ok": False, "message": "Not found"}
        if sys.platform == "win32":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return {"ok": True}

    # ------------------------------------------------------------------ jobs
    def _start(self, kind, fn):
        job = Job(kind)
        self.jobs[job.id] = job

        def progress(msg, frac=None):
            job.log.append(f"{time.strftime('%H:%M:%S')}  {msg}")
            if frac is not None:
                job.progress = frac

        def run():
            try:
                job.result = fn(progress, lambda: job.cancelled)
            except Exception as e:
                job.error = str(e)
                log.error("job %s failed: %s", kind, traceback.format_exc())
                progress("ERROR: " + str(e))
            finally:
                job.done = True
                job.progress = 1.0
        threading.Thread(target=run, daemon=True).start()
        return job.id

    def job_status(self, job_id, since=0):
        j = self.jobs.get(job_id)
        return j.to_dict(since) if j else {"error": "unknown job", "done": True}

    def cancel_job(self, job_id):
        j = self.jobs.get(job_id)
        if j:
            j.cancelled = True
        return {"ok": True}

    # ------------------------------------------------------------------ project & scan
    def _session_path(self, folder):
        d = os.path.join(S.app_dir(), "sessions")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, session_id(folder) + ".json")

    def open_project(self, folder):
        if not folder or not os.path.isdir(folder):
            return {"ok": False, "message": "Folder not found"}
        rec = [folder] + [f for f in self.settings.get("recent_folders", []) if f != folder]
        self.settings["recent_folders"] = rec[:8]
        S.save_settings(self.settings)
        prev = None
        sp = self._session_path(folder)
        if os.path.exists(sp):
            try:
                with open(sp, "r", encoding="utf-8") as fh:
                    prev = json.load(fh)
            except Exception:
                prev = None
        self.docs = []
        self.session = None
        project = (prev or {}).get("project") or {"folder": folder, "name": os.path.basename(os.path.normpath(folder)),
                                                  "programme": "", "department": "", "states": "", "notes": ""}
        project["folder"] = folder
        return {"ok": True, "project": project, "previous_session": bool(prev and prev.get("activities")),
                "previous_when": (prev or {}).get("updated", ""), "known_ids": (prev or {}).get("known_ids", [])}

    def resume_session(self, folder):
        sp = self._session_path(folder)
        with open(sp, "r", encoding="utf-8") as fh:
            self.session = json.load(fh)
        self._refinalize_all()
        return self.get_session()

    def start_scan(self, folder):
        self._need_schema()

        def fn(progress, cancel):
            ocr = OCR(int(self.settings.get("ocr_max_pages", 25))) if self.settings.get("ocr", True) else None
            progress(f"Scanning {folder}", 0.01)
            docs = scan_folder(folder, ocr=ocr, max_mb=int(self.settings.get("max_file_mb", 60)), progress=progress, cancel=cancel)
            self.docs = docs
            if ocr and ocr.error:
                progress(ocr.error)
            n_ok = sum(1 for d in docs if d.status in ("ok", "ocr"))
            progress(f"Read {n_ok} of {len(docs)} files", 1.0)
            return {"docs": [d.summary() for d in docs]}
        return self._start("scan", fn)

    def set_doc_include(self, doc_id, include):
        for d in self.docs:
            if d.id == doc_id:
                d.include = bool(include)
        return {"ok": True}

    def get_doc_text(self, doc_id, limit=20000):
        for d in self.docs:
            if d.id == doc_id:
                return {"text": "\n\n".join(f"--- {s.loc} ---\n{s.text}" for s in d.segments)[:limit]}
        return {"text": ""}

    # ------------------------------------------------------------------ analysis
    def _router(self, progress):
        prov = self.settings.get("provider", "none")
        if prov == "none":
            return None, True
        chain = [self._cfg(prov)]
        for fb in self.settings.get("fallbacks", []) or []:
            if fb in (prov, "none") or fb not in PROVIDERS:
                continue
            c = self._cfg(fb)
            if PROVIDERS[fb].get("needs_key") and not c.api_key:
                continue
            chain.append(c)
        if PROVIDERS.get(prov, {}).get("needs_key") and not chain[0].api_key:
            raise LLMError(f"No API key saved for {PROVIDERS[prov]['label']}. Add it in Settings, or choose 'No AI (rules only)'.")
        r = Router(chain=chain, allow_cross_border_fallback=bool(self.settings.get("allow_cross_border_fallback")),
                   transport=self.transport, on_event=lambda m: progress(m))
        local = chain[0].resolved()[2] == "local"
        return r, local

    def _outbound_logger(self, project_name, provider_label):
        if not self.settings.get("log_outbound", True):
            return None
        d = os.path.join(S.app_dir(), "outbound")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{dt.date.today().isoformat()}.jsonl")
        lock = threading.Lock()

        def logger(purpose, system, user):
            with lock, open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"time": dt.datetime.now().isoformat(timespec="seconds"), "project": project_name,
                                     "provider": provider_label, "purpose": purpose, "chars": len(system) + len(user),
                                     "prompt": user}, ensure_ascii=False) + "\n")
        return logger

    def _purge_outbound(self, days=30):
        d = os.path.join(S.app_dir(), "outbound")
        cutoff = time.time() - days * 86400
        for f in glob.glob(os.path.join(d, "*.jsonl")):
            try:
                if os.path.getmtime(f) < cutoff:
                    os.remove(f)
            except OSError:
                pass

    def start_analyze(self, project):
        self._need_schema()

        def fn(progress, cancel):
            if not self.docs:
                raise RuntimeError("Scan the project folder first.")
            router, local = self._router(progress)
            master = self.settings.get("master_path") or ""
            reg_rows, reg_ids = register.read_rows(master, self.schema) if master and os.path.exists(master) else ({}, [])
            label = router.chain[0].label if router else "rules only"
            progress(f"Analysing with {label}" + ("" if local or not router else " — personal identifiers are masked before sending"), 0.02)
            masked = Counter()
            an = Analyzer(self.schema, self.settings, self.org, router, reg_rows, progress, cancel, masked,
                          self._outbound_logger(project.get("name", ""), label) if router else None, local_only=local)
            res = an.run(project, self.docs)
            # Activity IDs for new activities
            reserved = []
            for a in res["activities"]:
                f = a["fields"]
                if not a.get("existing_id"):
                    aid = register.make_activity_id(reg_ids, f["Department / Function"]["value"] or project.get("department", ""),
                                                    f["Programme"]["value"] or project.get("programme", ""), self.org, reserved)
                    reserved.append(aid)
                    f["Activity ID"].update({"value": aid, "source": "auto", "confidence": "high", "note": "New ID - next free number in the register"})
            included = [d for d in self.docs if d.include and d.segments]
            self.session = {"project": project, "provider": label, "summary": res["summary"],
                            "docs": [d.summary() for d in self.docs], "activities": res["activities"],
                            "signals_meta": res["signals_meta"], "masked_counts": res["masked_counts"],
                            "errors": res.get("errors", []), "created": dt.datetime.now().isoformat(timespec="seconds"),
                            "doc_count": len(included), "card_key": res["activities"][0]["key"] if res["activities"] else None,
                            "known_ids": project.get("known_ids", [])}
            self._project_findings()
            self._refinalize_all()
            self._save_session()
            if res["masked_counts"]:
                progress("Masked before sending: " + ", ".join(f"{k} {v}" for k, v in res["masked_counts"].items()))
            for e in res.get("errors", []):
                progress("Warning: " + e)
            return {"activities": len(res["activities"])}
        return self._start("analyze", fn)

    def _project_findings(self):
        pf = []
        meta = self.session.get("signals_meta", {})
        for ds in meta.get("datasets_with_personal_data", []):
            pf.append({"severity": "warning", "field": "Project folder",
                       "message": f"'{ds['doc']}' holds personal data ({ds.get('rows')} rows; columns {', '.join(ds['personal_columns'][:6])}). "
                                  "Keep personal datasets in the approved system, not in shared project-document folders.",
                       "ref": "DPDP s.8(5) reasonable security safeguards"})
        prov = self.settings.get("provider")
        if prov not in ("none", "ollama", "sarvam") and PROVIDERS.get(prov, {}).get("residency") == "outside_india":
            pf.append({"severity": "info", "field": "AI provider",
                       "message": f"Masked excerpts were processed by {PROVIDERS[prov]['label']} outside India. Use Ollama (local) or Sarvam (India) for highly sensitive projects.",
                       "ref": "DPDP s.16"})
        self.session["project_findings"] = pf

    def _all_ids(self):
        master = self.settings.get("master_path") or ""
        _, reg_ids = register.read_rows(master, self.schema) if master and os.path.exists(master) else ({}, [])
        mine = [a["fields"]["Activity ID"]["value"] for a in self.session["activities"]]
        existing = {a.get("existing_id") for a in self.session["activities"] if a.get("existing_id")}
        return [i for i in reg_ids if i not in existing] + mine

    def _refinalize_all(self):
        if not self.session:
            return
        ids = self._all_ids()
        for a in self.session["activities"]:
            finalize(a, self.schema, ids, self.session.get("provider", ""), self.session.get("doc_count", 0))

    def _save_session(self):
        if not self.session:
            return
        self.session["updated"] = dt.datetime.now().isoformat(timespec="seconds")
        p = self._session_path(self.session["project"]["folder"])
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.session, fh, ensure_ascii=False, default=str)
        os.replace(tmp, p)

    def _session_brief(self):
        if not self.session:
            return None
        return {"project": self.session["project"], "activities": len(self.session["activities"])}

    def get_session(self):
        return self.session

    def _act(self, key):
        for a in self.session["activities"]:
            if a["key"] == key:
                return a
        raise KeyError(key)

    def update_field(self, key, header, value):
        a = self._act(key)
        f = a["fields"].setdefault(header, {"value": "", "evidence": []})
        f.update({"value": "" if value is None else str(value), "source": "user", "confidence": "high"})
        if header == "Activity Name":
            a["name"] = value
        self._refinalize_all()
        self._save_session()
        return a

    def update_project(self, patch):
        if self.session:
            self.session["project"].update(patch or {})
            self._save_session()
        return {"ok": True}

    def add_activity(self, name):
        if not self.session:
            raise RuntimeError("Analyse a project first.")
        base = self.session["activities"][0] if self.session["activities"] else None
        fields = {}
        for f in self.schema.fields:
            v = ""
            if base and f.header in ("Department / Function", "Programme", "State(s) / Geography", "Owner Name", "Owner Role",
                                     "Owner Email", "Last Reviewed Date", "Next Review Date"):
                v = base["fields"][f.header]["value"]
            elif f.header in (self.org.get("fields") or {}) and not str(self.org["fields"][f.header]).startswith("<"):
                v = self.org["fields"][f.header]
            fields[f.header] = {"value": v, "source": "default" if v else "", "confidence": "medium" if v else "", "evidence": [], "guidance": "", "note": ""}
        fields["Activity Name"].update({"value": name, "source": "user", "confidence": "high"})
        fields["Version"].update({"value": "1.0", "source": "auto"})
        ids = self._all_ids()
        master = self.settings.get("master_path") or ""
        _, reg_ids = register.read_rows(master, self.schema) if master and os.path.exists(master) else ({}, [])
        aid = register.make_activity_id(reg_ids, fields["Department / Function"]["value"], fields["Programme"]["value"], self.org, ids)
        fields["Activity ID"].update({"value": aid, "source": "auto", "confidence": "high"})
        a = {"key": uuid.uuid4().hex[:10], "existing_id": None, "name": name, "description": "Added manually", "fields": fields,
             "previous": {}, "status": "new", "key_docs": []}
        self.session["activities"].append(a)
        self._refinalize_all()
        self._save_session()
        return a

    def delete_activity(self, key):
        self.session["activities"] = [a for a in self.session["activities"] if a["key"] != key]
        if self.session.get("card_key") == key:
            self.session["card_key"] = self.session["activities"][0]["key"] if self.session["activities"] else None
        self._refinalize_all()
        self._save_session()
        return {"ok": True}

    def set_card_activity(self, key):
        self.session["card_key"] = key
        self._save_session()
        return {"ok": True}

    # ------------------------------------------------------------------ register
    def _values(self, a):
        return {h: v.get("value", "") for h, v in a["fields"].items()}

    def _prepared(self):
        master = self.settings.get("master_path") or ""
        rows, _ = register.read_rows(master, self.schema) if master and os.path.exists(master) else ({}, [])
        out = []
        for a in self.session["activities"]:
            vals = self._values(a)
            aid = vals.get("Activity ID")
            if aid in rows:
                ch = register.diff_row(self.schema, rows[aid], vals)
                st = a["fields"].get("Approval Status", {})
                if ch and st.get("source") != "user" and vals.get("Approval Status") in ("Approved", "Reviewed"):
                    vals["Approval Status"] = "Under Review"
            out.append(vals)
        return out

    def preview_commit(self):
        master = self.settings.get("master_path") or ""
        if not master:
            return {"ok": False, "message": "Choose the master register file in Settings first."}
        plan = register.plan_commit(master, self.schema, self._prepared())
        blockers = [(a["fields"]["Activity ID"]["value"], x) for a in self.session["activities"] for x in a.get("findings", []) if x["severity"] == "blocker"]
        return {"ok": True, "master": master, "exists": os.path.exists(master), "plan": plan,
                "blockers": [{"id": i, "field": x["field"], "message": x["message"]} for i, x in blockers]}

    def commit(self, allow_blockers=False):
        master = self.settings.get("master_path") or ""
        if not master:
            return {"ok": False, "message": "Choose the master register file in Settings first."}
        if not os.path.exists(master) and self.template_kind not in ("template", "bundled"):
            return {"ok": False, "message": "The register does not exist yet and no ROPA template is set. Choose the template in Settings → Register & template."}
        blockers = sum(a.get("blockers", 0) for a in self.session["activities"])
        if blockers and not allow_blockers:
            return {"ok": False, "message": f"{blockers} blocker(s) remain. Fix them or confirm to fill anyway (rows stay 'Draft')."}
        vals = self._prepared()
        if blockers:
            for v, a in zip(vals, self.session["activities"]):
                if a.get("blockers") and v.get("Approval Status") in ("Approved", "Reviewed"):
                    v["Approval Status"] = "Draft"
        card_key = self.session.get("card_key")
        card_id = next((a["fields"]["Activity ID"]["value"] for a in self.session["activities"] if a["key"] == card_key), None)
        user = self.settings.get("owner_name") or None
        try:
            res = register.commit(master, self.template, self.schema, vals, user=user, card_id=card_id,
                                  project_name=self.session["project"].get("name", ""))
        except register.RegisterBusy as e:
            return {"ok": False, "busy": True, "message": str(e)}
        # remember IDs for this folder so next quarter maps to the same rows
        ids = [v["Activity ID"] for v in vals]
        self.session["known_ids"] = sorted(set(self.session.get("known_ids", []) + ids))
        self.session["project"]["known_ids"] = self.session["known_ids"]
        rows, _ = register.read_rows(master, self.schema)
        for a in self.session["activities"]:
            aid = a["fields"]["Activity ID"]["value"]
            a["existing_id"] = aid
            a["status"] = "update"
            a["previous"] = {k: iso_val(v) for k, v in rows.get(aid, {}).items()}
            for h, fv in a["fields"].items():
                pv = a["previous"].get(h)
                if pv not in (None, ""):
                    fv["prev"] = str(pv)
                    fv["value"] = str(pv)
        self.session["last_commit"] = {"time": dt.datetime.now().isoformat(timespec="seconds"), **{k: res[k] for k in ("path", "backup", "created")}}
        self._refinalize_all()
        self._save_session()
        return {"ok": True, **res}

    def _draft_name(self):
        nm = (self.session or {}).get("project", {}).get("name", "Project")
        safe = "".join(ch if ch.isalnum() or ch in " _-" else "_" for ch in nm).strip() or "Project"
        return f"ROPA_Draft_{safe}_{dt.date.today():%Y-%m-%d}.xlsx"

    def export_draft(self, path=None):
        if not path:
            path = self.pick_file("draft_export")
        if not path:
            return {"ok": False, "message": "Cancelled"}
        register.export_draft(path, self.template, self.schema, self.session["activities"])
        return {"ok": True, "path": path}

    def import_draft(self, path=None):
        if not path:
            path = self.pick_file("draft_import")
        if not path:
            return {"ok": False, "message": "Cancelled"}
        rows = register.import_draft(path, self.schema)
        by_id = {a["fields"]["Activity ID"]["value"]: a for a in self.session["activities"]}
        changed, added = 0, 0
        for r in rows:
            a = by_id.get(r.get("Activity ID"))
            if a is None:
                a = self.add_activity(r.get("Activity Name") or "Imported activity")
                if r.get("Activity ID"):
                    a["fields"]["Activity ID"]["value"] = r["Activity ID"]
                added += 1
            for h, v in r.items():
                f = a["fields"].setdefault(h, {"value": "", "evidence": []})
                if str(f.get("value", "")) != str(v):
                    f.update({"value": v, "source": "user", "confidence": "high"})
                    changed += 1
        self._refinalize_all()
        self._save_session()
        return {"ok": True, "changed": changed, "added": added, "path": path}

    def create_master(self, path=None):
        if self.template_kind not in ("template", "bundled"):
            return {"ok": False, "message": "Choose your organisation's ROPA template (Settings → Register & template) before creating a new register."}
        if not path:
            path = self.pick_file("master_new")
        if not path:
            return {"ok": False, "message": "Cancelled"}
        created = register.ensure_master(path, self.template)
        self.save_settings({"master_path": path})
        return {"ok": True, "path": path, "created": created}

    def choose_master(self, path=None):
        if not path:
            path = self.pick_file("master_open")
        if not path:
            return {"ok": False, "message": "Cancelled"}
        path = path.strip().strip('"')
        self.save_settings({"master_path": path})
        return {"ok": True, "path": path}

    def repair_file(self, path=None):
        """Fix a register or draft written by v1.0.0/1.0.1 that Excel reports as damaged."""
        self._need_schema()
        if not path:
            path = self.pick_file("repair_open")
        if not path:
            return {"ok": False, "message": "Cancelled"}
        path = path.strip().strip('"')
        if not os.path.isfile(path):
            return {"ok": False, "message": f"File not found: {path}"}
        from .xlsxcheck import lint
        before = lint(path)
        if not before:
            return {"ok": True, "message": "This file has no known problems; nothing changed.", "path": path}
        try:
            bk = register.repair_workbook(path, self.schema)
        except register.RegisterBusy as e:
            return {"ok": False, "message": str(e)}
        after = lint(path)
        return {"ok": not after, "path": path, "backup": bk, "fixed": len(before) - len(after),
                "message": "Repaired - it should now open in Excel." if not after else "Some problems remain: " + "; ".join(after[:3])}

    def register_rows(self):
        master = self.settings.get("master_path") or ""
        if not master or not os.path.exists(master) or self.schema is None:
            return {"rows": []}
        rows, _ = register.read_rows(master, self.schema)
        out = []
        for aid, r in rows.items():
            out.append({"id": aid, "name": r.get("Activity Name") or "", "programme": r.get("Programme") or "",
                        "owner": r.get("Owner Name") or "", "status": r.get("Approval Status") or "",
                        "next": register._iso(r.get("Next Review Date")), "risk": r.get("Risk Rating") or ""})
        return {"rows": out}
