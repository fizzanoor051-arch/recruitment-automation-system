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

## Statuses
`draft → approved → sent → delivered* → replied`, plus `failed` (bounce / send error), `unsubscribed`, `closed`; `follow_up_due` is derived
(sent/delivered + waiting period elapsed, no reply/unsubscribe/prior follow-up). *`delivered` is set **only** with verifiable evidence
(an automatic reply from the recipient's system). A plain successful send is `sent`, never `delivered`.

## Where each spec area lives
| Area | Files |
|---|---|
| Candidates / multi-client config | `dashboard/candidates.py`, `backend/repositories.py`, `config/client_config.py` (`clients/<id>.json`: template, provider, filters) |
| Job discovery (manual, CSV, JSON, authorized API/feed, public URL, Playwright for public pages) | `services/job_importer.py`, `job_discovery.py`, `browser_workflows.py`, `integrations/job_source_adapters.py` |
| Matching | `services/job_matcher.py` |
| Resume pipeline / format preservation / validation | `services/resume_customizer.py`, `customizers/*`, `document_processing/*` |
| AI providers (Gemini → Groq → OpenRouter) | `integrations/*_client.py`, `ai_manager.py`, `services/ai_validation.py` |
| Encrypted API-key storage | `services/secure_store.py`, `credential_service.py` (Integrations page) |
| Gmail / sending / follow-ups / replies | `integrations/gmail_client.py`, `services/gmail_sender.py`, `followup_*.py`, `imap_reply_detector.py` |
| Analytics & reports | `services/analytics.py`, `dashboard/analytics_page.py` |
| Migrations | `alembic.ini`, `database/migrations/versions/0001_initial.py` (`alembic upgrade head`) |

## Known limitations
- Resumes built from text boxes / floating shapes are reported as unsupported (write a customizer, see above).
- PDF to DOCX fidelity depends on pdf2docx; visual parity is not guaranteed for complex PDFs. Scanned PDFs are rejected.
- Page-count validation and visual previews need Microsoft Word (docx2pdf / COM) or LibreOffice, and `pypdfium2` for images.
- Gmail cannot confirm inbox delivery; see Statuses. Quota errors are reported, never bypassed.
- Access control = one shared admin password (dashboard) / API key (API). Not multi-user RBAC.
- Playwright only opens public URLs you paste; no login, CAPTCHA, LinkedIn or account automation exists by design.
- Live Gmail OAuth and live AI calls need your own credentials (connection tests are provided in Integrations).

## Verification status (please read)
The code was written in an **offline sandbox where SQLAlchemy, FastAPI, Streamlit, Plotly and pytest could not be installed**.
- **Executed & passing there (pure-Python logic):** matching, importers/filters, DOCX/PDF parsing, structure extraction, all customizers and
  registry, format-preserving edits, resume validator, AI validation, AI clients (mocked HTTP), Gmail client (mocked service), MIME/test mode,
  upload/path security, email generation, follow-up rules, reply matching, analytics + CSV/HTML/PDF exports, feed adapter, browser-workflow guards,
  visual preview (LibreOffice + pypdfium2), client config, secure store.
- **Written, syntax/import-checked, NOT executed there:** `backend/*`, `services/gmail_sender.py`, `followup_sender.py`, `imap_reply_detector.py`,
  `credential_service.py`, `notification_service.py`, every `dashboard/*` page, and the DB-level tests (`test_database.py`,
  `test_duplicate_prevention.py`, `test_reply_sync.py`).
First thing to do after installing: `python -m pytest -q`. DB tests are skipped automatically if SQLAlchemy is missing, so make sure they actually ran.

---

## Professional assessment demo (Priority 3)

### Start the application

On Windows, open Command Prompt in the project folder and run:

```cmd
venv\Scripts\activate
python -m pip install -r requirements.txt
python -m backend.database
streamlit run app.py
```

Open the local Streamlit URL printed in the terminal (normally `http://localhost:8501`). For a quick launcher, `python main.py dashboard` is also supported.

### Safe demonstration checklist

1. **Configuration:** set `EMAIL_TEST_MODE=True` and set `EMAIL_TEST_ADDRESS` to an inbox you control. Keep test mode enabled throughout the assessment demo. Do not use a recruiter's inbox as the test destination.
2. **Candidate:** add a candidate with only verified skills, experience and contact information; upload a sample resume you are authorized to use.
3. **Job:** add a sample opportunity manually or import `database/seeds/sample_jobs.csv`. Demonstrate USA, C2C, contract, title, skill and exclusion filters.
4. **Recruiter:** add a recruiter manually or extract an address from source text where the address is literally present. The application must not infer or manufacture email addresses.
5. **Outreach:** generate a draft, inspect the subject and every factual claim, edit if needed, then explicitly approve it. Use the configured test inbox for any send demonstration.
6. **History and analytics:** show the communication history, filtered metrics, monthly charts, role performance and report exports.
7. **Evidence:** capture screenshots of the Overview, filtered Opportunities, Recruiter directory, approved Outreach queue (with test mode visible), Communication history and Analytics pages. Remove personal data and secrets from screenshots.

### Priority 3 automated tests

Run the new focused regression tests:

```cmd
python -m pytest tests\test_priority3_filters.py tests\test_priority3_extraction.py tests\test_priority3_outreach.py -q
```

Then run the full suite with coverage:

```cmd
python -m pytest --cov=. -q
```

The new tests cover filter combinations, literal recruiter-email extraction, unverified email claims and test-mode recipient routing. They do not replace a live browser/UI walkthrough or a Gmail OAuth test. A passing unit test suite does not prove inbox delivery; Gmail API acceptance is not a delivery receipt.

### Demo integrity and limitations

- Use synthetic or consented candidate/recruiter data in the assessment.
- Do not automate authenticated LinkedIn scraping, bypass CAPTCHA, or collect private account data. Use authorized APIs, public sources where permitted, or user-provided exports.
- Do not claim that a message was delivered merely because Gmail accepted the API request.
- Keep human approval before every outbound message; no background or unattended auto-send is part of this demo.
- The exact JPIT-provided email template must be supplied before it can be reproduced verbatim. Until then, label the included email wording as a configurable sample template, not the official JPIT template.
