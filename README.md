# Recruitment & Outreach Automation System

Python 3.11+ platform for recruitment consultants: job collection, recruiter management, transparent job matching,
AI-assisted **fact-preserving** resume customization (DOCX/PDF), approval-gated Gmail outreach, follow-ups,
reply sync and analytics. Streamlit dashboard + optional FastAPI.

## Safety principles (built into the code)
- **Nothing is sent automatically.** A message must be approved by a human; a customized resume must be approved and
  must have passed validation before it can be attached.
- **No fabrication.** AI output is validated: new numbers, new technologies, changed dates, or unverified skills are
  rejected and the original text is kept. Titles/employers/dates lines are never rewritten.
- **No LinkedIn scraping / CAPTCHA bypass / cookie harvesting.** LinkedIn URLs are refused; import CSV/JSON exports.
- **Recruiter emails are never guessed**; only addresses literally supplied/present in text are used.
- **Duplicate outreach prevented** (unique constraint on candidate + recruiter + job, normalized emails).
- **Test mode** redirects every email to `EMAIL_TEST_ADDRESS` (default ON). No throttling tricks to dodge spam filters.
- "Sent" ≠ "delivered": Gmail only confirms acceptance. Bounce → Failed; a reply proves delivery.

## Install (Windows 10/11)
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env
python -m backend.database
streamlit run app.py
```
Optional API: `uvicorn backend.api:app --reload` (docs at http://127.0.0.1:8000/docs).
Run tests: `python -m pytest --cov=. -q`.

## Configuration (.env)
| Variable | Meaning |
|---|---|
| `DATABASE_URL` | `sqlite:///data/recruitment.db` (default) or `postgresql+psycopg2://user:pass@host/db` |
| `ADMIN_PASSWORD` | Enables dashboard login + API key. **Set it if the app is reachable by others.** |
| `SECRET_KEY` | Fernet key for encrypted credential storage (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) |
| `PREFERRED_AI_PROVIDER` | `gemini` (primary) / `groq` (fallback) / `openrouter` |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` + `*_MODEL` | Provider keys/models; none required to run the app |
| `EMAIL_TEST_MODE`, `EMAIL_TEST_ADDRESS` | Redirect all mail while testing |
| `FOLLOWUP_WAIT_DAYS` | Default 7 |
| `IMAP_HOST/USER/PASSWORD` | Optional read-only IMAP sync (use an app password) |

### AI providers
Get keys: Gemini (aistudio.google.com), Groq (console.groq.com), OpenRouter (openrouter.ai). Put them in `.env`, then
**Integrations → Run connection test**. Without keys, Resume customization runs in *no-AI mode* (only re-orders verified skills).
Fallback order: preferred → gemini → groq → openrouter, with retries/backoff and timeouts. Keys are sent in headers and redacted from logs.

### Gmail OAuth setup
1. console.cloud.google.com → new project → enable **Gmail API**.
2. OAuth consent screen (External, add yourself as test user).
3. Credentials → Create **OAuth client ID → Desktop app** → download JSON → save as `credentials.json` in the project root.
4. Dashboard → **Integrations → Connect Gmail**. The token is stored in `data/gmail_token.json` (git-ignored).
Scopes: `gmail.send`, `gmail.readonly`, `gmail.compose`. Reply sync never modifies your mailbox.

## Workflow
1. **Candidates** → add profile (only truthful skills!) → upload resumes (DOCX/PDF), assign to roles.
2. **Job Opportunities** → manual entry, CSV/JSON import (+filters: USA, C2C, contract, titles, skills, experience, exclusions), or a public job URL. See `database/seeds/sample_jobs.csv`.
3. **Recruiters** → add contacts or extract emails literally present in pasted text.
4. **AI Customization** → pick candidate + job → customized DOCX + PDF + validation report.
5. **Resume Studio → Review & approve** → compare before/after → approve.
6. **Email Outreach** → generate draft, edit, save (duplicate check) → approve → send (test mode first!).
7. **Follow-ups** (after 7 days, no reply/unsubscribe) → draft → approve → threaded send (In-Reply-To/References/threadId).
8. **Reply Management** → sync Gmail/IMAP → replies, bounces, unsubscribes update status automatically.
9. **Analytics** → filters, Plotly charts, CSV / HTML / PDF exports (also under `data/exports/`).

## Adding a customizer for a new client's resume design
If the default parser mis-reads a client's layout (columns, banner tables, nested tables, odd margins):
1. Create `customizers/jane_customizer.py`:
```python
from customizers.default_customizer import DefaultResumeCustomizer
from customizers.registry import registry
from document_processing.docx_parser import flatten_paragraphs
from document_processing.structure_extractor import extract_sections

class JaneResumeCustomizer(DefaultResumeCustomizer):
    key = "jane"
    @classmethod
    def detect_score(cls, document) -> float:   # optional: enables automatic selection
        return 0.0
    def extract_sections(self, document):
        return extract_sections(flatten_paragraphs(document), reset_on_cell_change=True)  # or your own logic

registry.register("jane", JaneResumeCustomizer, candidate_ids=("<candidate id>",), template_ids=("jane_template",))
```
2. Nothing else: every `*_customizer.py` is auto-discovered. `customize_resume()` picks it via
   explicit candidate setting → candidate-id mapping → template id → structure detection → default fallback, and logs the choice.
   Built-in examples: `safi_customizer.py` (two-column sidebar tables), `tanuja_customizer.py` (banner/letter-spaced headings).
   Output is always validated (paragraphs, tables, headers/footers, sections, dates, numbers, skills, page count, formatting).

## Project layout
`config/` settings, roles, client config, logging · `backend/` models, schemas, repositories, API, DB ·
`services/` matching, import, discovery, email, sending, follow-ups, reply sync, analytics ·
`integrations/` Gemini/Groq/OpenRouter/Gmail/job sources · `customizers/` registry + customizers ·
`document_processing/` parsers, structure, style preservation, converters, validator · `dashboard/` Streamlit pages · `tests/`.
Migrations: `alembic revision --autogenerate -m "init"` then `alembic upgrade head` (the app also auto-creates tables for local use).

## Format preservation
Edits are made **in place on a copy** of the original DOCX with python-docx: paragraph/run properties, tables, headers/footers,
margins, numbering and page breaks stay untouched; only run text changes (bold labels like `Languages:` are kept as separate runs).
PDF export: Word via docx2pdf (Windows) → LibreOffice → text-only fallback (flagged as *degraded*). PDF input is converted with
pdf2docx when installed (else flagged text-only fallback); scanned/image PDFs are rejected with a clear message.

## Known limitations (honest list)
- Resumes built from text boxes / floating shapes are reported as unsupported (write a customizer).
- PDF→DOCX layout fidelity depends on pdf2docx; exact visual parity is not guaranteed for complex PDFs.
- Page-count validation needs Word or LibreOffice to render a PDF.
- Gmail delivery cannot be verified beyond acceptance/bounce/reply. Gmail quota errors are reported, not bypassed.
- Single-admin access control (shared password); not a multi-user RBAC system.
- Playwright is installed for authorized workflows only; no job-board browser automation ships by default.
- This build was developed in an offline sandbox: see "Verification status" below.

## Verification status
Executed and passing in the build environment (offline; dependencies available there): job matching, skill extraction, importers/filters,
DOCX/PDF parsing, structure extraction, all customizers + registry, format-preserving rewriting, validator, AI response validation,
AI clients (mocked HTTP), upload/path security, email generation, Gmail MIME/test-mode, follow-up rules, reply matching, analytics + exports.
**Written but NOT executed there** (SQLAlchemy/FastAPI/Streamlit/Plotly could not be installed offline): `backend/*` (models, repositories, API),
`services/gmail_sender.py`, `followup_sender.py`, `imap_reply_detector.py`, `notification_service.py`, all `dashboard/*`, and the DB tests
(`test_database.py`, `test_duplicate_prevention.py`). Run `python -m pytest -q` after installing requirements and report/fix anything that fails;
the Gmail OAuth flow and live AI calls need your own credentials.
