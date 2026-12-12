# AI Agent Hub for Odoo

AI assistants that work on your Odoo data from Discuss, with the asking user's own access rights, and a
confirmation card before every generic write. Each Odoo series is a branch (`19.0`, and `17.0` — this
one); modules sit at the root of the branch.

| Module | What it adds | Depends on |
|---|---|---|
| `aih_agent` | Providers (OpenAI-compatible, Anthropic), agents, chat engine, tool executor, confirmation cards, knowledge base, web search, usage log | `mail`, `web` |
| `aih_agent_sale` | Sales tools: customers, products, quotations; confirm / cancel / send orders; invoices of an order | `sale_management` |
| `aih_agent_account` | Accounting tools: post / send / reverse invoices; register / post payments (Odoo 17 has no "in process" or "rejected" payment state: `validate_payment` / `reject_payment` explain what to do instead) | `account`, `account_payment` |
| `aih_agent_purchase` | Purchase tools: RFQs; confirm / cancel purchase orders; vendor bills | `purchase` |
| `aih_agent_stock` | Inventory tools: confirm / reserve / validate / cancel transfers | `stock` |

Python: `markdown` is required. `pdfplumber`, `openpyxl`, `python-docx` and `pytesseract` (OCR) are used
when installed.

Store pages: <https://apps.odoo.com/apps/modules/17.0/aih_agent> · Live demo: <https://odoo17.innovasol.tech>

## Community and Enterprise

Names are prefixed `aih` on purpose: Odoo 19 Enterprise ships its own `ai_*` modules (including
`ai_account`) and its `ai` module adds `discuss.channel.ai_agent_id` and the `ai_chat` channel type.
This suite uses `aih_agent_id` and `aih_chat` instead, on every branch, so both can be installed side by
side.

## Upgrading from the old `ai_*` names

Databases that ran the earlier `ai_agent` / `ai_sale` / `ai_account` / `ai_purchase` / `ai_stock` modules
can be migrated in place, keeping providers (and their API keys), agents, chats and the audit log:

1. Back up the database.
2. Remove the old `ai_*` folders from the addons path and add the `aih_*` ones.
3. `psql -v ON_ERROR_STOP=1 -d <db> -f scripts/migrate_ai_to_aih.sql`
4. `odoo -d <db> -u aih_agent[,aih_agent_sale,...] --stop-after-init` (the modules that were installed), then restart.

The script stops if `ai_account` in that database is Odoo's own Enterprise module, and running it twice is harmless.

## Tests

```bash
odoo-bin --addons-path=<odoo>/addons,<this repo> -d <test db> \
  -i aih_agent,aih_agent_sale,aih_agent_account,aih_agent_purchase,aih_agent_stock \
  --test-enable --stop-after-init \
  --test-tags=/aih_agent,/aih_agent_sale,/aih_agent_account,/aih_agent_purchase,/aih_agent_stock
```

Keep a single copy of each module on the addons path: when two folders share a module name, Odoo silently
loads the first one.

License: LGPL-3. Author: RobertHoang — <https://innovasol.tech>
