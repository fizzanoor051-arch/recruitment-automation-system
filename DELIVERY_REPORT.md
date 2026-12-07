# Delivery report (session 2)

## What was and was NOT verified
The sandbox has no internet, so Streamlit, SQLAlchemy and pytest could not be installed.
- EXECUTED and passing (stand-in runner, pandas only): tests/test_analytics_extra.py (8), tests/test_followup_skip.py (2).
- COMPILE-CHECKED ONLY (never run): dashboard/overview.py, dashboard/analytics_page.py, dashboard/followups.py,
  services/overview_data.py (SQL queries), backend/repositories.py additions, app.py, dashboard/common.py.
- NOT RUN: `python -m pytest --cov=. -q` and `streamlit run app.py`. Please run both and send me any traceback.

## Files modified (copy these over your project, same relative paths)
- app.py: sidebar radio now has key="nav" and honours a pending page switch, so buttons can open other pages.
- dashboard/common.py: added NAV_PAGES, goto(), nav_button().
- dashboard/overview.py: rebuilt. 14 KPI cards from DB queries, pipeline funnel (Plotly), Needs attention panel with Open buttons,
  recent activity (date/candidate/recruiter/job/status), integration health (database, Gmail, AI, document conversion),
  buttons: Add Candidate/Job/Recruiter, Review Drafts, Review Follow-ups, Sync Replies (read-only), Refresh.
- dashboard/analytics_page.py: rebuilt. Filters: dates, candidate, role, company, recruiter, employment type, contract type, source,
  status, test/live (default Live only) + Clear filters. Charts: monthly trend, reply rate daily/weekly/monthly, funnel, status
  distribution, qualification, role, source, candidate, follow-up performance, response-time histogram. Tables. Exports: CSV, Excel, HTML, PDF.
- dashboard/followups.py: rebuilt. Tabs Due now / Upcoming / Drafts / Approved / Sent / Skipped / Failed; Generate, Preview thread,
  Edit, Approve, Send TEST follow-up (forced test mode), Send approved, Skip (reason required), History, Discard.
  Reply Management: Connect Gmail, Sync (Gmail API / IMAP read-only), status filter, Open Gmail thread, Mark replied / closed /
  unsubscribed (audited), message preview, history.
- services/analytics.py: jobs frame gained source/status/employment_type/contract_type; messages frame gained approved.
- services/followup_rules.py: a skipped follow-up makes the record ineligible.
- backend/repositories.py: skip_followup, manual_mark_replied, discard_message, outreach_history (no schema change).

## New files
services/overview_data.py, services/analytics_extra.py, tests/test_analytics_extra.py, tests/test_followup_skip.py

## Database migrations
None. New status strings ("discarded") reuse existing String columns. Audit/resume-version tables are still TODO.

## Known assumptions to check when you run it
- Overview funnel "Filtered" = jobs whose status is not "new"; "Qualified" = status "qualified" or "approved". If your
  Opportunities page uses other status words the counts will look off.
- Rate formulas: reply rate = replied real initial sends / real initial sends (test sends excluded).

## NOT done yet (still missing from the master prompt)
Candidates (target roles manager, profile view with history), Job Opportunities (filter engine wired to Settings, View Filter Reasons,
Approve/Reject, export), Recruiters (edit, history, preview-extraction flow), Resume Studio (compare / accept-reject changes /
approve version), AI Customization layout (match breakdown, evidence), Email Outreach (Check Claims, Send Test button flow, preview with
CC/BCC), CC/BCC/signature/send-delay enforcement in the sender, resume-version & audit tables, DOCX "could not open" fix,
and a real Streamlit end-to-end run.
