# AutoPilot — Minute-by-Minute Viva Demonstration Script (25 Minutes)

This script guides you through a structured 25-minute live viva demonstration of **AutoPilot**, followed by model answers to the 10 most likely examiner questions.

---

## Pre-Viva Checklist (5 Minutes Before Examiners Arrive)

1. **Verify Ollama is running and `qwen3.5:4b` is loaded:**
   ```bash
   ollama list
   # Confirm qwen3.5:4b appears; if not: ollama pull qwen3.5:4b
   curl http://127.0.0.1:11434/api/tags
   ```
2. **Start the FastAPI backend:**
   ```bash
   cd backend
   python run.py
   # Confirm: Uvicorn running on http://127.0.0.1:8000
   ```
3. **Start the React frontend:**
   ```bash
   cd frontend
   npm run dev
   # Confirm: Local: http://localhost:5173
   ```
4. **Open browser tabs:**
   - Tab 1: `http://localhost:5173` (AutoPilot Dashboard)
   - Tab 2: `http://127.0.0.1:8000/api/health` (Quick JSON health proof)
5. **Keep a terminal ready** to show `pytest -v` or inspect `backend/sandbox/` output files.

---

## Live Walkthrough (Minutes 0–20)

### Minute 0–2: Dashboard Tour & Capability Grid
- **Screen:** Dashboard (`/`)
- **What to show:**
  - Point out the live status badges (`Ollama: Online`, `Model: qwen3.5:4b`, `Tools: 48`, `Cost: $0`).
  - Walk through the **10-family capability grid** (System, Files, Web Search, Browser, Desktop, Content, Social, Comms, Scheduler, Benchmarks).
- **Talking points:**
  - *"AutoPilot is a 100% free, offline-first AI automation agent. Everything runs locally on this machine using Ollama `qwen3.5:4b`, SQLite, and open-source Python libraries—zero OpenAI or SerpAPI keys required."*

### Minute 2–5: Live Chat & ReAct Tool Trace
- **Screen:** Chat (`/chat` or main Chat panel)
- **Action:** Type and submit:
  > `find 5 YouTube video ideas about Python automation`
- **What to show:**
  - Point to the live WebSocket trace (`/ws/tasks/{task_id}`) streaming `llm` thinking steps, `tool_call` (`youtube_topic_ideas` / `web_search`), and `tool_result`.
  - Highlight the synthesized final answer containing 5 concrete video ideas and a suggested first pick.
  - If DAG view (`DagVisualizer`) is shown, point out the ReactFlow nodes and edges.
- **Talking points:**
  - *"Behind the scenes, `AgentLoop` injects OpenAI-style JSON schemas for all enabled tools into `qwen3.5:4b`. The model decides which tool to call, observes the JSON result, and synthesizes the final response within an 8-iteration safety cap."*

### Minute 5–8: Web Search Demo (`SearchLab`)
- **Screen:** SearchLab (`/search`)
- **Action:** Enter query:
  > `best free AI tools 2024`
- **What to show:**
  - Show the reranked search results (title, URL, snippet, relevance score) and the synthesized summary answer.
  - Mention the `deep` toggle (`web_search_deep`), which scrapes full page text via `BeautifulSoup4` + `lxml`.
- **Talking points:**
  - *"This uses `duckduckgo-search` and `wikipedia-api`—completely free with no billing account—and reranks snippets by keyword overlap before synthesizing an answer."*

### Minute 8–10: Sandboxed File Processing Demo
- **Screen:** Chat
- **Action:** Type and submit:
  > `Read sample_data/sample.csv and write an Excel file sandbox/scores_summary.xlsx with the data`
- **What to show:**
  - Point out the tool trace calling `file_read` on `sample_data/sample.csv` (20 rows: `name, age, city, score, category`) followed by `excel_write`.
  - Open or list `backend/sandbox/scores_summary.xlsx` to prove the real `.xlsx` artifact was created on disk.
- **Talking points:**
  - *"All file tools pass through `resolve_safe_path()`, which anchors relative paths to `backend/sandbox/` and blocks directory traversal (`../`) or access outside allowed roots."*

### Minute 10–12: Scheduler Demo (APScheduler)
- **Screen:** Scheduler (`/scheduler`)
- **Action:** Create a new cron job (e.g., Name: `Daily AI Digest`, Trigger: `cron`, Expression: `0 9 * * *`, Action: `web_search`).
- **What to show:**
  - Show the newly created job appearing in the schedules table with its `next_run_time` and active toggle.
- **Talking points:**
  - *"Schedules are persisted in SQLite (`schedules` table) and executed in-process by APScheduler `BackgroundScheduler`, which starts and shuts down cleanly inside FastAPI's lifespan context."*

### Minute 12–14: Tools Page & Runtime Schema Filtering
- **Screen:** Tools (`/tools`)
- **Action:**
  1. Locate a tool (e.g., `desktop_screenshot` or `web_search`) and toggle it **OFF** (`PATCH /api/tools/{name}/toggle`).
  2. Explain what happens in `ToolRegistry.schemas(only_enabled=True)`: the tool is immediately excluded from the JSON schemas sent to `qwen3.5:4b`.
  3. Toggle the tool back **ON**.
- **Talking points:**
  - *"This gives users runtime governance over agent capabilities and helps a 4B model stay accurate by pruning unneeded tool schemas from its context window."*

### Minute 14–16: Memory Page (TF-IDF Retrieval)
- **Screen:** Memory (`/memory`)
- **Action:**
  1. Show the stored `memory_records` from earlier tasks.
  2. Search for a related term (e.g., `Python automation` or `YouTube`).
- **What to show:**
  - Point out the ranked matches returned with cosine similarity scores.
- **Talking points:**
  - *"Instead of a heavy external vector database like Chroma or Pinecone, we implemented an in-process TF-IDF engine over SQLite. It tokenizes records, computes smoothed IDF, and ranks memories by cosine similarity."*

### Minute 16–18: Analytics & 4-Mode Benchmark Comparison
- **Screen:** Analytics (`/analytics`)
- **Action:** Click **Run Benchmarks** (`POST /api/benchmarks/run`).
- **What to show:**
  - Walk through the Recharts visualizations and the **4-mode comparison table** (Rule-Based Only, LLM-Only, Sequential Orchestrated, and Hybrid DAG-Parallel).
- **Talking points:**
  - *"This demonstrates empirically why Hybrid DAG-Parallel orchestration—combining `qwen3.5:4b` with NetworkX topological levels and `FailureHandler`—achieves higher reliability than raw unconstrained LLM calls."*

### Minute 18–20: Key-Gated Social Integration
- **Screen:** Social (`/social`) or API response preview
- **Action:** Trigger a test post (e.g., X or YouTube) without `.env` credentials configured.
- **What to show:**
  - Show the clean `{"configured": false, "required_env_vars": [...]}` response instead of a 500 crash.
- **Talking points:**
  - *"Social and communication tools (YouTube, Instagram, X, Gmail, Calendar) are safely key-gated. The app boots with zero secrets and guides users through `docs/SETUP_CREDENTIALS.md` when they want to enable live publishing."*

---

## Expected Viva Q&A (Minutes 20–25)

### 1. Why did you choose Ollama instead of OpenAI?
> **Model Answer:** Three reasons: **cost, privacy, and offline capability**. Agent loops re-send system prompts and tool schemas on every iteration, which makes cloud APIs expensive. With Ollama, inference is $0, local files and emails never leave the machine, and the agent works without an internet connection for local file and system tasks.

### 2. How does tool-calling actually work under the hood?
> **Model Answer:** `ToolRegistry` converts each `BaseTool` into an OpenAI-compatible JSON function schema (`name`, `description`, `parameters`) and sends it to Ollama's `/api/chat` endpoint. The model responds with a structured `tool_calls` array containing the tool name and JSON arguments. `AgentLoop` executes the Python tool, serializes the result (capped at 8,000 chars), appends it as a `role="tool"` message, and repeats up to `max_iterations = 8` until the model returns a plain-text final answer.

### 3. Why use a 4B parameter model (`qwen3.5:4b`) instead of a 70B model?
> **Model Answer:** Hardware constraints. On a standard student laptop with ~13 GB of free RAM, a 70B model cannot fit in memory without severe disk swapping. `qwen3.5:4b` with `Q4_K_M` 4-bit quantization uses only ~3.4 GB of RAM/VRAM, leaving plenty of headroom for FastAPI, Playwright, and React while maintaining fast response times. Our deterministic scaffolding (schemas, DAG planner, `FailureHandler`) compensates for the smaller parameter count.

### 4. What is the NetworkX DAG for?
> **Model Answer:** The DAG (`DagTaskPlanner`) models dependencies between subtasks. It classifies intents into `DATA_PRODUCER_INTENTS` (like `SEARCH` or `FILE_READ`) and `DATA_CONSUMER_INTENTS` (like `EXCEL_WRITE` or `EMAIL_SEND`), adds directed dependency edges, checks for cycles, and uses `nx.topological_generations()` to group independent subtasks into parallel execution levels.

### 5. What happens if Ollama is offline or crashes?
> **Model Answer:** AutoPilot uses a **dual-path interpreter** (`app/agent/interpreter.py`). When Ollama is online, it extracts structured steps from the LLM's tool trace (`source="llm"`). If Ollama is unreachable, it automatically falls back to a 21-pattern compiled regex rule engine (`source="rule"`) that maps the query to intents and executes them via `DagTaskPlanner` and `ToolRegistry` without crashing.

### 6. How is this better than a simple chatbot?
> **Model Answer:** A chatbot only generates text in a vacuum. AutoPilot takes **real actions** across 48 tools—reading CSV/Excel/PDF/Word files, searching live DuckDuckGo/Wikipedia, controlling Microsoft Edge via Playwright, scheduling persistent cron jobs, and recalling past interactions via TF-IDF memory—while streaming every step in a transparent trace.

### 7. What are the main limitations of your system?
> **Model Answer:** First, `qwen3.5:4b` has a smaller context window and can struggle on very long multi-hop chains (>6 sequential tool calls). Second, DuckDuckGo can rate-limit rapid consecutive deep searches. Third, the desktop GUI tools (`pywinauto`) are Windows-only. Fourth, social media tools require manual OAuth 2.0 app setup by the user.

### 8. How does TF-IDF memory work without a vector database?
> **Model Answer:** We store memories in SQLite's `memory_records` table. On query, `MemoryManager` tokenizes each record and the query, computes Term Frequency (TF) and smoothed Inverse Document Frequency ($\text{idf}(t) = \ln\frac{N+1}{\text{df}(t)+1} + 1$) across the corpus, and ranks records using cosine similarity. It requires zero external dependencies and zero extra RAM.

### 9. Is this production-ready?
> **Model Answer:** Honestly, it is a **functional academic prototype**, not a multi-tenant cloud production system. It uses single-process SQLite, binds to `127.0.0.1` without user authentication, and has Windows-specific desktop tools. However, for a single-user local workstation, it is stable, sandboxed, and covered by an automated `pytest` suite.

### 10. What would you improve if you had another semester?
> **Model Answer:** Four things: (1) stream LLM tokens word-by-word over WebSockets instead of waiting for `stream=False`; (2) LoRA fine-tune `qwen3.5:4b` on our logged `llm_trace_json` data for even higher tool-calling accuracy; (3) dynamically prune the 48 tool schemas per query using TF-IDF so the model only sees the top-10 relevant tools; and (4) add Linux/macOS backends for the desktop automation family.
