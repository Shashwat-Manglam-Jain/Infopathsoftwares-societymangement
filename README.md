# InfoSociety — Society Banking Software

> Cloud-hosted banking SaaS for cooperative societies | By **InfopathSolutions** — *To innovate your business process*

![Python](https://img.shields.io/badge/Python-3.12-blue)
![Django](https://img.shields.io/badge/Django-5.1-green)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-blue)
![Tests](https://img.shields.io/badge/Tests-400_passing-brightgreen)
![i18n](https://img.shields.io/badge/i18n-EN_|_HI_|_MR-orange)
![License](https://img.shields.io/badge/License-Proprietary-red)

---

## Overview

InfoSociety is a multi-tenant banking platform purpose-built for **credit cooperative societies**, **multistate cooperatives**, **nidhi companies**, and **thrift societies** in India. Each society signs up via a self-service portal, gets its own isolated database schema, and is operational within minutes.

Societies pay a monthly subscription. All hosting, updates, backups, and security are managed centrally on AWS.

---

## Features

### Core Banking
- **Member Management** — KYC (Aadhaar/PAN with duplicate validation), nominees, photos, documents. 10-digit mobile validation. Category flags for senior citizen, widow, ex-military, employee, director (auto interest bonus). Member exit tracking. Excel import/export.
- **Share Capital** — Purchase, transfer, surrender. Auto certificate numbers. Dividend calculation.
- **Savings Accounts** — Personal, joint, and society ownership types. Joint account holder management. Automatic daily interest accrual (calculated and posted during Day End). Passbook printing. Security deposit accounts. All transactions via accounting vouchers.
- **Loan Management** — Mortgage and non-mortgage types. SBI Reducing Balance EMI formula. Guarantor validation. Director recommendation workflow. Standing instructions. NPA classification with RBI sub-categories (Sub-Standard, Doubtful 1-3) and provision calculation.
- **Fixed Deposits** — Slab-based interest by tenure. Quarterly/half-yearly/yearly/cumulative compounding. Auto-renewal, premature closure with penalty. TDS tracking. Senior citizen bonus rates.
- **Recurring Deposits** — Monthly installment tracking. Default penalty. Maturity calculation.

### Agent / Pigmmy Collection
- **Field Agents** — Register agents who collect deposits door-to-door.
- **Pigmmy Accounts** — Daily/weekly/monthly micro-deposit accounts linked to members.
- **Daily Collections** — Record agent collections with matching. Auto-post to member savings. Commission calculation with TDS.

### Accounting & Day Operations
- **Double-Entry Bookkeeping** — Every transaction auto-generates balanced journal entries. Manual voucher entry (receipt/payment/journal/contra) with Cash/Transfer/Cheque/UPI payment modes, cheque detail tracking, predefined descriptions, GL head Find dialog with group tabs (Expenditure/Income/Liabilities/Assets), GL code badges, and inline New Member/Loan/Deposit creation links. Chart of accounts with 279 account heads aligned with legacy Sawitribai head master (GL codes: S=Asset, L=Liability, I=Income, E=Expenditure).
- **Day Book** — Credit/Debit side separation tabs with filtered totals, voucher count summary, GL code badges, and head-level drill-down filter chips.
- **Day Operations Workflow** — Begin Day → Transactions → Day End (automatic interest accrual, overdue marking, NPA classification, cashbook posting) → Month End → Year End. Interest is calculated and posted automatically during Day End — no manual steps required.
- **Day Controls** — All financial views blocked when working day is closed (`day_open_required` decorator).
- **Rollback** — Day End can be rolled back before opening a new day.

### Reports & Compliance
- **35+ reports**: Trial Balance, Balance Sheet, P&L, Day Book, Cash Book, Personal Ledger, Deposit Reports, Loan Reports, Balance Reports, Pigmmy Reports, Enquiry, NPA Report, Fixed Asset Register, Agent Reconciliation, Subsidiary Ledger.
- **Current Balance Reports (Jotting)** — GL-code-based balance list with account details.
- **Customer-Based Reports** — Head-wise account list filtered by date range.
- **Reprint / Backdated Reports** — View past-dated transactions for any GL head.
- **General Ledger** — Detail and Short views with GL code lookup and Find dialog with 4-group filter (Asset/Liability/Income/Expense).
- **Enquiry** — All accounts, opening/closing register, shareholder details, cheque lookup, per-loan guarantor lookup.
- **Regional Language Support** — Marathi head names displayed alongside English in Trial Balance, Balance Sheet, and P&L reports.
- **CSV export** on every report via `?format=csv`.
- **Background Export** — All data exports run as background tasks with progress notifications, download when ready.
- **Notice printing**: Balance confirmation, FD maturity, dividend certificates.
- **Ready Reckoner**: Interest, EMI, and deposit calculators.
- Branch-wise and consolidated views.

### Data Import / Export
- **Full SQL Server Backup Import** — Upload a legacy Microsoft SQL Server `.bak` backup file via the UI. The system automatically starts a temporary Docker SQL Server container, restores the database, imports all data into PostgreSQL, then stops and removes the container to free resources. Imports 13 data types: branches, GL heads (with account_group, report_position, parent hierarchy), interest master, members (with KYC fields), shares, savings, FDs, RDs, loans (with guarantors), agents, pigmy accounts, transactions, cashbook, users, and balance sheet opening balances.
- **Background Processing** — Imports run in a background thread with real-time progress polling (13-step checklist with percentage, elapsed time, skeleton animations). A global banner shows progress on every page so users can navigate freely during import. `beforeunload` warning prevents accidental tab closure.
- **Account Number Continuity** — New accounts created after import automatically continue from the last imported number (e.g., if last savings was `00600668`, next is `00600669`). Format: `AccountCode(3) + Sequential(5)`.
- **GL Head Mapping** — Each imported account is linked to its correct GL head via `ACCOUNT_CODE` from the legacy data, not a single default head.
- **Full Data Export** — Export all society data as a single multi-sheet Excel workbook (14 sheets). Background task with download notification.
- **Financial Reports Export** — One-click export of Trial Balance, P&L, Balance Sheet, and all account lists as a multi-sheet Excel file.
- **Account Master** — Unified view of all accounts across modules (Savings, FD, RD, Loan, Pigmmy, Shares, Agent) in a single searchable page.

### Platform
- **Self-Service Signup** — 90-day free trial. Auto-provisioned schema, branches, chart of accounts.
- **Dashboard** — Setup wizard, quick actions, KPI cards, alerts, today's summary, recent transactions.
- **Multi-Branch** — Head office + unlimited sub-branches. Branch-level access control.
- **Dark / Light Theme** — User-toggleable, persisted in localStorage.
- **i18n** — English, Hindi (हिंदी), Marathi (मराठी). Language switcher in topbar.
- **Responsive UI** — Mobile-first design with Tailwind CSS, overflow-safe tables, responsive grids. Glass-effect topbar, clickable table rows, section workflow tabs.
- **Administration** — Standard Setup (share rate, penal interest, GL codes), Setup Master (deduction codes/amounts), Description Master (transaction descriptions), Quick Edit Mobile, Unified Change Account Status (savings/loan/FD/RD).
- **Cash Book** — Credit/Debit side separation tabs.
- **Audit Trail** — Immutable log of every create/update/delete with old/new values, user, IP.
- **REST API** — JWT-authenticated DRF endpoints for mobile app.
- **SMS/Email Notifications** — Transaction alerts, EMI reminders, FD maturity. Celery-powered async delivery.

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Django 5.1, Django REST Framework, Celery + Redis |
| Frontend | Django Templates, Tailwind CSS (CDN), HTMX, Alpine.js, Chart.js |
| Database | PostgreSQL 16 with django-tenants (schema-based multi-tenancy) |
| Fonts | Inter (body) + JetBrains Mono (monospace) via Google Fonts |
| Auth | Django auth + django-allauth + SimpleJWT (API) |
| i18n | Django i18n — English, Hindi, Marathi |
| Money | Python `Decimal` + PostgreSQL `NUMERIC(15,2)` — never `float` |
| Currency | Indian format: ₹1,23,456.00. Short: ₹1.2L, ₹45K, ₹3.5Cr |

---

## Django Apps (17)

| App | Schema | Purpose |
|-----|--------|---------|
| `tenants` | Shared | Society registry, domains, subscriptions |
| `core` | Tenant | Utilities, setup configuration, description master, joint account holders |
| `accounts` | Tenant | User auth, roles (Admin/Manager/Cashier/Accountant/Auditor) |
| `branches` | Tenant | Branch management, middleware, access control |
| `members` | Tenant | Member CRUD, KYC, categories, import/export |
| `shares` | Tenant | Share capital, certificates, dividends |
| `savings` | Tenant | Savings/current accounts, transactions, passbook |
| `loans` | Tenant | Loan products, accounts, EMI, guarantors |
| `deposits` | Tenant | Fixed deposits, recurring deposits |
| `agents` | Tenant | Pigmmy agents, accounts, daily collections, commissions |
| `accounting` | Tenant | Chart of accounts, journal entries, vouchers, interest master, account master |
| `dayend` | Tenant | Working day, day-end (auto interest), month-end, year-end processing |
| `reports` | Tenant | 35+ report views with CSV export |
| `audit` | Tenant | Immutable audit trail |
| `notifications` | Tenant | SMS/email templates and delivery |
| `dashboard` | Tenant | KPIs, setup wizard, quick actions |
| `api` | Tenant | DRF REST API with JWT auth |

---

## Project Structure

```
society_software/
├── config/                     # Settings, URLs, WSGI, Celery
│   ├── settings/               #   base.py, development.py, production.py, testing.py
│   ├── urls.py                 #   Tenant URL config (17 app includes)
│   ├── urls_public.py          #   Public schema (landing, signup)
│   └── celery.py
├── apps/                       # 17 Django apps (see table above)
├── templates/                  # 131 templates
│   ├── base.html               #   Main layout (sidebar + topbar + content)
│   ├── includes/               #   sidebar, topbar, navbar, branch_switcher
│   ├── components/             #   modal, table, pagination, alerts
│   └── <app>/                  #   Per-app templates
├── locale/                     # i18n translations
│   ├── hi/LC_MESSAGES/         #   Hindi
│   └── mr/LC_MESSAGES/         #   Marathi
├── static/img/
│   ├── logo.png                #   InfopathSolutions logo
│   └── favicon.png             #   Browser tab icon
├── tests/                      # 400 tests across 15 modules
└── infrastructure/             # Nginx, Gunicorn, Celery, backup, deploy
```

---

## Quick Start

### Prerequisites

- Python 3.12+
- PostgreSQL 16+
- Redis 7+ (for Celery)

### Setup

```bash
git clone <repo-url>
cd society_software

python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

createdb society_software
cp .env.example .env            # Set DB_NAME, DB_USER, DB_PASSWORD, SECRET_KEY

python manage.py migrate_schemas --shared
python manage.py migrate_schemas --tenant
python manage.py create_demo_tenant

python manage.py runserver
# Open http://demo.localhost:8000 — Login: admin / admin123
```

### Load Test Data

```bash
python manage.py tenant_command load_mock_data --schema=demo
```

---

## Data Import from Legacy Software

InfoSociety can import data from legacy Microsoft SQL Server-based cooperative society software. The import handles everything automatically via the web UI.

### Prerequisites

- **Docker** or **Podman** installed and running (for temporary SQL Server container)
- SQL Server Docker image: `mcr.microsoft.com/mssql/server:2022-latest` (auto-pulled if not present)
- At least 2 GB RAM available for the SQL Server container

### How It Works

```
Upload .bak file → Start Docker SQL Server → Restore DB → Import to PostgreSQL → Stop Docker
```

1. Navigate to **Core → Data Import** in the sidebar
2. Upload the legacy `.bak` backup file (supports any file, blocks `.zip`/`.rar`/`.xls`)
3. The system automatically:
   - Starts a temporary Docker SQL Server container on a free port
   - Copies the `.bak` file into the container
   - Restores the database inside SQL Server
   - Imports all 13 data types into PostgreSQL
   - Stops and removes the Docker container
   - Cleans up the uploaded file

### What Gets Imported

| Step | Legacy Table | Django Model | Key Data |
|------|-------------|--------------|----------|
| 1 | BRANCH_MASTER | Branch | Branch codes, names |
| 2 | HEAD_MASTER | ChartOfAccounts | 216 GL heads with parent hierarchy, account groups, related types |
| 3 | INTEREST_MASTER + SCHEME_MASTER | InterestMaster | Interest rates, tenure slabs |
| 4 | CUSTOMER_MASTER | Member | Names, KYC (Aadhaar, PAN), address, phone, DOB, join date, status |
| 5 | ACCOUNT_MASTER (Shares) | ShareHolding | Share count, face value, certificate numbers |
| 6 | ACCOUNT_MASTER (SB) | SavingsAccount | Account numbers, balances, GL head per account |
| 7 | DEPOSIT_MASTER | FixedDeposit / RecurringDeposit | FD/RD with tenure, interest, maturity, GL head per deposit |
| 8 | LOAN_MASTER | LoanAccount + LoanGuarantor | Loan details, guarantors, GL head per loan type |
| 9 | AGENT_CLIENT_MASTER | Agent + PigmmyAccount | Agents, pigmy accounts with opening/maturity dates |
| 10 | Ledger_MASTER | AccountTransaction | Savings transaction history |
| 11 | CBook{YYMM} | JournalEntry + JournalLine | Cashbook entries |
| 12 | User_Master | CustomUser | User accounts |
| 13 | BSheet{YYMM} | ChartOfAccounts | Opening balances |

### Account Number Continuity

New accounts created after import continue from the last imported number:

| Account Type | Imported Format | Example Next Number |
|-------------|----------------|-------------------|
| Savings | `00600668` | `00600669` |
| Fixed Deposit | `07500020` | `07500021` |
| Loan | `06300251` | `06300252` |
| Pigmy | `03402258` | `03402259` |
| Member | `4519` | `4520` |

Format: `AccountCode(3) + Sequential(5)` = 8 digits.

### GL Head Hierarchy

Imported heads are organized into a 4-root tree based on GL code prefix:

| Prefix | Account Group | Report Position | Root |
|--------|-------------|-----------------|------|
| `S` | Asset | Balance Sheet | S001 ASSETS |
| `L` | Liability | Balance Sheet | L001 LIABILITIES |
| `I` | Income | Profit & Loss | I001 INCOME |
| `E` | Expense | Profit & Loss | E001 EXPENDITURE |

---

## Multi-Tenancy

Each society gets its own PostgreSQL schema via [django-tenants](https://github.com/django-tenants/django-tenants).

```
PostgreSQL Database
├── public schema         → societies, domains, subscriptions (shared)
├── demo schema           → members, accounts, loans, ... (isolated)
├── society_abc schema    → members, accounts, loans, ... (isolated)
└── ...
```

- Societies access the app via subdomains: `abc.infosociety.in`
- Data is fully isolated between tenants
- Public schema serves the landing page and signup flow

---

## Running Tests

```bash
# Full suite (400 tests)
python manage.py test tests/ --settings=config.settings.testing

# With parallel (faster)
python manage.py test tests/ --settings=config.settings.testing --parallel

# Single module
python manage.py test tests.test_savings --settings=config.settings.testing

# With coverage
pip install coverage
coverage run manage.py test tests/ --settings=config.settings.testing
coverage report -m
```

---

## Internationalization (i18n)

Supported languages: **English**, **Hindi (हिंदी)**, **Marathi (मराठी)**.

Users can switch languages from the topbar. Translation files are in `locale/{hi,mr}/LC_MESSAGES/`.

To add or update translations:
```bash
# Edit .po files in locale/<lang>/LC_MESSAGES/django.po
python manage.py compilemessages    # Requires GNU gettext
```

---

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `SECRET_KEY` | Django secret key | `django-insecure-...` |
| `DEBUG` | Debug mode | `False` |
| `ALLOWED_HOSTS` | Comma-separated hosts | `localhost,127.0.0.1` |
| `DB_NAME` | PostgreSQL database | `society_software` |
| `DB_USER` | PostgreSQL user | `society_user` |
| `DB_PASSWORD` | PostgreSQL password | `society_pass` |
| `DB_HOST` / `DB_PORT` | Database connection | `localhost:5432` |
| `REDIS_URL` | Redis URL (Celery) | `redis://localhost:6379/0` |
| `AWS_ACCESS_KEY_ID` | AWS key (S3 backups) | — |
| `AWS_SECRET_ACCESS_KEY` | AWS secret | — |
| `AWS_STORAGE_BUCKET_NAME` | S3 bucket | — |
| `EMAIL_HOST` / `EMAIL_HOST_USER` | SMTP config | — |
| `SMS_API_KEY` | SMS provider API key | — |
| `DATA_UPLOAD_MAX_MEMORY_SIZE` | Max upload size | `2147483648` (2 GB) |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | Payment gateway | — |

---

## AWS Hosting — Budget Path

| Stage | Societies | Setup | Cost/mo |
|-------|-----------|-------|---------|
| **1** | 0–20 | Single EC2 t4g.small + Cloudflare | ~₹1,200 |
| **2** | 20–100 | EC2 t4g.medium + RDS db.t4g.micro | ~₹4,500 |
| **3** | 100+ | ECS Fargate + RDS Multi-AZ + ElastiCache | ~₹15,000+ |

Stage 1 handles ~2,000 transactions/day. Backups via `pg_dump` to S3 every 6 hours.

---

## Code Standards

- All money: `DecimalField(max_digits=15, decimal_places=2)` — never `FloatField`
- All calculations: Python `Decimal` — never `float`
- Financial transactions are never updated/deleted — create reversals
- Every financial operation creates balanced double-entry journals
- Every model change is logged in the audit trail

---

## License

Proprietary. Copyright 2026 InfopathSolutions. All rights reserved.
