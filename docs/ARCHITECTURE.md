# AutoPilot Technical Architecture

## 1. Executive Summary

**AutoPilot** is a local-first, zero-cost AI automation agent engineered to execute multi-step workflows across local files, desktop GUIs, web browsers, live web search, scheduled cron jobs, and optional social/communication APIs. Rather than relying on expensive proprietary cloud inference (such as GPT-4 or Claude APIs) or heavy distributed vector databases, AutoPilot pairs a quantized 4-billion-parameter local language model (`qwen3.5:4b` served via Ollama) with deterministic software scaffolding: a ReAct-style tool-calling loop, a NetworkX Directed Acyclic Graph (DAG) planner, an in-process TF-IDF long-term memory engine, a structured failure-recovery handler, and a raw SQLite persistence layer.

The core architectural thesis of AutoPilot is **hybrid neuro-symbolic reliability**. Small local models (4B parameters) offer low latency, complete data privacy, and zero marginal cost on consumer laptops (13 GB RAM), yet they can struggle with long-horizon planning or malformed tool invocations when left unconstrained. AutoPilot resolves this by bounding the LLM's reasoning inside an 8-iteration ReAct loop (`AgentLoop`), validating every tool invocation against strict JSON schemas (`ToolRegistry`), falling back to a deterministic regex-based interpreter (`interpreter.py`) when Ollama is offline, and executing multi-step dependencies via topologically sorted DAG levels (`DagTaskPlanner`).

---

## 2. System Diagram

```mermaid
flowchart LR
    User(["User"]) --> Frontend["React + Vite Frontend\n(Tailwind, ReactFlow, Recharts)"]
    Frontend -->|HTTP REST /api/*| FastAPI["FastAPI Backend\n(app/main.py)"]
    Frontend <-->|WebSocket /ws/tasks/task_id| FastAPI

    FastAPI --> Orchestrator["AutoPilotOrchestrator"]
    Orchestrator --> Memory["TF-IDF Memory Manager"]
    Orchestrator --> Interpreter["LLM-First + Rule Fallback\nInterpreter"]

    Interpreter -->|Ollama Online| LLMLoop["Ollama ReAct AgentLoop\n(qwen3.5:4b, max 8 iters)"]
    Interpreter -->|DAG / Fallback Path| DAGPlanner["NetworkX DAG Planner\n(Topological Generations)"]

    LLMLoop --> Registry["ToolRegistry & Capability Index\n(48 Tools, OpenAI Schemas)"]
    DAGPlanner --> Registry
    DAGPlanner --> FailureHandler["FailureHandler\n(Retry / Fallback / Abort)"]

    Registry --> Tools["10 Tool Families\n(Files, Web, Browser, Desktop, Social, Comms, Scheduler, Content, System, Benchmarks)"]
    Tools --> ExtServices["External & Local Services\n(Sandboxed FS, Edge, Win32, DuckDuckGo, Wikipedia, OAuth APIs)"]

    FastAPI --> APScheduler["APScheduler Manager"]
    Orchestrator --> SQLite[("SQLite Database\nautopilot.db")]
    APScheduler --> SQLite
```

---

## 3. Detailed Component Descriptions

### 3.1 Frontend (`frontend/`)

The user interface is a single-page application (SPA) built with **React 18.3**, **Vite 6.0**, and **Tailwind CSS 3.4**. In development, Vite serves the frontend on port `5173` and proxies `/api` and `/ws` requests to the FastAPI backend on port `8000`. In production or desktop mode (`desktop.py` via PyWebView), FastAPI serves the compiled `frontend/dist` bundle directly from its SPA catch-all route (`serve_spa`).

Key UI libraries and responsibilities:
- **Axios (`src/services/api.js`):** Centralizes REST calls to `/api/tasks/execute`, `/api/tools`, `/api/memory`, `/api/analytics`, `/api/benchmarks/run`, `/api/schedules`, `/api/social/*`, `/api/search`, and `/api/health`.
- **WebSocket Client:** Connects to `/ws/tasks/{task_id}` to receive real-time `TraceEvent` updates (`llm`, `tool_call`, `tool_result`, `error`, `result`, `replay`, and `done`) so users can watch the agent's thinking and tool execution live.
- **ReactFlow (`reactflow ^11.11.4`, `DagVisualizer.jsx`):** Renders the `ExecutionDag` returned by `DagTaskPlanner` as an interactive node-and-edge graph, visually distinguishing parallel execution levels (`level_0`, `level_1`, ...) and node completion states.
- **Recharts (`recharts ^2.13.3`):** Powers the Analytics and Benchmarking views, plotting per-tool call counts, success rates, average latencies, and 4-mode benchmark comparisons.
- **Lucide React (`lucide-react`):** Provides consistent iconography across the Sidebar, capability grid, and status badges.

### 3.2 FastAPI Backend & WebSocket (`backend/app/main.py`)

`create_app(db_path)` is the application factory that wires together configuration, SQLite initialization (`init_db`), tool registration (`ToolRegistry.register_defaults()`), the orchestrator (`AutoPilotOrchestrator`), the scheduler (`SchedulerManager`), CORS middleware, REST routes, WebSocket streaming, and the SPA static mount.

- **Lifespan Management:** Uses FastAPI's `@asynccontextmanager` lifespan hook to start `SchedulerManager` when the server boots and gracefully shut it down (`wait=False`) on exit.
- **WebSocket Connection Manager (`_ConnectionManager`):** Maintains an `asyncio.Lock`-protected dictionary mapping `task_id` -> `Set[WebSocket]`. When a client connects to `/ws/tasks/{task_id}`, any already-recorded trace events in `app.state.traces[task_id]` are immediately replayed (`{"event": "replay", "events": ...}`), preventing race conditions if a task begins before the socket handshake completes. Dead sockets are pruned automatically during `broadcast()`.

### 3.3 Ollama Tool-Calling Loop (`backend/app/llm/client.py`, `loop.py`, `prompts.py`)

AutoPilot communicates with the local Ollama daemon (`http://127.0.0.1:11434` by default) via `OllamaClient` over `httpx`.

- **Model & Configuration:** Defaults to `qwen3.5:4b` (4-bit `Q4_K_M` quantization) with `think=True` enabled so the model emits structured reasoning traces alongside tool calls. `is_available()` / `is_alive()` probes `GET /api/tags` to verify whether Ollama is reachable.
- **Tool Schema Injection:** Before starting the loop, `AgentLoop.run()` queries `ToolRegistry.schemas(only_enabled=True)` to generate OpenAI-compatible function schemas (`{"type": "function", "function": {"name": ..., "description": ..., "parameters": ...}}`). These schemas and a concise tool catalogue (`with_tool_catalogue(AGENT_SYSTEM, tools)`) are injected into the `system` message.
- **ReAct Execution Cycle:**
  1. `AgentLoop.run()` initializes `messages` with the system prompt and user request (plus optional TF-IDF memory context).
  2. In each iteration (capped at `max_iterations = 8` to prevent infinite loops on 4B models), `client.chat(messages, tools=tools)` is called.
  3. If `reply["thinking"]` is present, a `TraceEvent(kind="llm")` is emitted (truncated to 600 chars for UI readability).
  4. If `reply["tool_calls"]` is empty, the model has finished reasoning; `reply["content"]` is recorded as the final answer (`TraceEvent(kind="result")`) and the loop terminates.
  5. Otherwise, each proposed tool call is validated and executed against `ToolRegistry`. Results (capped at 8,000 characters via `_stringify`) or error payloads are appended as `{"role": "tool", "tool_name": ..., "content": ...}` messages, and `record_tool_call()` persists latency and success/failure telemetry to SQLite.
  6. Every step triggers `on_event(TraceEvent)`, allowing the WebSocket layer to stream progress to the browser in real time.

### 3.4 NetworkX DAG Planner (`backend/app/agent/planner.py`)

When AutoPilot executes multi-step structured workflows (or runs in DAG/orchestrated mode), `DagTaskPlanner` converts a flat list of `SubtaskSpec` objects into an `ExecutionDag` backed by `networkx.DiGraph`.

- **Producer vs. Consumer Intent Taxonomy:** Intents are partitioned into `DATA_PRODUCER_INTENTS` (e.g., `SEARCH`, `WEB_SEARCH`, `FILE_READ`, `EXCEL_READ`, `PDF_READ`, `SYSTEM_INFO`, `DATETIME_OP`, `YOUTUBE_IDEAS`, `BROWSER_NAV`, `ANSWER`) and `DATA_CONSUMER_INTENTS` (e.g., `FILE_WRITE`, `EXCEL_WRITE`, `DOCX_WRITE`, `EMAIL_SEND`, `CALENDAR_EVENT`, `YOUTUBE_UPLOAD`, `INSTAGRAM_POST`, `X_POST`, `SCHEDULE_CREATE`, `DESKTOP_OP`).
- **Dependency Inference Rules:**
  1. *Explicit Sequential Rule:* If `spec.depends_on_previous` is `True`, a directed edge is added from the immediately preceding node.
  2. *Dataflow Heuristic:* Any `DATA_CONSUMER_INTENT` node automatically receives dependency edges from *all* preceding `DATA_PRODUCER_INTENT` nodes, ensuring information-gathering steps complete before side-effecting write/publish steps run.
- **Cycle Breaking & Topological Generations:** `DagTaskPlanner` verifies `nx.is_directed_acyclic_graph(g)` (breaking any accidental cycles via `nx.find_cycle`) and groups nodes into parallel execution levels using `nx.topological_generations(g)`. Nodes in the same generation have zero mutual dependencies and can be dispatched concurrently, while downstream generations wait for upstream producers to resolve.

### 3.5 LLM-First + Rule-Based Fallback Interpreter (`backend/app/agent/interpreter.py`)

AutoPilot is designed to never crash or become unusable if Ollama is stopped or unloaded. The interpreter implements a dual-path strategy returning an `InterpretationResult(intents, subtask_specs, raw_query, source)`:

- **Primary Path (`source="llm"`):** When Ollama is online and produces an `LlmTrace`, `_specs_from_trace()` inspects the model's actual `tool_calls`, maps each tool name to its canonical intent via `_tool_to_intent()`, and preserves the exact arguments and execution order.
- **Fallback Path (`source="rule"`):** When Ollama is offline or unreachable, `_apply_rules(query)` evaluates 21 compiled regular-expression patterns (`_RULES`) in priority order—covering `SEARCH`, `BROWSER_NAV`, `DESKTOP_OP`, `FILE_READ`, `FILE_WRITE`, `EXCEL_READ`, `EXCEL_WRITE`, `PDF_READ`, `DOCX_WRITE`, `EMAIL_SEND`, `CALENDAR_EVENT`, `YOUTUBE_UPLOAD`, `INSTAGRAM_POST`, `X_POST`, `SCHEDULE_CREATE`, `YOUTUBE_IDEAS`, `SYSTEM_INFO`, `DATETIME_OP`, `ANSWER`, `QA`, and `LLM_REASON`. If no pattern matches, it defaults to `["ANSWER"]`. `_specs_from_intents()` then constructs sequential `SubtaskSpec` dictionaries so the DAG planner and deterministic tool selector can still execute the request.

### 3.6 TF-IDF Memory Manager (`backend/app/memory/`)

To avoid the installation weight and RAM overhead of external vector databases (such as Chroma, Qdrant, or FAISS) and embedding models, AutoPilot implements an in-process **TF-IDF (Term Frequency–Inverse Document Frequency)** semantic retrieval engine over SQLite's `memory_records` table:

1. **Tokenization:** Text is lowercased, stripped of punctuation, and split into normalized tokens.
2. **Term Frequency (TF):** Computed per document as the normalized count of each token in the record.
3. **Inverse Document Frequency (IDF):** Computed across all stored `memory_records` as $\log\left(\frac{N + 1}{\text{df}(t) + 1}\right) + 1$, down-weighting ubiquitous stop-like terms and boosting rare domain keywords.
4. **Cosine Similarity:** Queries are vectorized into the same TF-IDF space and ranked against stored records via cosine similarity. Top-$k$ relevant facts and past task summaries are injected into the `context` parameter of `AgentLoop.run()`, giving the 4B model continuity across sessions.

### 3.7 Tool Registry & Capability Index (`backend/app/tools/registry.py`, `base.py`)

`ToolRegistry` is the single source of truth for all 48 tools across 10 modules (`system`, `files`, `web_search`, `browser`, `desktop`, `content`, `social`, `comms`, `scheduler_tool`, `benchmarks`).

- **Capability Indexing:** When `register(tool)` is called, the registry indexes the tool's `supported_intents` (combining `primary_intents` and `secondary_intents`) into `_intent_index`, enabling fast lookup via `get_candidates_for_intent(intent, only_enabled=True)`.
- **Dynamic Runtime Toggling:** `set_enabled(name, enabled)` toggles `tool.is_enabled`. Because `AgentLoop` calls `registry.schemas(only_enabled=True)` on every task run, disabling a tool in the UI immediately removes its JSON schema from the LLM's context window—saving tokens and preventing unwanted side effects.
- **Telemetry Integration:** `get_metadata_list(all_tool_stats())` merges static tool definitions with live SQLite call counts, success/failure totals, and average latency.

### 3.8 Failure Handler (`backend/app/agent/failure_handler.py`)

`FailureHandler` provides deterministic recovery decisions (`RecoveryDecision(action, reason, fallback_tool, backoff_seconds)`) whenever a tool raises an exception during execution:

- **Validation Errors (`ToolValidationError`):** Never retried blindly (since invalid arguments or sandbox violations will fail identically on retry). If an untried fallback tool exists for the same intent, `FailureHandler` returns `action="fallback"`; otherwise it returns `action="abort"`.
- **Transient & Execution Errors (`TransientToolError`, `TimeoutError`, `ConnectionError`, `ToolExecutionError`):** Retried up to `max_retries` (default `2`) using exponential backoff (`base_backoff * 2 ** attempt`, default `0.2s`, `0.4s`).
- **Exhausted Retries:** Once retries are exhausted, `FailureHandler` switches to the next untried `fallback_tool` if available, or returns `action="abort"` with a structured diagnostic reason.

### 3.9 APScheduler Integration (`backend/app/scheduler/`)

AutoPilot embeds **APScheduler 3.10.4** (`BackgroundScheduler`) managed by `SchedulerManager` and started/stopped within FastAPI's lifespan context.

- **Trigger Types:** Supports `cron` expressions (e.g., `0 9 * * *`), `interval` triggers (seconds/minutes/hours), and one-shot `date` triggers.
- **Persistence:** User-created schedules are stored in SQLite's `schedules` table (and `scheduled_jobs` for APScheduler metadata), while scheduled YouTube uploads are queued in `youtube_scheduled`. On startup, active schedules are reloaded so automation survives server restarts.
- **Agent & API Access:** Schedules can be created either conversationally via the `schedule_create` tool or directly through `/api/schedules` in the Scheduler UI.

### 3.10 SQLite Persistence Schema (`backend/app/database.py`)

AutoPilot uses Python's built-in `sqlite3` module with a re-entrant `threading.RLock()` and WAL-friendly context-managed sessions (`db_session`), avoiding ORM overhead. The schema comprises 8 tables:

| Table | Purpose | Key Columns |
| :--- | :--- | :--- |
| `tasks` | Stores every user request, status, final answer, DAG JSON, trace events, and LLM trace | `id`, `request`, `status`, `answer`, `dag`, `trace`, `llm_trace_json`, `tool_calls_count`, `final_llm_answer`, `created_at`, `finished_at` |
| `subtasks` | Individual DAG nodes belonging to a task | `id`, `task_id` (FK), `node_id`, `intent`, `tool`, `params`, `depends_on`, `status`, `result`, `error` |
| `memory_records` | Long-term facts and interaction summaries for TF-IDF retrieval | `id`, `content`, `kind`, `meta`, `created_at` |
| `tool_stats` | Cumulative reliability and latency metrics per tool | `tool_name` (PK), `total_calls`, `successful_calls`, `failed_calls`, `total_latency_ms` |
| `scheduled_jobs` | Low-level APScheduler job metadata | `id` (PK), `name`, `trigger_type`, `trigger_args`, `func_ref`, `is_active`, `next_run` |
| `schedules` | User-defined automation schedules exposed in the UI | `id`, `name`, `trigger_type`, `trigger_config`, `action`, `action_params`, `is_active`, `next_run_time` |
| `benchmark_runs` | Historical 4-mode benchmark outputs and summaries | `id`, `name`, `results`, `summary`, `created_at` |
| `youtube_scheduled` | Queued YouTube video uploads with publish timestamps | `id`, `video_path`, `title`, `description`, `tags`, `publish_at`, `status`, `youtube_id` |

Idempotent `_MIGRATIONS` (`ALTER TABLE` checks) ensure older `autopilot.db` files are automatically upgraded with `llm_trace_json`, `tool_calls_count`, and `final_llm_answer` columns on startup.

---

## 4. End-to-End Data Flow Walkthrough

Consider a user typing: *"Read `sample_data/sample.csv`, find the top-scoring category, and save a summary to `sandbox/top_category.txt`."*

1. **Frontend Dispatch:** The React Chat page sends `POST /api/tasks/execute` with `{"request": "...", "model": "qwen3.5:4b", "max_iterations": 8}` and simultaneously opens a WebSocket connection to `/ws/tasks/{task_id}`.
2. **Memory Retrieval:** The orchestrator queries `MemoryManager` using TF-IDF cosine similarity to retrieve any relevant prior context and appends it to the prompt.
3. **LLM Loop Initialization:** `AgentLoop.run()` fetches enabled tool schemas from `ToolRegistry.schemas(only_enabled=True)` and constructs the system prompt.
4. **Iteration 1 (Tool Proposal):** `OllamaClient.chat()` sends the conversation and schemas to `http://127.0.0.1:11434/api/chat` with `think=True`. `qwen3.5:4b` emits a thinking trace and proposes `file_read(path="sample_data/sample.csv")`.
5. **Sandboxed Tool Execution:** `ToolRegistry` looks up `file_read`. `resolve_safe_path()` verifies that `sample_data/sample.csv` resolves inside `SAMPLE_DATA_DIR`, reads the 20 rows, and returns the CSV content. Latency and success are recorded in `tool_stats`. A `TraceEvent` is broadcast over `/ws/tasks/{task_id}`.
6. **Iteration 2 (Write Action):** `AgentLoop` feeds the CSV content back to `qwen3.5:4b` as a `role="tool"` message. The model computes the category averages, proposes `file_write(path="sandbox/top_category.txt", content="...")`, and `resolve_safe_path()` writes the file inside `SANDBOX_ROOT`.
7. **Iteration 3 (Synthesis):** Receiving confirmation from `file_write`, `qwen3.5:4b` returns a plain-text summary with no `tool_calls`. `AgentLoop` emits `TraceEvent(kind="result")` and exits the loop.
8. **Persistence & UI Update:** The task, trace, and tool call count are saved to SQLite (`tasks`), a summary fact is stored in `memory_records`, and the WebSocket receives `{"event": "done", "result": ...}` to render the final answer and interactive trace in the UI.
9. **Offline Fallback (If Ollama is Stopped):** If `OllamaClient.is_available()` is `False`, `interpreter.py` matches the `FILE_READ` and `FILE_WRITE` regex rules, `DagTaskPlanner` builds a 2-level DAG (`FILE_READ` -> `FILE_WRITE`), and the deterministic pipeline executes without crashing.

---

## 5. Security Model

AutoPilot executes powerful local actions (file I/O, shell-adjacent desktop control, browser automation, and social posting), so safety is enforced at the tool boundary rather than relying solely on LLM prompt compliance:

1. **Sandboxed File Paths (`backend/app/tools/files.py`):** Every file tool (`file_read`, `file_write`, `excel_write`, `pdf_read`, `docx_write`, etc.) passes user- and LLM-supplied paths through `resolve_safe_path()`. Relative paths are anchored to `SANDBOX_ROOT` (`backend/sandbox/`). Paths are normalized with `os.path.normpath()` to neutralize `../` traversal, and `Path.relative_to()` verifies the target resides inside one of the explicit allowed roots (`SANDBOX_ROOT`, `SAMPLE_DATA_DIR`, `BACKEND_ROOT`, `PROJECT_ROOT`, or the user's `Desktop`, `Documents`, `Downloads` folders). Any attempt to read `/etc/passwd`, `C:\Windows\System32`, or arbitrary system files raises `ToolValidationError`.
2. **Explicit Key-Gating for External APIs (`social.py`, `comms.py`, `config.py`):** Social and communication tools inspect environment variables lazily before making network calls. If required OAuth credentials are absent, they return a structured `{"configured": false, "tool": ..., "required_env_vars": [...]}` dictionary rather than crashing or leaking stack traces.
3. **Runtime Tool Toggling:** Users can disable high-impact tools (e.g., `desktop_click` or `x_post_tweet`) via `PATCH /api/tools/{name}/toggle`. Disabled tools are both blocked from execution and stripped from the JSON schemas sent to the LLM.
4. **Local-Only Network Binding:** FastAPI binds to `127.0.0.1:8000` by default, preventing unauthenticated LAN or internet exposure.

---

## 6. Scalability Notes: Why a 4B Model + Scaffolding Beats a Raw 70B for Structured Tasks

A common assumption in AI engineering is that larger parameter counts are strictly necessary for reliable tool use. In practice, for **bounded, structured automation tasks**, a 4B-parameter model (`qwen3.5:4b`) wrapped in deterministic scaffolding outperforms an unassisted 70B model on three practical dimensions:

1. **Hardware Accessibility & Latency:** A 70B model requires ~40+ GB of VRAM/RAM (Q4 quantization) and generates tokens slowly on consumer CPUs/GPUs. `qwen3.5:4b` fits comfortably in ~3.4 GB, leaving ample headroom on a 13 GB RAM laptop for Playwright, FastAPI, and React while delivering interactive response times.
2. **Constrained Action Space:** Raw 70B models prompted with open-ended instructions still hallucinate API parameters or forget ordering constraints. AutoPilot's `ToolRegistry` constrains the model to exact JSON schemas, `DagTaskPlanner` enforces producer-before-consumer topological ordering, and `FailureHandler` catches validation errors and retries transient network failures deterministically.
3. **Graceful Offline Degradation:** A pure LLM agent fails completely when the model server is unavailable. AutoPilot's dual-path interpreter (`source="llm"` with `source="rule"` fallback) guarantees that core file, search, and scheduling workflows remain operational even when Ollama is offline.

---

## 7. Technology Choices Rationale

| Layer | Choice | Alternatives Considered | Rationale |
| :--- | :--- | :--- | :--- |
| **LLM Runtime** | Ollama (`qwen3.5:4b`) | OpenAI GPT-4o, Anthropic Claude, vLLM | Zero cost, 100% offline privacy, native tool-calling + thinking support, effortless local installation |
| **Backend API** | FastAPI + Uvicorn | Flask, Django | Native async WebSockets for live trace streaming, automatic OpenAPI docs, Pydantic v2 validation |
| **Graph Planner** | NetworkX | Custom adjacency list, Celery | Battle-tested `DiGraph`, cycle detection (`find_cycle`), and `topological_generations` in pure Python |
| **Memory** | Custom TF-IDF + SQLite | ChromaDB, FAISS, Pinecone | Zero external daemon, zero embedding model download, deterministic and inspectable similarity scores |
| **Browser** | Playwright (`channel="msedge"`) | Selenium, Puppeteer | Reuses pre-installed Microsoft Edge on Windows without downloading a 150 MB Chromium binary |
| **Web Search** | `duckduckgo-search` + `wikipedia-api` | SerpAPI, Google Custom Search | Completely free, zero API keys, no billing account required |
| **Frontend** | React + Vite + Tailwind + ReactFlow + Recharts | Streamlit, Gradio | Full control over interactive DAG visualization, live WebSocket traces, and responsive multi-page UX |

---

## 8. Failure Recovery State Machine & Edge Cases

To ensure predictable behavior when tools encounter malformed LLM arguments, network timeouts, or missing credentials, `FailureHandler` (`backend/app/agent/failure_handler.py`) enforces a deterministic decision tree:

```mermaid
stateDiagram-v2
    [*] --> ExecuteTool: Attempt 0
    ExecuteTool --> Success: No Exception
    ExecuteTool --> ClassifyError: Exception Raised

    ClassifyError --> ValidationError: ToolValidationError
    ClassifyError --> TransientOrExec: TransientToolError / TimeoutError / ConnectionError / ToolExecutionError

    ValidationError --> Fallback: Untried fallback tool exists
    ValidationError --> Abort: No fallbacks remain

    TransientOrExec --> Retry: attempt < max_retries (2)
    TransientOrExec --> Fallback: Retries exhausted & fallback exists
    TransientOrExec --> Abort: Retries exhausted & no fallback

    Retry --> ExecuteTool: Sleep base_backoff * 2^attempt
    Fallback --> ExecuteTool: Switch to fallback_tool
    Success --> [*]
    Abort --> [*]
```

### Key Edge Cases Handled
- **Malformed JSON Arguments from `qwen3.5:4b`:** Caught by Pydantic / `ToolValidationError` and routed to `Fallback` or reported back to `AgentLoop` as a `role="tool"` error payload so the model can self-correct on the next iteration.
- **Playwright Browser Crash or Closed Tab:** `_ensure_browser()` checks `not _STATE["page"].is_closed()` before every browser action and transparently re-initializes the Microsoft Edge context if needed.
- **SQLite Concurrency:** All database reads and writes acquire `_LOCK = threading.RLock()`, preventing `sqlite3.OperationalError: database is locked` when APScheduler background jobs, WebSocket handlers, and FastAPI worker threads access `autopilot.db` concurrently.
- **WebSocket Late-Join Race Condition:** When a client connects to `/ws/tasks/{task_id}` after `AgentLoop` has already emitted initial steps, `ws_task_trace` immediately replays `app.state.traces[task_id]` before entering the live receive loop, guaranteeing zero missed trace events.

