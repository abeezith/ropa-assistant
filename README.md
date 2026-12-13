# ROPA Assistant (Piramal Foundation · DPDP)

A Windows desktop tool that reads a project's documents, proposes every ROPA field with evidence, flags DPDP gaps, and writes the corrected rows into the shared master register in one click. You repeat it each quarter.

## What it does
1. **Project**: choose the project folder (sub-folders are included).
2. **Documents & analysis**: reads PDF (scanned too, via offline OCR), Word, Excel, PowerPoint, CSV, text/HTML, Outlook `.msg` and `.eml` (with attachments), photos, ODK XLSForms and DHIS2 metadata JSON.
   - Built-in rules (no AI) detect systems, data categories, children, vulnerable groups, consent artefacts, retention, encryption, sharing, AI use, cross-border hints and more.
   - The AI (your choice) finds the distinct processing activities and fills each field with a confidence level, verbatim evidence quotes (checked against the documents) and one-line guidance.
3. **Review & correct**: one card per activity, grouped A–I like the template. Each field shows where its value came from (AI / Rules / Last quarter / Org default / You), confidence, evidence, last quarter's value, other suggestions and DPDP findings with one-click fixes. You can filter to "needs attention", "changed since last quarter" or "empty".
4. **Fill register**: previews what will be added or updated, then writes it. Before writing, it:
   - locks the register file and makes a timestamped backup in `_ROPA_backups`;
   - matches rows by **Activity ID**, bumps the Version, sets the Last and Next review dates, and adds a Change Log entry;
   - fills the **Activity Card** sheet (formerly `Sheet1`) for the selected activity.

   Rows with unresolved blockers stay **Draft**.
5. **Excel review (optional)**: export a colour-coded draft (evidence and guidance in cell comments, plus a "Guidance & Evidence" sheet), correct it in Excel, import it back. Everything is re-checked before filling.

## DPDP checks (guidance, not legal advice)
These checks come from the DPDP Act 2023, the DPDP Rules 2025 (G.S.R. 846(E), 13 Nov 2025) and the template's Instructions tab. They cover:
- mandatory columns and dropdown values;
- Activity ID format;
- for consent (s.6): a consent artefact, a notice and a withdrawal route;
- for children (s.9, Rule 10, Fourth Schedule): a DPIA and the parental-consent SOP;
- DPIA triggers;
- a signed DPA before any processor is used;
- cross-border transfers (s.16), including foreign AI/SaaS listed while "Cross-border" says No;
- an AI vendor name and a human review point for automated decisions;
- encryption, access review, logs and backups (Rule 6);
- retention, deletion and the evidence of deletion (s.8(7));
- grievance turnaround of 90 days at most (Rule 14(3));
- the breach playbook (Rule 7);
- risk rating sanity and overdue reviews.

## Privacy by design
- **API keys** are kept in Windows Credential Manager only, never in files.
- **Cloud providers** (Claude, OpenAI, Gemini, custom) get only the relevant excerpts. Before anything is sent, the laptop masks Aadhaar (checksum-validated), ABHA, PAN, IFSC/bank account numbers, mobile numbers, non-PF emails, GPS, dates of birth, Nikshay IDs and labelled names.
- **Datasets of people** (CSV/XLSX line lists) are read for their column names and row counts only. Their cell values are never read or sent. The tool also warns that the file sits in a document folder.
- **Data residency**: Ollama runs fully offline and Sarvam is India-hosted. A fallback never moves data from an India/local provider to one outside India unless you allow it in Settings.
- **Outbound log**: a local log of exactly what was sent (`%APPDATA%\ROPA-Assistant\outbound`) is kept for 30 days and can be switched off.
- **Prompt injection**: the AI is told that document text is data, not instructions.

## AI providers
Pick one in **Settings → AI provider**, paste the key and press **Test connection**. Use **List** to see the models available to your key.

| Provider | Where data goes | Notes |
|---|---|---|
| Claude (Anthropic) | outside India | default model `claude-sonnet-5-5` |
| OpenAI | outside India | default `gpt-5.6-terra` (editable) |
| Google Gemini | outside India | OpenAI-compatible endpoint, default `gemini-3.8-flash` |
| Sarvam AI | India | `sarvam-105b` |
| Ollama | this laptop | install Ollama and `ollama pull qwen3:8b` (≈16 GB RAM recommended) |
| Custom | you declare | any OpenAI-compatible endpoint (Azure OpenAI, PF gateway, vLLM, LM Studio) |
| No AI | this laptop | rules only |

Every call has a timeout. Retries apply only to 408/409/425/429/5xx/529 and network errors, with exponential backoff and jitter that honours Retry-After. After that the tool falls back to the next provider you ticked. Authentication errors (401/403) are shown, not silently switched.

## First-time setup (DPO / Working Group)
The organisation's ROPA template is **not** part of this repository or the public build.
1. Save the template as `ROPA_Template*.xlsx` in the shared folder that holds (or will hold) the master register. Every user then picks it up automatically. Alternatively, each user can set it in **Settings → Register & template**. Columns and dropdowns are read from the template at runtime, so template updates need no code change.
2. Choose the register in the app: **Fill register → Create new register…** (made from the template) or **Choose existing register…**. An existing register is also enough for the app to read the columns.
3. **Settings → Org defaults (DPO)**: replace the `<placeholders>`. These include the grievance channel, escalation path, breach playbook, notice ID, encryption standard and Activity ID function codes. They are saved as `ROPA_org_defaults.json` next to the register, so everyone shares one copy. Placeholders are never written into the register.
4. Each user: **Settings → About me** (name, role, email) and **AI provider**.

## Quarterly cycle
Open the same project folder. The tool remembers which Activity IDs it filled for that folder and also matches by programme and activity name. It pre-loads last quarter's values, highlights what changed, and writes updates to the same rows.

Rows that were Approved or Reviewed become **Under Review** when their content changes, unless you set the status yourself.

## Building the .exe (GitHub Actions)
1. Push this folder to a GitHub repository (private is fine).
2. The workflow `.github/workflows/build.yml` runs on every push on `windows-latest`. It:
   - runs the unit tests;
   - builds `ROPA-Assistant.exe` (one file) and `ROPA-Assistant-portable.zip` (one folder, which starts faster);
   - runs `ROPA-Assistant.exe --selftest`, which scans synthetic sample documents with OCR, runs a mock AI, writes and re-writes a register built from a generic stand-in template (`ropa/templategen.py`), does a draft round-trip, and checks Windows Credential Manager and WebView2;
   - uploads the results as build artifacts.
3. **Releases are automatic**: when `__version__` in `ropa/__init__.py` changes and is pushed to `main`, the workflow publishes GitHub Release `v<version>` with the exe and zip attached. Pushing a `v*` tag does the same.

To build locally instead, run `build_exe.bat` (needs Python 3.12). For an internal build that ships with the template, put it in `assets/` as `ROPA_Template*.xlsx` before building. The file is git-ignored, so it is never committed. Do not publish that build.

**Notes**
- The exe is unsigned, so SmartScreen may warn on first run. Sign it with PF's code-signing certificate if you have one.
- The one-file exe is about 100 MB because the offline OCR engine is bundled, and it unpacks itself at each start (a few seconds). The portable zip avoids that.
- If Edge WebView2 is missing, the app opens in the default browser instead (`--browser`).

## Run from source
```
pip install -r requirements-dev.txt
python app.py            # desktop window
python app.py --browser  # in the browser
python -m pytest -q tests
python -m ropa.samplegen samples\Demo   # synthetic demo project
```

## Project layout
```
app.py                 entry point (window / --browser / --selftest)
ropa/extract.py        document readers (+ email attachments, XLSForm, DHIS2, datasets as headers only)
ropa/ocr.py            offline OCR (RapidOCR / ONNX Runtime)
ropa/pii.py            identifier masking
ropa/signals.py        rule-based detectors with evidence
ropa/llm.py            providers, retries, fallback, residency guard
ropa/analyze.py        activity discovery, per-section extraction, merge, evidence verification
ropa/rules.py          DPDP checks and risk suggestion
ropa/register.py       lock, backup, update-by-ID, Change Log, Activity Card, draft export/import
ropa/api.py            backend for the UI;  ui/index.html  the interface
ropa/templategen.py    generic stand-in template for tests/CI
assets/                org defaults (placeholders), icon
tests/                 unit tests (retries/fallback, masking, rules, register concurrency)
```
