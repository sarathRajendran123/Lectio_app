# Architecture

Python stack: Streamlit frontend, FastAPI backend, async SQLAlchemy, LangGraph orchestration, OpenRouter for generation, local BGE-M3 embeddings and a multilingual cross-encoder reranker.

```mermaid
flowchart TB
  UI["Streamlit workbench"] -->|REST, JWT| API["FastAPI course API"]
  API --> DB[("SQL database: courses, chunks + vectors, reports, drafts, decisions")]
  API --> Parser["Bounded parser subprocess"]
  Parser --> DB
  API --> Admit["Audit admission (DB lock)"]
  Admit --> Worker["LangGraph worker process"]
  Worker --> Director["Course Director"]
  Director --> A1["Metadata to content"]
  Director --> A2["Content to assessment"]
  Director --> A3["Metadata to assessment"]
  Director --> A4["Content to delivery"]
  A1 & A2 & A3 & A4 --> RAG["Retrieval: BGE-M3 dense + BM25 + reranker"]
  RAG --> DB
  A1 & A2 & A3 & A4 -.->|"4 model reviews, concurrent"| LLM["OpenRouter (cached, validated)"]
  A1 & A2 & A3 & A4 -->|"report (agent_message)"| Director
  Director -->|"cross-check: question / answer"| A1 & A2
  Director --> Gen["Draft generation (capped)"]
  A1 & A2 & A3 & A4 -.->|"draft_request"| Gen
  Gen -.->|"draft_reply"| A1 & A2 & A3 & A4
  Gen --> LLM
  Director --> Broker["Stakeholder / quality broker"]
  Broker --> DB
  DB --> Proj["Projection service (no LLM)"]
  Proj --> UI
  API --> FR["File review (one file, on request)"]
  FR --> DB
```

### Agents talking to each other

Every message is an `agent_message` event in the hash-chained trace (`services/agent_messages.py`): sender, recipient, kind, text, and the finding or passages it is about. Kinds: `task_assignment` (Director to a checker), `report` (checker to Director), `question` and `answer` (cross-check), `update`, `draft_request` and `draft_reply` (checker and drafting agent), `revision_request` (Stakeholder to drafting agent when a draft fails the quality gate), `broadcast`, and `escalation` (to the lecturer). `GET /runs/{id}/conversation` returns them in order; the Audit page shows them as a chat.

**Cross-check** (`services/peer_review.py`): when the four checks are done, each serious finding (critical or warning, not dismissed, at most 12) goes to the agent that sees the other side of it. "This question is not supported by the teaching" goes to the promised-taught agent, which looks up its own coverage score for that objective; "objective not assessed" goes to the taught-tested agent, which looks for a question about it. If the second agent disagrees, the finding drops one severity level and keeps both views (`finding.detail.peer_review`). Nothing is deleted.

### Agent company view

`GET /runs/{id}/company` (`services/agent_company.py`) presents the agents as the organisation of the project description: Lecturer → Stakeholder Management → Course Director → Division 1 (the four checkers and the file review agent), Division 2 (drafting agent) and the Agent Pool (models, prompt styles, detail levels). Per member it counts, from the run's trace only, tasks received (task assignments, draft requests, revision requests), messages sent and received, findings, drafts, quality checks, model calls, tokens and time, and lists the limit the code enforces for it. It returns a Graphviz org chart; messages in `/runs/{id}/conversation` carry the sender's unit.

### File review

`POST /courses/{id}/artifacts/{artifact_id}/review` (`services/file_review.py`) checks one file against the course plan, by the file's role: a plan file (objectives present, specific, at the intended Bloom level, taught, assessed), a teaching file (sections without an objective, objectives without practice, taught but not tested, thin slides), an assessment file (questions found, Bloom level, objectives not tested, questions about something never taught). Each point says why, quotes the passages it used, and whether new content would fix it. In live mode a model review adds points; any point citing a passage it was not given is dropped. Results are stored in `file_reviews`; `GET /courses/{id}/file-reviews` returns the latest per file.

## Components
| Area | Location | Notes |
|---|---|---|
| API routes | `backend/api/v1/routes/` | auth, courses, artefacts, workbench (evidence, generate, apply, export, projection), workflow (runs, reports, approvals), admin |
| Auth | `backend/auth/` | PyJWT, bcrypt, refresh rotation and revocation, role hierarchy, login throttling |
| Ingestion | `backend/rag/parsers`, `rag/chunking`, `services/safe_parser.py` | subprocess with timeout and limits; a heading is merged with the text under it |
| Embeddings | `backend/rag/embedding/bge_embedder.py` | `BAAI/bge-m3`, 1024-d, content-addressed disk cache, query memo |
| Retrieval | `backend/rag/retrieval/`, `vector_db/sql_vector_store.py` | exact cosine in SQL-stored vectors, BM25, `mmarco-mMiniLMv2` reranker; vectors of another embedding model are ignored |
| Course model | `services/course_model.py`, `services/auto_derive.py` | stated outcomes (EN/DE) first; derivation from taught material only when none exist |
| Agents | `backend/agents/` | director, four dimension agents, rule checks, `live_review.py` model review, generation agent, stakeholder |
| LLM client | `backend/llm/openrouter.py` | httpx, validated-result cache, one fallback model, daily-quota detection |
| Projection | `backend/services/projection.py` | re-checks gaps against approved drafts, no model calls |
| Agent messages | `services/agent_messages.py`, `services/peer_review.py` | readable messages between agents in the trace; cross-check of serious findings |
| File review | `services/file_review.py`, table `file_reviews` | per-file review on request, rule checks plus optional model review |
| Frontend | `frontend/` | Streamlit pages (Home, Documents, Audit, Drafts, Course setup, Admin), shared client with keep-alive pool and short GET cache |

## Key decisions
| # | Decision | Why |
|---|---|---|
| 1 | Dense vectors live in the chunk row (SQL), not in ChromaDB | the audited ChromaDB release had advisories without fixes; one transaction for text and vectors; course-isolated access |
| 2 | OpenRouter with a free default model and one fallback | no cost; models are configurable and the client survives rate limits |
| 3 | `BAAI/bge-m3` and a multilingual reranker | German and English retrieval; same 1024 dimensions as before, so a model guard prevents mixing spaces |
| 4 | Cache only output that passed validation | a bad answer is retried, never replayed; cache hits cost zero tokens |
| 5 | Model review findings must cite supplied evidence; unverifiable findings are dropped one by one | prevents invented sources without losing a whole review |
| 6 | Confirmations are returned separately from problems | good news is not a gap |
| 7 | The four model reviews start concurrently | wall time is the slowest call, not the sum (they need no results from each other) |
| 8 | Automatic drafts for the worst gaps only (default 4), one per gap type first | quota friendly; the lecturer can ask for more |
| 9 | Projected score = verified + (100% - verified) x severity-weighted share of gaps addressed, capped at 95%, share spread over at least three warning weights | an honest estimate that one finding cannot inflate; verified scores change only through a real audit |
| 10 | Streamlit with a plain, larger-type theme | simple and familiar; a dark "Console" redesign was built and set aside |
| 11 | Single API worker for the in-process scheduler | prototype scope; a durable queue is needed for several instances |

## Human control
Finding approval does not approve generated content. A draft revision does not approve itself. Applying an approved draft needs an explicit action and marks earlier results stale. Source uploads are never overwritten.

## Evidence integrity
Each generated support quotation is validated against the chunks supplied. A valid citation proves source identity and quotation integrity, not that the claim follows from the source: the lecturer still verifies conclusions.

## Resource controls
Upload size, MIME and signature checks, Office archive expansion limits; parsing in a subprocess with timeout (and CPU/memory limits on Linux); two ingestion slots; exact-vector retrieval bounded to 10,000 chunks per course; audit wall-clock limit and cancellation; LLM output caps and one fallback attempt.

## Limits
Audit admission uses a database lock, but dispatch, cancellation and restart recovery are single-worker. The database layer creates missing tables at start-up and is not a migration system. Paperclip is the outer layer through its process adapter: one Paperclip task starts one audit and is handed to the lecturer (`docs/PAPERCLIP.md`); the agents inside an audit are not Paperclip agents.
