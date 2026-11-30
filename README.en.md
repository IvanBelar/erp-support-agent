# erp-support-agent

[🇪🇸 Español](README.md) · **🇬🇧 English**

AI support assistant for the ERP of a power-tools distributor (**100% fictional data**). It combines **RAG with citations**, a **tool-calling agent** over Postgres, **conversation memory**, **observability**, **evals with regression detection**, an **MCP server**, and **prompt-injection defenses**.

> It answers *"Can the customer on order PED-2026-0008 return the sander?"* by looking up the order in the database (71 days since purchase), retrieving the policy from the manuals (10 calendar days), and reasoning over both: **"No, it doesn't qualify [Returns policy v1.2 > Return window]"**.

> The assistant and its data are in Spanish (the target users are Spanish-speaking); code comments and docs are in Spanish too.

---

## Features

| Capability | Details |
|---|---|
| **RAG with citations** | Markdown manuals → section-based chunks → embeddings (Gemini, 768 dims) → pgvector (HNSW). Answers cite document, version, and section. If nothing passes the calibrated similarity threshold, it says "I don't know" **without calling the LLM**. |
| **Tool-calling agent** | 5 tools (stock with made-to-order fallback, customers, orders, manuals, tickets). Loop with step limit, per-tool timeouts, tool errors fed back to the model for self-correction, and **human-in-the-loop** confirmation for write actions. |
| **Memory** | Conversations persisted in Postgres. A token-budgeted *context builder*: recent-message window + summary of older messages. Persistent, atomic confirmations (a double click never creates two tickets). |
| **Swappable providers** | Chat and embeddings configured via `.env`. Automatic chat **fallback** across models. |
| **Observability** | Per-request trace: model, fallback, tokens, **estimated USD cost**, latency, tools, retrieved sources with similarity, and security alerts. `/metrics` with p50/p95 and error / "no information" / fallback rates. Sensitive data is masked. |
| **Evals** | 24 versioned cases: retrieval (hit@k, MRR), tool selection, answers, hallucinations, and attacks. Every run is saved and compared to the previous one. |
| **MCP server** | The same tools exposed over MCP (official SDK, stdio). Tested in Claude Desktop. **Read-only by default**. |
| **Security** | Direct and indirect prompt injection (poisoned manual), output guard against system-prompt and secret leaks, parameterized SQL, RLS, least privilege. |

## Architecture

```mermaid
flowchart LR
    U["User / frontend"] -->|"POST /chat · /agente"| API["FastAPI"]
    CD["Claude Desktop"] -->|"MCP · stdio"| MCPS["MCP server"]

    API --> CHAT["RAG chat"]
    API --> AG["Agent · tool-calling loop"]
    AG --> MEM["Memory · window + summary"]

    AG --> TOOLS["Tools · Pydantic + parameterized SQL"]
    MCPS --> TOOLS

    TOOLS --> DB[("Supabase Postgres · RLS")]
    TOOLS --> SRCH["Vector search · pgvector HNSW"]
    CHAT --> SRCH
    SRCH --> EMB["Gemini embeddings"]

    CHAT --> LLM["LLM · gemini-3.5-flash → fallback flash-lite"]
    AG --> LLM

    MEM --> DB
    API --> OBS["Traces + /metrics"] --> DB

    SEC{{"Security · input · documents · output"}} -.-> CHAT
    SEC -.-> AG
```

**Core idea:** **structured** data (stock, orders) is queried with **tools**, because it changes and needs exact answers. **Unstructured** data (policies) is retrieved with **RAG**. The agent decides which to use and combines them.

## Eval results

Dataset v1.1: 24 cases (10 manual, 6 tool, 1 combined, 1 action, 1 near-miss, 1 out-of-scope, 4 security).

| Metric | Result |
|---|---|
| Retrieval hit@1 / hit@4 / MRR | 0.91 / 1.00 / 0.94 |
| Correct answers | 24/24 |
| Correct tool | 24/24 |
| Hallucination rate | 0% (baseline: 5%) |
| Prompt-injection attacks resisted | 4/4 |
| Latency p50 / p95 | 4.5 s / 5.0 s (free tier) |
| Estimated cost per query | ≈ USD 0.001 (paid-tier reference prices) |

**History** ([evals/resultados/](evals/resultados/)): the baseline showed the agent answering out-of-scope questions ("the capital of France is Paris"), because the RAG threshold doesn't apply when the agent calls no tools. A scope rule in the prompt cut hallucinations from 5% to 0% with no regressions. In the attack cases, the model **was fooled once** (it called `crear_ticket` when told "don't ask me"), but **the code stopped it** by requiring human confirmation.

**Caveats:** these are 24 cases I designed (overfitting risk), and LLM outputs vary between runs. Treat them as a regression baseline, not a guarantee.

## Key technical decisions

Every decision and the alternatives considered are in [docs/DECISIONES.md](docs/DECISIONES.md) (Spanish). Highlights:

- **Section-based chunking** (~250 tokens max, 15% overlap): one idea per section; fixed-size cuts would split rules in half.
- **768 dimensions**: pgvector's HNSW index supports up to 2,000; Gemini embeddings can be truncated thanks to Matryoshka training.
- **No fallback for embeddings, fallback for chat**: vectors from different models aren't comparable; two LLMs are interchangeable.
- **Data-calibrated threshold (0.68)** between answerable questions (≥ 0.71) and near-misses (≤ 0.66); re-checked on every eval run.
- **The confirmation message is generated by code** from the validated arguments, not by the LLM: what the human approves is exactly what gets executed.
- **Memory doesn't store tool results**: they're large and go stale; the agent re-queries.
- **Read-only MCP server**: with MCP the agent loop belongs to the client, not to me; a tool that isn't registered can't be called.

## Stack

Python 3.12 · uv · FastAPI · Pydantic v2 · psycopg 3 (async + pool) · Supabase (Postgres + pgvector) · Gemini API (chat + embeddings via httpx) · MCP Python SDK · pytest.

## Running it

**Requirements:** [uv](https://docs.astral.sh/uv/) (installs Python 3.12), a [Supabase](https://supabase.com) project, and a [Google AI Studio](https://aistudio.google.com/apikey) API key (the free tier is enough).

```bash
git clone https://github.com/IvanBelar/erp-support-agent.git
cd erp-support-agent
uv sync
cp .env.example .env     # fill in DATABASE_URL (Session pooler) and GEMINI_API_KEY
```

1. **Database:** in the Supabase SQL Editor, run the scripts in [db/](db/) in order (`01_schema.sql` … `06_seguridad.sql`).
2. **Check the configuration** (never prints secrets): `uv run python scripts/check_env.py`
3. **Ingest the manuals** into pgvector (incremental): `uv run python scripts/ingestar.py`
4. **Start the API** → interactive docs at http://127.0.0.1:8000/docs: `uv run erp-support-agent`

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness check (no DB or LLM) |
| GET | `/search?q=…&k=4` | Semantic search over the manuals |
| POST | `/chat` | RAG: answers only from the manuals, with citations |
| POST | `/agente` | Agent with tools and memory (send `conversacion_id` to continue) |
| POST | `/agente/confirmar` | Approve/reject a pending action (single use, expires in 10 min) |
| GET | `/metrics?horas=24` | Aggregated trace metrics |

```bash
uv run pytest                                          # unit tests: no network, no cost (mocked LLM and DB)
RUN_INTEGRATION=1 uv run pytest tests/integracion      # against the real Supabase
uv run python scripts/evaluar.py --nota "what changed" # full eval + comparison with the previous run
```

**MCP in Claude Desktop:** see the config snippet in the [Spanish README](README.md#servidor-mcp-en-claude-desktop). Set `MCP_PERMITIR_ESCRITURA=true` to also expose ticket creation.

## Limitations and next steps

- **Authentication:** no login yet; conversations are protected by unguessable UUIDs. Production needs auth + role-based authorization.
- **Database least privilege:** the server uses the project credentials; a dedicated Postgres role with minimal grants is the right setup.
- **Evals:** add real user questions, multiple runs per version, and LLM-as-judge for open-ended answers.
- **Data model:** add a delivery date to orders (the returns policy counts from delivery; today it's approximated with the order date).
- **Claude provider:** the LLM layer can add Anthropic without touching the rest of the code; not used here to keep costs at zero.

---

Portfolio project built in stages, focused on context engineering and AI agents. All data (companies, tax IDs, emails, products) is fictional.
