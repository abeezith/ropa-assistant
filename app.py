"""ROPA Assistant entry point.

  ROPA-Assistant.exe                 desktop window (Edge WebView2)
  ROPA-Assistant.exe --browser       same UI in the default browser (fallback)
  ROPA-Assistant.exe --selftest out.json   build verification (used by CI)
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import sys
import tempfile
import time
import traceback


def _setup_logging():
    from ropa.settings import app_dir
    h = logging.handlers.RotatingFileHandler(os.path.join(app_dir(), "ropa.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _trust_windows_certs():
    """Use the Windows certificate store so corporate proxies with their own root CA work."""
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass


def _unblock_downloaded_files():
    """Remove Windows' 'downloaded from the internet' mark (Zone.Identifier stream) from bundled DLLs.

    Files extracted from a downloaded zip carry this mark, and .NET Framework then refuses to load
    pythonnet's Python.Runtime.dll ("Failed to resolve Python.Runtime.Loader.Initialize"), which
    stops the desktop window (WebView2) from starting.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return 0
    roots = {getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable)}
    n = 0
    for root in filter(None, roots):
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.lower().endswith((".dll", ".exe", ".pyd")):
                    try:
                        os.remove(os.path.join(dirpath, f) + ":Zone.Identifier")
                        n += 1
                    except OSError:
                        pass
    return n


class DialogBroker:
    """Runs file/folder dialogs on the Tk main thread when the UI is in the browser (Tk is not thread-safe)."""

    def __init__(self, root):
        import queue
        self.root, self.q = root, queue.Queue()

    def ask(self, kind, initialfile=None, timeout=900):
        import threading
        ev, box = threading.Event(), {}
        self.q.put((kind, initialfile, ev, box))
        ev.wait(timeout)
        return box.get("path")

    def pump(self):
        import queue
        try:
            while True:
                kind, initialfile, ev, box = self.q.get_nowait()
                try:
                    box["path"] = self._run(kind, initialfile)
                except Exception:
                    logging.error("dialog failed: %s", traceback.format_exc())
                finally:
                    ev.set()
        except queue.Empty:
            pass
        self.root.after(150, self.pump)

    def _run(self, kind, initialfile):
        from tkinter import filedialog
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        try:
            if kind == "folder":
                p = filedialog.askdirectory(parent=self.root, title="Choose the project folder")
            elif kind == "save":
                p = filedialog.asksaveasfilename(parent=self.root, defaultextension=".xlsx", initialfile=initialfile or "",
                                                 filetypes=[("Excel workbook", "*.xlsx")])
            else:
                p = filedialog.askopenfilename(parent=self.root, filetypes=[("Excel workbook", "*.xlsx")])
        finally:
            self.root.attributes("-topmost", False)
        return p or None


class JsApi:
    """Facade for pywebview: only plain methods, no nested objects for pywebview to walk."""

    def __init__(self, api):
        self._api = api


def _make_facade(api):
    from ropa.server import public_methods
    for name in public_methods(api):
        def f(self, *a, _n=name):
            return getattr(self._api, _n)(*a)
        f.__name__ = name
        setattr(JsApi, name, f)
    return JsApi(api)


def run_gui(force_browser=False, port=0):
    from ropa import APP_NAME, __version__
    from ropa.api import Api
    from ropa.settings import resource_path
    api = Api()
    if not force_browser:
        try:
            import webview
            win = webview.create_window(f"{APP_NAME} {__version__} · Piramal Foundation", resource_path("ui", "index.html"),
                                        js_api=_make_facade(api), width=1360, height=880, min_size=(1000, 640))
            api.window = win
            webview.start(http_server=True, icon=resource_path("assets", "icon.ico") if sys.platform != "win32" else None)
            return 0
        except Exception as e:
            logging.error("WebView unavailable, falling back to browser: %s", traceback.format_exc())
            api.ui_mode = "browser"
            api.webview_error = f"{type(e).__name__}: {str(e)[:200]}"
            api.window = None
    else:
        api.ui_mode = "browser"
    from ropa.server import serve
    import threading
    import webbrowser
    srv, url = serve(api, port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:  # small control window so the user can reopen or stop the app
        import tkinter as tk
        root = tk.Tk()
        root.title(APP_NAME)
        root.geometry("440x160")
        try:
            root.iconbitmap(resource_path("assets", "icon.ico"))
        except Exception:
            pass
        broker = DialogBroker(root)
        api.dialog_broker = broker
        root.after(150, broker.pump)
        tk.Label(root, text=f"{APP_NAME} is running in your browser.\n{url}\nFile and folder pickers open from this window.", pady=14).pack()
        row = tk.Frame(root)
        row.pack()
        tk.Button(row, text="Open in browser", width=16, command=lambda: webbrowser.open(url)).pack(side="left", padx=6)
        tk.Button(row, text="Quit", width=10, command=root.destroy).pack(side="left", padx=6)
        root.mainloop()
    except Exception:
        print(f"{APP_NAME} running at {url}  (Ctrl+C to stop)")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    srv.shutdown()
    return 0


def selftest(out_path, unblocked=0):
    """End-to-end check of a frozen build: extraction, OCR, masking, mock AI, register write, keyring, webview import."""
    report = {"ok": False, "checks": {}, "platform": sys.platform, "python": sys.version}
    work = tempfile.mkdtemp(prefix="ropa_selftest_")
    os.environ["APPDATA"] = os.path.join(work, "appdata")
    os.environ["ROPA_ANTHROPIC_API_KEY"] = "selftest"
    c = report["checks"]
    c["unblocked_files"] = unblocked
    try:
        from ropa.api import Api
        from ropa.mock import MockTransport
        from ropa.samplegen import make
        import zipfile
        import re
        proj = make(os.path.join(work, "TBMJA_Sample_Project"))
        from ropa.templategen import make_template
        tpl = make_template(os.path.join(work, "ROPA_Template_TEST.xlsx"))
        api = Api(transport=MockTransport())
        master = os.path.join(work, "shared", "PF_ROPA_Master.xlsx")
        os.makedirs(os.path.dirname(master))
        api.save_settings({"provider": "anthropic", "master_path": master, "owner_name": "selftest", "template_path": tpl})

        def wait(j):
            for _ in range(1200):
                s = api.job_status(j)
                if s["done"]:
                    return s
                time.sleep(0.25)
            raise TimeoutError(j)
        project = api.open_project(proj)["project"]
        s = wait(api.start_scan(proj))
        docs = s["result"]["docs"] if s.get("result") else []
        c["scan_files"] = len(docs)
        c["scan_failed"] = [d["rel"] for d in docs if d["status"] == "failed"]
        c["ocr_mou"] = any("MEMORANDUM" in seg.text.upper() for d in api.docs if d.name.startswith("MoU") for seg in d.segments)
        c["eml_attachment"] = any("subprocessors" in d.rel for d in api.docs)
        s = wait(api.start_analyze(project))
        c["analyze_error"] = s.get("error", "")
        ses = api.get_session()
        c["activities"] = len(ses["activities"]) if ses else 0
        r = api.commit(allow_blockers=True)
        c["commit_ok"] = bool(r.get("ok"))
        x = zipfile.ZipFile(master).read("xl/worksheets/sheet2.xml").decode("utf8", "ignore")
        c["dropdowns_in_master"] = len(re.findall(r"<dataValidation ", x))
        r2 = api.commit(allow_blockers=True)
        c["recommit_ok"] = bool(r2.get("ok")) and bool(r2.get("backup"))
        d = api.export_draft(os.path.join(work, "draft.xlsx"))
        c["draft_export"] = bool(d.get("ok"))
        c["draft_import"] = bool(api.import_draft(os.path.join(work, "draft.xlsx")).get("ok"))
        # files must be clean for Excel (openpyxl/LibreOffice tolerate things Excel rejects)
        from ropa.xlsxcheck import lint
        c["excel_lint"] = {os.path.basename(p): lint(p) for p in (master, os.path.join(work, "draft.xlsx"))}
        keep = os.path.join(os.path.dirname(os.path.abspath(out_path)), "selftest_files")
        os.makedirs(keep, exist_ok=True)
        import shutil
        for p in (master, os.path.join(work, "draft.xlsx"), tpl):
            shutil.copy2(p, keep)
        # keyring (Windows Credential Manager)
        try:
            from ropa import settings as S
            S.set_key("selftest", "abc123")
            c["keyring_roundtrip"] = S._kr().get_password(S.KEYRING_SERVICE, "selftest") == "abc123"
            S.delete_key("selftest")
            c["keyring_backend"] = S.keyring_backend_name()
        except Exception as e:
            c["keyring_roundtrip"] = False
            c["keyring_error"] = str(e)
        try:
            import webview  # noqa
            c["webview_import"] = True
            if sys.platform == "win32":
                import clr  # noqa  (initialises pythonnet: fails on blocked DLLs)
                import webview.platforms.winforms  # noqa
                import webview.platforms.edgechromium  # noqa
                c["edgechromium_import"] = True
        except Exception as e:
            c["webview_import"] = False
            c["webview_error"] = str(e)[:300]
        crit = [c["scan_files"] >= 10, not c["scan_failed"], c["ocr_mou"], c["eml_attachment"], not c["analyze_error"],
                c["activities"] >= 1, c["commit_ok"], c["dropdowns_in_master"] >= 10, c["recommit_ok"], c["draft_export"],
                c["draft_import"], c["webview_import"], not any(c["excel_lint"].values())]
        if sys.platform == "win32":
            crit += [c.get("keyring_roundtrip", False), c.get("edgechromium_import", False)]
        report["ok"] = all(crit)
    except Exception:
        report["error"] = traceback.format_exc()
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, default=str)
    return 0 if report["ok"] else 1


def main():
    import warnings
    warnings.filterwarnings("ignore", message="Data Validation extension is not supported")
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--browser", action="store_true", help="open the UI in the default browser instead of a window")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--selftest", metavar="REPORT_JSON")
    a = ap.parse_args()
    unblocked = _unblock_downloaded_files()
    if a.selftest:
        return selftest(a.selftest, unblocked)
    _setup_logging()
    if unblocked:
        logging.info("Removed download mark from %d bundled files", unblocked)
    _trust_windows_certs()
    return run_gui(a.browser, a.port)


if __name__ == "__main__":
    sys.exit(main())
