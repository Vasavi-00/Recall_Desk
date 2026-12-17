# RecallDesk — Persistent-Memory AI Customer Support Platform

> *"RecallDesk remembers what happened, understands what worked, and helps ensure customers never have to start their support journey from zero."*

RecallDesk is a production-oriented, outcome-aware AI customer support platform combining **Hindsight** persistent customer memory, **Groq** structured LLM reasoning (`openai/gpt-oss-120b`), **FastAPI**, relational persistence (**SQLite** locally / **PostgreSQL** in production), and a responsive **React + Vite** SaaS interface.

---

## Key Capabilities

1. **Customer-Isolated Persistent Memory (Hindsight)**: Each customer has an independent memory bank (`customer-sarah-lee`, `customer-alex-morgan`, and `customer-{slug}` for new accounts), derived strictly from authenticated JWT identity—never trusted from unauthenticated client input.
2. **Evidence Confidence Separation**: Strictly distinguishes:
   - `CUSTOMER CONFIRMED FAILURE` (never repeated without concrete new context)
   - `CUSTOMER CONFIRMED SUCCESS` (reusable when recurring issues appear)
   - `CUSTOMER CONFIRMED ATTEMPTED` (outcome still pending)
   - `AI SUGGESTED` (unconfirmed recommendation—never treated as an attempted or completed action)
3. **Outcome-Aware Troubleshooting & Failed-Solution Prevention**: Retrieves relevant history, blocks confirmed failed steps, asks targeted clarification questions when diagnostics are missing, and explains recommendations with evidence.
4. **Selective Hindsight Reflection**: Automatically triggers `reflect` for multi-failure or escalated cases—or on demand from the Customer Memory Panel—without incurring reflection latency on simple turns.
5. **Verified Feedback Loop**: Customers report `not_tried`, `attempted`, `failed`, `successful`, or `needs_more_help` with idempotency protection, updating both Hindsight and relational analytics.
6. **Real-Data Admin Analytics**: Computes resolution rates, repeated failures prevented, issue category hotspots, and resolution durations strictly from persisted database records (returning `"Unavailable"` rather than fabricated metrics when denominators are zero).

---

## Project Structure

```text
RecallDesk/
├── backend/
│   ├── agent.py                 # Backwards-compatible legacy CLI/module bridge
│   ├── memory.py                # Backwards-compatible Hindsight bridge (preserves customer-{slug})
│   ├── feedback.py              # Backwards-compatible feedback bridge
│   ├── config.py                # Bridge to app.core.config
│   ├── prompts.py               # Bridge to app.agents.prompts
│   ├── main.py                  # ASGI entrypoint (uvicorn main:app)
│   └── app/
│       ├── main.py              # FastAPI app factory, CORS, request IDs, error handlers
│       ├── core/                # config, structured logging, security (scrypt/JWT/rate limit), exceptions
│       ├── api/routes/          # auth, chat, feedback, conversations, customers, analytics, health
│       ├── agents/              # issue_classifier, prompts, reasoning, agent
│       ├── memory/              # memory client, retention, retrieval, reflection, models
│       ├── database/            # connection (SQLite/PostgreSQL), migrations, repositories
│       ├── schemas/             # Pydantic request/response models
│       └── services/            # auth, conversation, feedback, customer, analytics, seed
├── frontend/                    # React + Vite SaaS application
├── data/
│   └── sample_customers.json    # Demo accounts matching existing customer banks
├── docs/
│   └── ARCHITECTURE.md          # Architecture, workflow diagrams, API & hackathon deck notes
├── tests/
│   ├── test_memory_and_agent.py
│   ├── test_backend_and_e2e.py
│   └── test_live_integrations.py
├── .env.example
└── requirements.txt
```

---

## Setup & Startup (Windows PowerShell)

### 1. Environment Configuration
```powershell
cd C:\Users\vasav\Desktop\Recall-Desk\RecallDesk
Copy-Item .env.example .env
# Edit .env with your GROQ_API_KEY, HINDSIGHT_API_KEY, and JWT_SECRET_KEY
```

### 2. Backend Setup & Database Initialization
```powershell
cd C:\Users\vasav\Desktop\Recall-Desk\RecallDesk
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
SQLite migrations (`data/recalldesk.db`) and initial demo accounts (`data/sample_customers.json`) run automatically on FastAPI startup. For PostgreSQL in production, install `psycopg[binary]` and set `DATABASE_URL=postgresql://user:pass@host:5432/recalldesk` in `.env`.

### 3. Start the FastAPI Backend
```powershell
cd C:\Users\vasav\Desktop\Recall-Desk\RecallDesk\backend
..\venv\Scripts\uvicorn.exe main:app --reload --host 127.0.0.1 --port 8000
```
Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

### 4. Start the React Frontend
```powershell
cd C:\Users\vasav\Desktop\Recall-Desk\RecallDesk\frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser. Vite automatically proxies `/api/*` requests to `http://127.0.0.1:8000`.

---

## Running Automated Tests

### Deterministic Unit, Security, and End-to-End Tests
```powershell
cd C:\Users\vasav\Desktop\Recall-Desk\RecallDesk
$env:PYTHONPATH = "C:\Users\vasav\Desktop\Recall-Desk\RecallDesk\backend"
.\venv\Scripts\python.exe -m unittest tests.test_memory_and_agent tests.test_backend_and_e2e -v
```

### Optional Live Integration Tests (Real Hindsight & Groq)
```powershell
cd C:\Users\vasav\Desktop\Recall-Desk\RecallDesk
$env:PYTHONPATH = "C:\Users\vasav\Desktop\Recall-Desk\RecallDesk\backend"
$env:RUN_LIVE_TESTS = "1"
.\venv\Scripts\python.exe -m unittest tests.test_live_integrations -v
```

---

## REST API Endpoints

| Method | Endpoint | Auth | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/auth/register` | Public | Register customer account and assign isolated bank ID |
| `POST` | `/api/auth/login` | Public | Authenticate user and return signed HS256 JWT |
| `POST` | `/api/chat/message` | Customer | Send support message, retrieve memory, generate & store AI suggestion |
| `POST` | `/api/chat/feedback` | Customer | Record explicit feedback (`not_tried`, `attempted`, `failed`, `successful`, `needs_more_help`) |
| `GET` | `/api/conversations` | Auth | List conversations (scoped to customer; all for admin) with search & category filter |
| `GET` | `/api/conversations/{id}` | Auth | View conversation messages and recommendation outcomes |
| `GET` | `/api/customers/me` | Customer | View customer profile, issue history, and verified outcomes |
| `GET` | `/api/customers/me/memory` | Customer | Inspect separated memory panel (`?reflect=true` for Hindsight reflection) |
| `PATCH` | `/api/customers/me/preferences` | Customer | Update communication preferences and troubleshooting constraints |
| `DELETE` | `/api/customers/me/data` | Customer | Delete operational conversation/issue records for the authenticated customer |
| `GET` | `/api/analytics/overview` | Admin | Real-data KPIs, resolution rates, prevented failures, token usage |
| `GET` | `/api/analytics/issues` | Admin | Category breakdown, common unresolved issues, repeat customers |
| `GET` | `/api/health` | Public | Health check for database, Hindsight service, and Groq config |

---

## Demo Accounts (Seeded from `data/sample_customers.json`)

- **Customer — Sarah Lee** (`customer-sarah-lee`): `sarah.lee@example.com` / `RecallDemoUser1!`
- **Customer — Alex Morgan** (`customer-alex-morgan`): `alex.morgan@example.com` / `RecallDemoUser1!`
- **Admin — RecallDesk Admin**: `admin@recalldesk.ai` / `RecallDemoAdmin1!`
