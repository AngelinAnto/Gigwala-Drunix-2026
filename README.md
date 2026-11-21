# GigWala — DRUNIX Hackathon PoC
### CHL-7007 · Citi × India Blockchain Forum · 5 Stars Team

> **GigWala** converts gig-worker earnings and financial activity into verifiable, structured credit evidence — anchored on the **DRUNIX (Hyperledger Fabric)** blockchain — so banks and NBFCs can make fair, informed lending decisions.

---

## ⚠️ Platform Notice

GigWala is a **credit-assessment and repayment-management platform**. It is **NOT** a lender, bank, NBFC, UPI application, or payment processor. All lending decisions are made exclusively by participating banks and NBFCs.

---

## 🚀 Quick Start

### Prerequisites
- Python 3.11+
- Node.js 22+
- The GigWala engine venv (see below)

### 1. Start the backend

```powershell
cd gigwala\backend
# Using the engine venv (which has all dependencies)
& "d:\SEM3\DRUNIX\progress 21Nov new\progress 21Nov new\engine\.venv\Scripts\python.exe" app/server.py
```

Backend starts at **http://localhost:8000**

### 2. Start the frontend (dev mode)

```powershell
cd gigwala\frontend
# Node 22 required (Vite 7)
& "C:\Users\Angelin Anto\AppData\Local\nvm\v22.19.0\node.exe" node_modules/vite/bin/vite.js
```

Frontend starts at **http://localhost:5173** (proxies `/api` to backend)

### 3. Or serve the production build

```powershell
# Already built — dist/ is ready
cd gigwala\frontend
& "C:\Users\Angelin Anto\AppData\Local\nvm\v22.19.0\node.exe" node_modules/vite/bin/vite.js preview
```

---

## 🎭 Demo Credentials

| Persona | Email | Password | Scenario |
|---|---|---|---|
| **Selvi R** (Worker) | `selvi@gigwala.demo` | `Worker123!` | Strong — GAI 82.5, C2 Adequate, E1, active loan with 3 paid instalments |
| **Karthik M** (Worker) | `karthik@gigwala.demo` | `Worker123!` | Incomplete — C5 Not Serviceable, E4, manual review required |
| **Rajesh Kumar** (Worker) | `rajesh@gigwala.demo` | `Worker123!` | Overdue — C3 Tight, instalment #2 overdue, revision pending |
| **Citi Lender** | `citi.lender@gigwala.demo` | `Lender123!` | Bank/NBFC lender with approve/reject authority |
| **Platform Admin** | `admin@gigwala.demo` | `Admin123!` | Full admin — stats, DRUNIX explorer, audit logs |

Or click **"Try the Live Demo"** on the home page to log in with one click.

---

## 🏗️ Architecture

```
gigwala/
├── backend/
│   ├── app/
│   │   ├── core/
│   │   │   ├── database.py      SQLite WAL (15 tables, indexes)
│   │   │   └── security.py      PBKDF2 password hash + custom JWT
│   │   ├── drunix/
│   │   │   └── adapter.py       DRUNIX simulation + chaincode validation
│   │   ├── services/
│   │   │   ├── assessment_service.py  Engine integration (63 features)
│   │   │   ├── document_service.py    Upload + reconciliation
│   │   │   └── loan_service.py        Full loan lifecycle + revision
│   │   └── server.py            Tornado REST API
│   ├── engine/                  GigWala Engine (preserved from original)
│   ├── tests/
│   │   └── test_api.py          4 backend integration tests
│   ├── seed_demo.py             Seeds 5 demo personas
│   └── gigwala.db               Pre-seeded SQLite database
└── frontend/
    ├── src/
    │   ├── pages/               12 pages (Worker, Lender, Admin, Home)
    │   ├── components/          Navbar, Badges, PillarBar, ProtectedRoute
    │   ├── context/             AuthContext (JWT + demo switcher)
    │   └── services/            Typed API client
    └── dist/                    Production build (ready to serve)
```

### DRUNIX Integration

Every GigWala assessment is:
1. Scored by the engine (63 features, 4 pillars)
2. SHA-256 hashed into a **feature digest**
3. Submitted as a **chaincode transaction** to `AssessmentRegistry.go`
4. Stored as an immutable block with `prev_block_hash` linkage
5. Verifiable via the DRUNIX Explorer (admin panel)

No PII is stored on-chain. The digest prevents post-hoc score manipulation.

---

## 📊 Assessment Engine

### Four Pillars

| Pillar | Weight |
|---|---|
| Earnings Capacity | 30% |
| Income Regularity | 25% |
| Stability / Concentration | 15% |
| Commitment Capacity | 30% |

### Affordability Bands

| Band | Meaning |
|---|---|
| C1_STRONG | Comfortably serviceable |
| C2_ADEQUATE | Serviceable with margin |
| C3_TIGHT | Tight but feasible |
| C4_STRETCHED | High risk |
| C5_NOT_SERVICEABLE | Not recommended |

### Evidence Grades

| Grade | Meaning |
|---|---|
| E1 | Strong multi-source verified evidence |
| E2 | Good evidence, minor gaps |
| E3 | Partial evidence |
| E4 | Weak evidence, manual review required |

> **Important:** The GAI is derived from synthetic training data for this hackathon PoC. It has not been validated against real repayment outcomes and must not be used as a sole lending criterion.

---

## 🧪 Tests

```powershell
# Backend API tests (4 tests)
cd gigwala\backend
python -m pytest tests/test_api.py -v

# Engine tests (192 tests)
cd gigwala\backend\engine
python -m pytest -v

# Engine verify script (19 checks)
python scripts/verify_engine.py
```

**Expected:** 196 passed, 5 skipped

---

## 🔐 Compliance

- **DPDP Act, 2023** — Worker consent required before document processing and lender sharing
- **Role-based access** — Workers, Lenders, and Admins have strictly scoped permissions
- **Audit trail** — All significant actions logged to `audit_logs` table
- **No PII on-chain** — Only anonymised worker hash stored in DRUNIX blocks

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite 7, Tailwind CSS 4, TypeScript, react-router-dom v7 |
| Backend | Python 3.13, Tornado 6.5, SQLite (WAL mode) |
| Engine | GigWala Engine (Python, pandas, scikit-learn) |
| Blockchain | DRUNIX / Hyperledger Fabric (simulated for PoC) |
| Reports | ReportLab PDF generation |
| Auth | PBKDF2-SHA256 + custom JWT |

---

## 📄 License

Built for the DRUNIX Hackathon (CHL-7007). Assessment engine adapted from the original GigWala project.
