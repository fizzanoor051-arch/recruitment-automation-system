# pytest cache directory #

This directory contains data from the pytest's cache plugin,
which provides the `--lf` and `--ff` options, as well as the `cache` fixture.

**Do not** commit this to version control.

See [the docs](https://docs.pytest.org/en/stable/how-to/cache.html) for more information.


## Windows setup (quick)
```
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then edit .env (keep EMAIL_TEST_MODE=true)
python main.py init-db
streamlit run app.py          # dashboard
python main.py check-config   # CLI: validate configuration
python main.py test           # pytest with coverage
```
Gmail OAuth: put `credentials.json` (Desktop app OAuth client) in the project folder, then Integrations → Connect Gmail.
Backup: copy `data/recruitment.db`, `storage/` and `.env` (never commit them).

## Job-source policy

Import permitted CSV/JSON exports or connect an officially authorized JSON job feed. Automated LinkedIn login/session scraping is not supported; the source adapter blocks LinkedIn domains. Never place API keys or passwords in CSV files or source URLs.

## CLI
`python main.py candidates | import-jobs FILE | filter | drafts | batch-drafts [--min-score 40] [--create] | sync [DAYS] | followups | analytics`.
The CLI calls the same services as the dashboard. Batch draft preparation uses only manually approved jobs and active candidates with an explicit recruiter email. It defaults to preview; pass `--create` to save unapproved drafts. Sending is deliberately dashboard-only (explicit confirmation).

## Metric definitions
Reply rate = unique replied real initial outreach / real initial emails sent (test sends excluded).
Conversion rate = contacted opportunities with a verified reply / contacted opportunities.
