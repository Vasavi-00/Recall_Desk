# RecallDesk Architecture & Hackathon Presentation Guide

## 1. System Architecture

```mermaid
flowchart LR
    UI["React + Vite SaaS Frontend"] -->|HTTPS / Bearer JWT| API["FastAPI Backend"]
    API --> Auth["Auth & Rate Limiter (scrypt + HS256 JWT)"]
    API --> Conv["Conversation & Feedback Services"]
    Conv --> Agent["SupportAgent (Classifier + Reasoner + Prompts)"]
    Agent --> Groq["Groq LLM (openai/gpt-oss-120b)"]
    Agent --> MemRet["Hindsight Retrieval & Reflection"]
    Conv --> Retention["Hindsight Retention (Evidence-Tagged)"]
    MemRet --> Hindsight["Hindsight Persistent Memory Banks"]
    Retention --> Hindsight
    Conv --> DB["Relational DB (SQLite / PostgreSQL)"]
    API --> Analytics["Admin Analytics Service"]
    Analytics --> DB
```

### Data Responsibility Split
- **Relational Database (SQLite / PostgreSQL)**: Users, customer profiles (`bank_id` mapping), conversations, messages, issues, recommendations, feedback events, verified outcomes, and audit logs. Powers deterministic ownership checks and accurate business intelligence.
- **Hindsight Memory Layer**: Customer-isolated semantic memory banks (`customer-sarah-lee`, `customer-alex-morgan`, `customer-{slug}`) storing categorized interactions, confirmed outcomes, observations, and synthesized reflections across sessions.

---

## 2. End-to-End Troubleshooting Workflow

```mermaid
flowchart TD
    A["Customer Message"] --> B["JWT Authentication & Customer Bank Lookup"]
    B --> C["Retrieve Relevant Memories (Hindsight recall)"]
    C --> D["Separate Confirmed Failures / Successes / Attempts vs AI Suggestions"]
    D --> E{"Multiple Failures or Escalation?"}
    E -- Yes --> F["Run Hindsight Reflection"]
    E -- No --> G["Skip Reflection (Low Latency)"]
    F --> H["Build Hardened Prompt (Block Failed Steps)"]
    G --> H
    H --> I["Groq Structured JSON Response"]
    I --> J["Store as Unconfirmed AI Suggestion"]
    J --> K["Customer Attempts Step & Submits Explicit Feedback"]
    K --> L["Persist Verified Outcome in Hindsight + DB & Update Analytics"]
```

---

## 3. Problem vs. Solution Comparison

| Dimension | Generic Support Chatbot | RecallDesk |
| --- | --- | --- |
| Cross-session memory | Forgets past chats when session closes | Persistent customer-isolated Hindsight banks |
| Failed steps | Repeatedly suggests password reset / cache clear | Blocks customer-confirmed failed steps |
| Evidence trust | Treats all prior text equally | Strictly separates AI suggestions from verified outcomes |
| Feedback learning | Unstructured thumbs up/down | Actionable 5-state verification tied to specific recommendations |
| Analytics | Vanity message counts | Verified resolution rates & repeated failures prevented |

---

## 4. Hackathon Demonstration Scenario (Sarah Lee)

1. Sign in as **Sarah Lee** (`sarah.lee@example.com` / `RecallDemoUser1!`).
2. Start a conversation: *"I am unable to log into my account."*
3. RecallDesk suggests an initial troubleshooting step (recorded as unconfirmed `ai_suggested`).
4. Click **"I tried it and it failed"** with statement *"I reset my password, but I still cannot log in."*
5. Inspect the **Customer Memory** panel: the password reset now appears under **Confirmed Failed Solutions**, separate from unconfirmed suggestions.
6. Click **New Conversation** and ask: *"I still cannot log into my account today. What should I try next?"*
7. RecallDesk surfaces the blocked failed solution, avoids repeating password reset, and recommends a targeted next step (e.g., checking exact login error / 2FA status).
8. Confirm **"It worked successfully"**, then sign in as **RecallDesk Admin** (`admin@recalldesk.ai`) to show live **Issue Resolution Rate** and **Repeated Failures Prevented**.

---

## 5. Limitations & Future Scope

- **Rate limiting**: Currently uses an in-memory sliding-window limiter suitable for single-instance deployments; multi-worker production clusters should back rate limits with Redis.
- **Data deletion scope**: `DELETE /api/customers/me/data` deletes relational operational history and resets profile preferences; Hindsight bank deletion/purging should be wired to `Hindsight.delete_bank` / memory deletion endpoints if full GDPR right-to-erasure across external memory banks is required.
- **Domain extensions**: `IssueClassifier` is keyword-extensible; adding domain-specific playbooks (e-commerce refunds, fintech KYC, SaaS billing webhooks) requires only registering category keywords and optional tool integrations.
