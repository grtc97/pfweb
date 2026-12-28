# Portfolio website with a production RAG chatbot

A portfolio site whose AI assistant answers visitors' questions from the owner's own content, using
retrieval-augmented generation (RAG). It is built like a small production service: versioned and
evaluated index releases, hybrid retrieval, cited answers, graceful fallbacks, cost guards, tracing and
an answer-quality eval suite.

**Stack:** React + TypeScript (Vercel) · FastAPI (Render) · OpenAI, with Gemini as backup · Qdrant Cloud · Upstash Redis ·
Langfuse · GitHub Actions

## Highlights

- **Hybrid retrieval:** dense embeddings plus BM25 keyword vectors in Qdrant, fused with Reciprocal Rank
  Fusion in a single query, so both meaning and exact names (employers, tools) are matched.
- **Cited answers:** the model gets numbered sources and cites them as `[1]`; the chat window turns
  citations into links to the cited page and lists only the sources actually used.
- **Eval-gated releases:** every index build goes into a new versioned collection and must pass a
  retrieval eval before an alias switch releases it. Rollback is one command.
- **Incremental indexing:** only new or edited chunks are re-embedded. An unchanged daily run costs nothing.
- **Never down because of RAG:** if retrieval is slow or unavailable, the bot answers from the full
  content instead. Off-topic and most injection attempts get a fixed reply without calling the model.
- **Measured, not assumed:** a 154-case golden set compares RAG with a full-context baseline on
  accuracy, faithfulness, refusals, prompt injection, latency and tokens.

## Architecture

```mermaid
flowchart LR
  subgraph Offline["Indexing (GitHub Action: on content change + daily)"]
    MD["Markdown knowledge files"] --> CH["Heading-aware chunks<br/>+ contextual header"]
    CH --> EMB["Dense: OpenAI embeddings (512-d)<br/>Sparse: BM25 (FastEmbed)"]
    EMB --> NEW["New collection portfolio_vN"]
    NEW --> GATE{"Retrieval eval<br/>hit@5 / MRR"}
    GATE -- pass --> ALIAS["Switch alias 'portfolio'"]
    GATE -- fail --> DROP["Delete version, keep live index"]
  end

  subgraph Online["Answering a question (FastAPI)"]
    Q["Visitor question"] --> FIX{"Fixed reply?<br/>salary guard, suggested,<br/>small talk, budget"}
    FIX -- no --> RW["Rewrite follow-ups only"]
    RW --> HS["Hybrid search on alias<br/>dense + BM25 → RRF"]
    HS --> REL{"Relevant enough?"}
    REL -- no --> ABS["'Not in the portfolio'<br/>(no model call)"]
    REL -- yes --> GEN["LLM answer with [n] citations<br/>(OpenAI → OpenAI backup → Gemini)"]
    HS -. unavailable .-> FULL["Full-content prompt"]
    FULL --> GEN
    GEN --> SSE["Streamed to the browser<br/>sources event + text"]
  end

  ALIAS -.-> HS
  GEN -.-> LF["Langfuse traces<br/>+ 👍/👎 scores"]
```

## Evaluation

Golden set of 154 hand-written questions in 7 categories. Each case is run through the real chat path in
two modes on the same questions: **RAG** (retrieved sources) and **full context** (all content in the
prompt). Rule checks (required facts, refusals, forbidden text, citation validity) and an LLM judge
(faithfulness, correctness, declining) must both agree for a pass. Intervals are 95% Wilson intervals.

| Metric | RAG | Full context |
|---|---|---|
| Overall pass | **96%** (91–98%) | 94% (89–97%) |
| Faithfulness (no unsupported claims) | 99% | 98% |
| Correct on answerable questions | 98% | 97% |
| Refuses unanswerable / off-topic | 97% | 97% |
| Declines salary questions · off-topic | 100% · 100% | 100% · 100% |
| Chat tokens per model answer | **1,031** (−35%) | 1,584 |
| Median latency per model answer | 1.6 s | 1.2 s |

- **Retrieval gate:** hit@5 **1.00**, MRR **0.94** on the 89 golden cases with an expected source.
- **Reading the failures matters:** a manual review of all 16 failed cases found no clear chatbot error;
  they were LLM-judge mistakes or overly literal test expectations. The numbers above are a lower bound.
- **Trade-off:** RAG costs about 0.4 s of retrieval per answer and saves about a third of the prompt
  tokens today. The saving grows as the content grows, while full context grows linearly.

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Qdrant Cloud with dense + sparse vectors and RRF | Exact names and tools need keyword matching; RRF needs no score tuning | Another managed service (free tier, kept alive and rebuildable from Git) |
| No reranker | At this corpus size it added cost and RAM without a measurable gain | Revisit if retrieval scores degrade as content grows |
| Plain Python, no LangChain | Fewer moving parts on a 512 MB instance; every step is visible and tested | More code to own |
| Versioned collections behind an alias | Releases are atomic and reversible; a failed build never touches the live index | Old versions use storage until pruned |
| Full-context fallback | Retrieval outages degrade quality slightly instead of breaking the bot | The fallback prompt costs more tokens |
| Relevance threshold before the model | Off-topic and injection traffic costs nothing (denial-of-wallet guard) | Threshold needs recalibration after an embedding change |
| Rewrite only follow-ups | Most questions skip the extra model call | A heuristic decides what counts as a follow-up |
| Redis for budget and rate limits, memory fallback | Limits survive restarts; Redis outages don't fail requests | Writes during an outage aren't replayed |
| Trace id derived from the request id | Ratings join their trace with no lookup table | — |

## Reliability and cost guards

Per-request timeouts, two backup models (the last from another provider, so running out of credit with one
doesn't stop the bot), then a fixed message (never a raw error); a daily token budget, a smaller one for the
pricier backup, and a kill switch; per-visitor rate limits keyed on the proxy-written `X-Forwarded-For` entry, so a faked header
can't bypass them; personal data
masked before traces leave the server; prompt and index versions recorded on every answer.

## Repo layout

```
backend/
  app/rag/            chunking, embeddings, vector store, retrieval, ingestion, evals, CLI
  app/services/       chat pipeline, budget, small talk, email
  app/content/knowledge/  one markdown file per topic (the chatbot's knowledge)
  evals/              golden set and eval reports
  tests/              pytest suite (offline: in-memory Qdrant, fake encoders)
frontend/             React + Vite site, chat window with citation chips
.github/workflows/    CI, CodeQL, uptime, RAG index build and release
```

## Run locally

```bash
pip install -r requirements.txt
cd backend && cp .env.example .env            # add an OpenAI key; Qdrant/Redis/Langfuse are optional
uvicorn app.main:app --reload
python -m app.rag.cli check-content           # validate knowledge files
python -m app.rag.cli ingest                  # build, evaluate and release the index (needs QDRANT_URL)
python -m app.rag.cli eval-answers --sample 3 # answer-quality eval (paid; builds a local index if needed)

cd frontend && npm install && npm run dev
```

Tests: `cd backend && python -m pytest` and `cd frontend && npm test`.
