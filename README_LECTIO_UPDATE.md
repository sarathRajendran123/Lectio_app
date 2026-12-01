# Lectio - The AI Course Curation Company

Lectio audits a university course. You upload the course materials (learning objectives, lecture slides, transcripts, the exam), and a team of AI agents checks whether they fit together:

| Check | Question it answers |
|---|---|
| Objectives vs. lectures | Is every learning objective actually taught? |
| Objectives vs. exam | Is every learning objective tested by an exam question? |
| Lectures vs. exam | Is every exam question taught, and is every taught topic examined? |
| Planned topics vs. lectures | Are the planned weekly topics delivered? |

Every gap comes with a plain-language explanation, a "How was this found?" section and a suggested fix.

Built as a team project for the MAAI module at Hochschule Heilbronn.

## How it works
- **Backend:** FastAPI, PostgreSQL, ChromaDB. Agents are orchestrated with LangGraph (a Course Director routes between the alignment agents).
- **Retrieval:** dense search (BAAI/bge-m3, German and English) plus BM25, fused with RRF, then a cross-encoder reranker.
- **Judge:** an LLM scores how well the retrieved excerpts cover each objective or question. Temperature 0, and the median of 3 judgements for scores close to a threshold.
- **Agent log:** every agent run is stored with its model, tokens, duration, result and any error, and shown in the app.
- **Agent pool:** each agent can use a different model (see below).
- **Frontend:** Streamlit.

## Quick start
Requirements: Docker Desktop (give it at least 4 GB of memory) and a free Groq API key.

    cp .env.example .env          # then open .env and set GROQ_API_KEY and your own passwords
    docker compose up --build

Open http://localhost:8501 and log in with ADMIN_EMAIL / ADMIN_PASSWORD from your .env. Change that password after the first login.
The first start downloads the embedding model (about 2 GB). More detail is in SETUP_GUIDE.md.

Typical use: create a course, upload the materials on the Upload page, then open **Alignment Reports** and press **Run audit**. A full audit takes roughly 10-15 minutes on the free Groq tier.

## Choosing a model per agent (agent pool)
In .env:

    LLM_DEFAULT=groq:openai/gpt-oss-120b
    LLM_CONTENT_DELIVERY_AGENT=anthropic:claude-haiku-5-5   # example, needs ANTHROPIC_API_KEY

Then run "docker compose up -d --force-recreate backend". If a provider key is missing, the agent falls back to the default model. The app shows the current assignment under **Agent pool**.

## Switching or re-embedding the embedding model
Set EMBEDDING_MODEL in .env, restart the backend, then re-embed existing courses:

    docker compose exec backend python reembed_all.py
    docker compose exec backend python test_multilingual.py

The second command checks that German and English questions find each other's passages.

## Evaluation
scripts/evaluate_audit.py plants known gaps in a course and measures how many the audit finds (recall), how many false alarms it raises, and how stable the verdicts are. A held-out variant changes the exam and checks that the audit notices.

## Known limitations
- Question-level checks can still differ slightly between runs, and two checks can disagree about the same topic.
- The reranker is an English model, so German passages may be ordered less well.
- The excerpts the judge looked at are not stored; the judge's reasoning is in the gap text.
- The free Groq tier is slow and rate-limited.

## Future work
- A multilingual reranker.
- Storing the retrieved excerpts with each gap.

## Security notes
Never commit .env. Use your own API keys and change the default admin password.
