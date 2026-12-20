# Synthetic Phase 1 fixtures

All names, identifiers, and email addresses in these files are fictional. Use the seeded DinD demo accounts and the SH-001 sample store.

| Fixture | Expected result |
| --- | --- |
| `mail/01-utf8-new.eml` | Creates a ticket for SH-001 with external reference DF820001 |
| `mail/02-reply.eml` | Appends a public reply to the first ticket |
| `mail/03-recall.eml` | Records a recall on the same ticket |
| `mail/04-unresolved.eml` | Enters the manual review queue |
| `mail/05-df-followup.eml` | Uses the existing DF reference |
| `mail/06-gbk-base64.eml` | Decodes GBK bytes with a GB2312 declaration |
| `mail/07-undeclared-body.eml` | Decodes a body without a declared charset |
| `legacy/bulk-tickets.xlsx` | Validates two rows in the bulk Excel ticket workflow |
| `legacy/tickets-2026-01.csv` | Imports three mapped tickets for January 2026 and flags one missing store |
| `legacy/assets.json` | Imports three assets, including one legacy status marked for review |
| `legacy/stock-2026-01.csv` | Imports an approved historical stock record after its linked ticket and asset |
| `legacy/repairs-2026-01.csv` | Imports a completed historical repair after its linked asset |

Upload the mail files from **邮件 → 导入邮件原文** in filename order. Upload the Excel file in **批量建单**. In **历史导入**, choose the corresponding object type. For the ticket CSV use January 2026, or January 15 for a one-day batch. The import report shows skipped, invalid, and committed rows.
