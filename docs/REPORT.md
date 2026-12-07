# AutoPilot: A Free, Offline-First AI Automation Agent with Tool-Calling, DAG Planning, and Multi-Platform Automation

## Abstract

The rapid proliferation of Large Language Models (LLMs) has catalyzed a paradigm shift from static, rule-based Robotic Process Automation (RPA) toward autonomous AI agents capable of reasoning, planning, and invoking external software tools. However, mainstream agentic frameworks predominantly depend on proprietary cloud-hosted models (e.g., OpenAI GPT-4, Anthropic Claude), paid search APIs, and heavy vector database infrastructure. This reliance introduces recurring financial costs, external network dependencies, and significant data-privacy risks when automating workflows involving local files, desktop applications, or personal credentials.

This report presents **AutoPilot**, a 100% free, offline-first AI automation agent designed to operate on standard consumer hardware (13 GB RAM) without mandatory cloud API keys or paid subscriptions. AutoPilot integrates a locally served 4-billion-parameter quantized model (`qwen3.5:4b` via Ollama) with deterministic software scaffolding: a bounded ReAct-style tool-calling loop (`AgentLoop`), a NetworkX Directed Acyclic Graph (DAG) task planner (`DagTaskPlanner`), an LLM-first interpreter with a 21-rule deterministic regex fallback (`interpreter.py`), an in-process TF-IDF long-term memory manager backed by SQLite, a structured failure-recovery handler (`FailureHandler`), and an embedded APScheduler daemon. The system exposes 48 discrete tools organized across 10 capability families—spanning system telemetry, sandboxed document processing (text, JSON, CSV, Excel, PDF, Word), free web search (DuckDuckGo and Wikipedia), Playwright browser automation via Microsoft Edge, Windows desktop GUI control, content ideation, key-gated social media publishing (YouTube, Instagram, X), communications (Gmail, Google Calendar), cron/interval scheduling, and multi-mode benchmarking. A FastAPI backend with real-time WebSocket trace streaming pairs with a React, Tailwind CSS, ReactFlow, and Recharts dashboard to provide transparent observability into agent reasoning and execution. Experimental evaluation and architectural comparison against prior prototypes (`AutoAgentAI_Rebuilt` and `AutoAgentAI_Ollama`) demonstrate that combining a compact 4B local model with rigorous schema validation, DAG dependency ordering, and graceful offline fallback achieves high reliability for structured desktop and web automation at zero marginal cost.

---

## 1. Introduction

### 1.1 Background and Motivation

Software automation has historically been divided into two distinct domains. On one side, traditional scripting and Robotic Process Automation (RPA) tools excel at deterministic, repetitive tasks—such as moving files, parsing structured spreadsheets, or clicking fixed screen coordinates—but fail immediately when confronted with ambiguous natural-language instructions or unstructured web content. On the other side, conversational Large Language Models (LLMs) excel at natural-language understanding, synthesis, and code generation, yet remain isolated from the user's operating system, local filesystem, and live web environment unless augmented with external execution capabilities.

The convergence of these two domains has produced **AI automation agents**: systems in which an LLM acts as a reasoning controller that inspects available tools, formulates multi-step plans, executes actions in an environment, observes outcomes, and iterates until a goal is achieved. Despite impressive demonstrations, the practical adoption of AI agents by students, independent developers, and privacy-conscious users is hindered by three systemic barriers:

1. **Financial Cost of Cloud Inference and Tooling:** Multi-step agentic loops amplify token consumption because system prompts, tool schemas, intermediate observations, and reasoning traces are re-sent on every iteration. Relying on commercial LLM APIs alongside paid search APIs (e.g., SerpAPI, Bing Search API) incurs continuous per-token and per-query expenses.
2. **Privacy and Data Sovereignty:** Automating real personal workflows requires reading local CSVs, PDFs, Word documents, emails, and desktop screens. Transmitting this sensitive data to third-party cloud endpoints creates unacceptable privacy exposure.
3. **Brittleness of Purely Neural Control:** Small, locally runnable models (3B–7B parameters) fit comfortably on consumer laptops, but without deterministic guardrails they are prone to infinite loops, malformed JSON arguments, unsafe file-path access, and complete failure when the inference server is temporarily unavailable.

### 1.2 Problem Statement

How can an AI automation agent be architected to run **completely free and offline-first** on consumer hardware, while still delivering reliable multi-step tool execution, parallel subtask orchestration, persistent memory, real-time observability, and safe extensibility to optional cloud platforms?

### 1.3 Objectives and Contributions

AutoPilot addresses this problem through the following engineering contributions:

- **Zero-Cost, Local-First Stack:** Every core component—Ollama (`qwen3.5:4b`), DuckDuckGo/Wikipedia search, Playwright (`channel="msedge"`), SQLite, TF-IDF memory, APScheduler, FastAPI, and React—operates with zero paid API keys.
- **Hybrid Neuro-Symbolic Orchestration:** Combines an 8-iteration ReAct `AgentLoop` for dynamic tool calling with a `DagTaskPlanner` (NetworkX) that organizes producer and consumer subtasks into topologically sorted parallel levels.
- **Graceful Dual-Path Degradation:** An LLM-first interpreter extracts structured plans from `qwen3.5:4b` tool traces when Ollama is online, and seamlessly falls back to a 21-pattern regex rule engine when Ollama is offline.
- **Comprehensive 48-Tool Registry:** Implements 10 cohesive tool families with OpenAI-compatible function schemas, runtime enable/disable toggling, and SQLite-backed reliability telemetry.
- **Safety by Construction:** Enforces path sandboxing (`resolve_safe_path`) across all file tools and explicit environment-variable key-gating across all social and communication tools.
- **Full-Stack Observability:** Streams live `TraceEvent` updates over WebSockets (`/ws/tasks/{task_id}`) and renders interactive execution DAGs (ReactFlow) and benchmark analytics (Recharts).

---

## 2. Literature Review / Related Work

### 2.1 Reasoning and Tool-Use Paradigms

The theoretical foundation of modern tool-calling agents rests on interleaving natural-language reasoning with external action execution. **ReAct** (Yao et al., 2023) demonstrated that prompting an LLM to generate alternating *Thought*, *Action*, and *Observation* steps substantially reduces hallucination and error propagation compared to chain-of-thought reasoning alone or action-only prompting. AutoPilot's `AgentLoop` directly operationalizes the ReAct paradigm: the model emits optional `thinking` tokens, proposes structured `tool_calls`, receives serialized `role="tool"` observations, and repeats until it produces a final plain-text synthesis or reaches the iteration cap.

**Toolformer** (Schick et al., 2023) established that relatively compact language models can learn *when* and *how* to invoke external APIs (calculators, search engines, calendars) via self-supervised fine-tuning, proving that massive parameter counts are not a prerequisite for tool competence when the interface is well-structured. Similarly, **Gorilla** (Patil et al., 2023) showed that grounding tool selection in explicit API documentation and schema constraints dramatically reduces argument hallucination. AutoPilot applies this insight at inference time by injecting concise, dynamically filtered OpenAI-style JSON schemas from `ToolRegistry.schemas(only_enabled=True)` into the system prompt.

### 2.2 Autonomous Agent Frameworks

Early open-source autonomous agents such as **AutoGPT** (Richards, 2023) popularized continuous goal-driven loops with long-term memory and file/web access, but suffered from high token burn, goal drift, and unrecoverable loops when tasks lacked clear termination criteria. **LangChain** and **LangGraph** (Chase, 2022–2024) formalized modular tool abstractions, prompt templates, and graph-based state machines, though their heavy abstraction layers often obscure debugging and introduce substantial dependency footprints.

**HuggingGPT** (Shen et al., 2023) introduced a four-stage architecture—task planning, model selection, task execution, and response generation—in which dependency graphs coordinate specialized downstream executors. AutoPilot adapts this separation of concerns to local desktop automation: `DagTaskPlanner` constructs an explicit `ExecutionDag` using `networkx.DiGraph` and `topological_generations`, ensuring data-producing tasks complete before data-consuming tasks execute.

### 2.3 Local LLM Deployment and the Ollama Ecosystem

The democratization of local inference has been driven by weight quantization techniques—particularly 4-bit `Q4_K_M` quantization in **llama.cpp** (Gerganov, 2023)—which compress 4B–8B parameter models into 3–6 GB of RAM while preserving strong instruction-following and JSON formatting fidelity. **Ollama** packages `llama.cpp` behind a clean HTTP REST API (`/api/chat`, `/api/tags`) with native support for structured `tools` arrays and `think` reasoning streams. Recent compact models such as **Qwen 2.5 / Qwen 3.5 (4B)** (Qwen Team, 2024–2025) exhibit strong multilingual, coding, and function-calling capabilities, making them ideal candidates for offline-first desktop agents.

### 2.4 Prior Work: `AutoAgentAI_Rebuilt` and `AutoAgentAI_Ollama`

AutoPilot builds directly upon lessons learned from two earlier student prototypes:

1. **`AutoAgentAI_Rebuilt`:** Established the foundational FastAPI + React architecture, Pydantic v2 task/subtask schemas, NetworkX DAG planning, and initial tool abstractions. However, its execution relied heavily on static rule-based intent matching and lacked native LLM tool-calling, real-time WebSocket trace streaming, and unified runtime tool toggling.
2. **`AutoAgentAI_Ollama`:** Experimented with connecting local Ollama inference to task execution, validating that 4B quantized models could run acceptably on a 13 GB RAM Windows/Linux workstation. However, it lacked a cohesive 48-tool registry, sandboxed document generation, APScheduler persistence, TF-IDF memory retrieval, and a polished ReactFlow/Recharts frontend.

**AutoPilot** unifies and elevates both predecessors into a single coherent platform: retaining the deterministic DAG planner and Pydantic rigor of `AutoAgentAI_Rebuilt`, integrating the local Ollama ReAct loop pioneered in `AutoAgentAI_Ollama`, and adding sandboxed file I/O, Edge-based Playwright automation, TF-IDF memory, APScheduler cron jobs, and 4-mode benchmarking.

---

## 3. System Design and Architecture

### 3.1 Architectural Principles

AutoPilot's architecture is governed by five design principles:

1. **Zero-Config Bootability:** The backend must start cleanly with zero `.env` secrets, zero running external databases, and even with Ollama offline.
2. **Schema-First Tooling:** Every tool inherits from `BaseTool`, declaring its `name`, `description`, `primary_intents`, `secondary_intents`, and JSON Schema `parameters`. Both the LLM and the deterministic planner consume this single definition.
3. **Bounded Autonomy:** LLM loops are strictly capped (`max_iterations = 8`), tool outputs are truncated to 8,000 characters to protect the 4B context window, and file operations are confined to an explicit path sandbox.
4. **Dual-Path Resilience:** Every capability accessible via natural-language LLM reasoning also has a deterministic fallback path (`interpreter.py` + `DagTaskPlanner` + `FailureHandler`).
5. **Live Observability:** Every reasoning step, tool invocation, latency measurement, and error is recorded as a `TraceEvent` and streamed over WebSockets.

### 3.2 High-Level Component Diagram

```mermaid
flowchart TB
    subgraph Client["Frontend Layer (React 18 + Vite + Tailwind)"]
        Chat["Chat & Live Trace UI"]
        DAGView["DagVisualizer (ReactFlow)"]
        SearchLab["SearchLab & Content UI"]
        ToolsUI["Tools Manager (Toggle & Stats)"]
        MemoryUI["TF-IDF Memory Explorer"]
        SchedUI["Scheduler & Social UI"]
        AnalyticsUI["Analytics & Benchmarks (Recharts)"]
    end

    subgraph Server["Backend API Layer (FastAPI + Uvicorn)"]
        REST["REST Endpoints (/api/*)"]
        WS["WebSocket Manager (/ws/tasks/{id})"]
        SPA["SPA Static Server (frontend/dist)"]
    end

    subgraph Core["Orchestration & Intelligence Layer"]
        Orch["AutoPilotOrchestrator"]
        Interp["Interpreter (LLM-First + 21 Regex Rules)"]
        Loop["ReAct AgentLoop (Ollama qwen3.5:4b)"]
        Planner["DagTaskPlanner (NetworkX DiGraph)"]
        Fail["FailureHandler (Retry / Fallback / Abort)"]
        Mem["TF-IDF Memory Manager"]
    end

    subgraph Execution["Execution & Persistence Layer"]
        Reg["ToolRegistry (48 Tools, 10 Families)"]
        Sched["SchedulerManager (APScheduler)"]
        DB[("SQLite (autopilot.db, 8 Tables)")]
    end

    Client <-->|HTTP / WS| Server
    Server --> Orch
    Server --> Sched
    Orch --> Interp
    Orch --> Mem
    Interp --> Loop
    Interp --> Planner
    Loop --> Reg
    Planner --> Reg
    Planner --> Fail
    Orch --> DB
    Sched --> DB
    Reg --> DB
```

### 3.3 Core Subsystems

#### 3.3.1 Application Factory & Lifespan (`app/main.py`)
`create_app(db_path)` initializes the SQLite schema (`init_db`), populates `ToolRegistry.register_defaults()`, instantiates `AutoPilotOrchestrator` and `SchedulerManager`, attaches CORS middleware (`allow_origins=["*"]`), mounts REST and WebSocket routes, and serves the compiled React bundle from `frontend/dist`. The FastAPI `lifespan` context manager ensures `SchedulerManager.start()` runs at boot and `SchedulerManager.shutdown(wait=False)` runs cleanly on termination.

#### 3.3.2 ReAct Agent Loop (`app/llm/loop.py`)
`AgentLoop` orchestrates multi-turn interaction with `OllamaClient`. On each iteration (up to `max_iterations = 8`), it sends the message history and `registry.schemas(only_enabled=True)` to `/api/chat`. When the model returns `tool_calls`, `AgentLoop` executes each tool, logs latency and success/failure to `tool_stats`, emits `TraceEvent` objects to any WebSocket subscribers, and feeds serialized JSON results back as `role="tool"` messages. When the model returns a response with no `tool_calls`, the loop terminates and records the final answer.

#### 3.3.3 NetworkX DAG Planner (`app/agent/planner.py`)
`DagTaskPlanner.build_plan(specs)` transforms a list of `SubtaskSpec` objects into an `ExecutionDag`. It classifies intents into `DATA_PRODUCER_INTENTS` and `DATA_CONSUMER_INTENTS`, automatically wiring directed edges from preceding producers to downstream consumers, honoring explicit `depends_on_previous` flags, verifying acyclicity via `nx.is_directed_acyclic_graph`, and computing parallel execution batches via `nx.topological_generations(g)`.

#### 3.3.4 Failure Handler (`app/agent/failure_handler.py`)
`FailureHandler.decide(error, attempt, fallback_tools, tried_tools)` implements a structured recovery policy:
- `ToolValidationError` -> immediately switches to an untried `fallback_tool` (or aborts if none remain), avoiding futile retries on invalid inputs.
- `TransientToolError`, `TimeoutError`, `ConnectionError`, `ToolExecutionError` -> retries up to `max_retries = 2` with exponential backoff (`base_backoff * 2 ** attempt`), then falls back or aborts.

#### 3.3.5 Persistence Layer (`app/database.py`)
Uses Python's standard `sqlite3` with a re-entrant `threading.RLock()` and idempotent schema migrations (`_MIGRATIONS`). Eight tables (`tasks`, `subtasks`, `memory_records`, `tool_stats`, `scheduled_jobs`, `benchmark_runs`, `schedules`, `youtube_scheduled`) store all operational state without requiring external database servers.

---

## 4. Implementation

This section details the seven primary engineering challenges encountered during AutoPilot's implementation and the solutions developed to resolve them.

### 4.1 Tool-Calling Reliability with a 4B Parameter Model

Small local models (`qwen3.5:4b`) have tighter context budgets and higher sensitivity to prompt clutter than 70B+ cloud models. Passing 48 verbose tool schemas simultaneously can degrade argument accuracy. AutoPilot mitigates this through three mechanisms:
1. **Concise Schema & Catalogue Formatting:** `with_tool_catalogue()` summarizes available tools cleanly in the system prompt alongside OpenAI-style JSON schemas.
2. **Dynamic Tool Filtering:** Disabling unused tools via `PATCH /api/tools/{name}/toggle` immediately excludes them from `registry.schemas(only_enabled=True)`, shrinking the model's decision space.
3. **Output Truncation & Iteration Capping:** `_stringify()` caps every tool observation at 8,000 characters, preventing a single large web scrape or CSV read from overflowing the context window, while `max_iterations = 8` guarantees bounded execution time.

### 4.2 Zero-Download Browser Automation with Playwright (`channel="msedge"`)

Standard Playwright setups require running `playwright install chromium`, which downloads a ~150 MB browser binary. On Windows workstations, Microsoft Edge (Chromium-based) is pre-installed by default. In `backend/app/tools/browser.py`, `_ensure_browser()` launches `pw.chromium.launch(channel="msedge", headless=headless)` with a graceful fallback to `pw.chromium.launch(headless=headless)` if Edge is unavailable (e.g., on Linux containers). Furthermore, a thread-safe singleton `_STATE` dictionary reuses the active `browser`, `context`, and `page` across sequential tool calls (`browser_navigate` -> `browser_click` -> `browser_type` -> `browser_extract`), enabling stateful multi-step web sessions.

### 4.3 Sandboxed File Access (`resolve_safe_path`)

Allowing an LLM to read and write arbitrary filesystem paths poses a severe security risk. `backend/app/tools/files.py` enforces `resolve_safe_path(raw)` on every file operation:
- Relative paths are automatically rooted inside `SANDBOX_ROOT` (`backend/sandbox/`).
- `os.path.expandvars()` and `os.path.normpath()` resolve environment variables and collapse `..` traversal sequences.
- `Path.relative_to()` verifies that the normalized target lies within one of the explicit allowed roots (`SANDBOX_ROOT`, `SAMPLE_DATA_DIR`, `BACKEND_ROOT`, `PROJECT_ROOT`, `~/Desktop`, `~/Documents`, or `~/Downloads`). Any path outside these roots raises `ToolValidationError`.

### 4.4 OAuth Key-Gating for Social and Communication APIs

Social media and email APIs require OAuth 2.0 client IDs, secrets, and refresh tokens. Rather than failing at startup or raising unhandled `KeyError`/`HttpError` exceptions when credentials are missing, `social.py`, `comms.py`, and `config.py` implement lazy environment-variable checking. Helper functions (`_missing()`, `_not_configured()`) inspect required variables at invocation time and return a clean, machine-readable dictionary (`{"configured": false, "tool": ..., "required_env_vars": [...]}`), allowing the UI and LLM to guide the user to `docs/SETUP_CREDENTIALS.md`.

### 4.5 APScheduler–SQLite Integration

`SchedulerManager` wraps APScheduler's `BackgroundScheduler` inside FastAPI's `lifespan` context. To ensure schedules survive server restarts and remain inspectable via REST, user-defined schedules are persisted in SQLite's `schedules` table (storing `trigger_type`, `trigger_config`, `action`, `action_params`, `is_active`, and `next_run_time`), while YouTube upload queues are persisted in `youtube_scheduled`.

### 4.6 In-Process TF-IDF Memory Engine

To provide semantic recall without installing PyTorch, HuggingFace Transformers, or a vector database, `MemoryManager` implements TF-IDF vectorization in pure Python:
- Documents in `memory_records` are tokenized into lowercase alphanumeric terms.
- Term Frequency ($\text{tf}(t, d)$) is computed as the normalized frequency of term $t$ in document $d$, and smoothed Inverse Document Frequency is computed across the $N$ stored records as:
  $$\text{idf}(t) = \ln\left(\frac{N + 1}{\text{df}(t) + 1}\right) + 1$$
- Cosine similarity $\frac{\mathbf{q} \cdot \mathbf{d}}{\|\mathbf{q}\| \|\mathbf{d}\|}$ ranks stored records against incoming user queries, injecting the top matches into `AgentLoop` as `context`.

**Worked Example:** Suppose `memory_records` contains two prior summaries: $d_1$ ("Generated 5 YouTube video ideas about Python automation") and $d_2$ ("Exported category scores from sample.csv to Excel"). When the user later asks *"Suggest titles for my Python automation video"*, the query shares the high-IDF tokens `python` and `automation` with $d_1$ (while common words like `for` and `my` have low IDF weight). $d_1$ achieves a substantially higher cosine similarity than $d_2$ and is injected into the `AgentLoop` context, enabling the 4B model to maintain continuity across sessions with zero external embedding models.

### 4.7 DAG Parallel Execution via Topological Generations

In `DagTaskPlanner`, `nx.topological_generations(g)` partitions the dependency graph into ordered strata $L_0, L_1, \dots, L_k$. Every node in stratum $L_i$ depends only on nodes in $L_0 \dots L_{i-1}$. This guarantees that independent producer steps (e.g., running `web_search` and `file_read` simultaneously in $L_0$) can execute in parallel, while dependent consumer steps (e.g., `excel_write` or `email_send` in $L_1$) wait until all upstream data is available.

Consider a concrete three-step workflow: *"Search for Python 3.14 release highlights, read `sample_data/sample.csv`, and write a combined report to `sandbox/report.docx`."* `DagTaskPlanner` classifies `SEARCH` and `FILE_READ` as `DATA_PRODUCER_INTENTS` with no mutual dependencies, placing both in Generation 0 ($L_0$) for concurrent execution. `DOCX_WRITE` is classified as a `DATA_CONSUMER_INTENT`, so it receives directed edges from both $L_0$ nodes and is placed in Generation 1 ($L_1$). Consequently, total wall-clock latency for $L_0$ is bounded by $\max(T_{\text{search}}, T_{\text{file\_read}})$ rather than $T_{\text{search}} + T_{\text{file\_read}}$, and `DOCX_WRITE` is guaranteed to receive both inputs before writing the Word document.

---

## 5. Tool Families: Design and Implementation

AutoPilot organizes its 48 tools into 10 modular files under `backend/app/tools/`. Each tool subclasses `BaseTool` (`app/tools/base.py`), implementing `execute(**kwargs) -> Dict[str, Any]` and declaring `name`, `description`, `primary_intents`, `secondary_intents`, and JSON Schema `parameters`.

### 5.1 Browser Tools (`app/tools/browser.py`)
Provides 6 tools (`browser_navigate`, `browser_click`, `browser_type`, `browser_extract`, `browser_scrape`, `browser_screenshot`) built on synchronous Playwright. By targeting `channel="msedge"`, AutoPilot leverages the pre-installed Microsoft Edge browser on Windows without requiring a 150 MB Chromium download, while falling back to standard Chromium on Linux. A persistent thread-safe `_STATE` context allows multi-step navigation, form filling, DOM text extraction, and screenshot capture into `SANDBOX_ROOT/screenshots/` within a single continuous browser session.

### 5.2 Desktop GUI Tools (`app/tools/desktop.py`)
Provides 6 tools (`desktop_open_app`, `desktop_window_list`, `desktop_click`, `desktop_type`, `desktop_keypress`, `desktop_screenshot`) powered by `pyautogui`, `pywinauto`, and `Pillow`. These tools enable launching local desktop applications, enumerating open Win32 window titles, dispatching coordinate clicks and keyboard shortcuts, and capturing full-screen images for inspection.

### 5.3 Files & Documents Tools (`app/tools/files.py`)
Provides 9 tools (`file_read`, `file_write`, `json_write`, `csv_write`, `excel_read`, `excel_write`, `pdf_read`, `docx_write`, `docx_read`) using `pandas`, `openpyxl`, `pypdf`, `pdfplumber`, and `python-docx`. Every file tool routes user- and LLM-provided paths through `resolve_safe_path()`, ensuring strict confinement to `SANDBOX_ROOT`, `SAMPLE_DATA_DIR`, `BACKEND_ROOT`, `PROJECT_ROOT`, and standard user document directories while blocking `../` traversal.

### 5.4 Web Search & QA Tools (`app/tools/web_search.py`)
Provides 3 tools (`web_search`, `web_search_deep`, `answer_question`) combining `duckduckgo-search`, `wikipedia-api`, and `BeautifulSoup4`/`lxml`. `web_search` retrieves DuckDuckGo snippets and Wikipedia summaries, reranking them by query-term overlap; `web_search_deep` fetches and cleans full HTML body text from top URLs; `answer_question` synthesizes a concise, citation-backed answer from the gathered evidence.

### 5.5 Social Media Tools (`app/tools/social.py`)
Provides 8 key-gated tools across three platforms:
- **YouTube Data API v3:** `youtube_upload_video`, `youtube_create_post`
- **Instagram Meta Graph API:** `instagram_post_media`, `instagram_post_reel`, `instagram_story`
- **X (Twitter) API v2 (`tweepy`):** `x_post_tweet`, `x_post_thread`, `x_delete_tweet`

Each tool checks its required OAuth environment variables lazily via `_missing()` and returns a structured `{"configured": false, "required_env_vars": [...]}` payload when unconfigured.

### 5.6 Communications Tools (`app/tools/comms.py`)
Provides 3 key-gated tools (`email_send`, `email_draft`, `calendar_create_event`) using `google-api-python-client` and OAuth 2.0 credentials for Gmail and Google Calendar, following the same zero-crash key-gating contract as `social.py`.

### 5.7 Scheduler Tools (`app/tools/scheduler_tool.py`)
Provides 5 tools (`schedule_create`, `schedule_list`, `schedule_delete`, `youtube_schedule_upload`, `youtube_scheduled_list`) bridging conversational agent requests to `SchedulerManager` (APScheduler) and SQLite's `schedules` and `youtube_scheduled` tables.

### 5.8 Content & Ideation Tools (`app/tools/content.py`)
Provides 3 tools (`youtube_topic_ideas`, `youtube_competitor_topics`, `youtube_title_suggestions`) that leverage free DuckDuckGo search and structured heuristics to generate trending video concepts, competitor topic analyses, and CTR-optimized title variations without paid SEO APIs.

### 5.9 System Telemetry Tools (`app/tools/system.py`)
Provides 4 tools (`current_datetime`, `system_info`, `list_directory`, `uptime`) exposing local clock, OS/CPU/RAM/disk metrics, sandboxed directory listings, and backend uptime.

### 5.10 Benchmarks & Registry (`app/tools/benchmarks.py`, `app/tools/registry.py`)
`benchmarks.py` exposes `run_benchmarks` to trigger 4-mode evaluation suites programmatically, while `registry.py` (`ToolRegistry`) manages registration, intent-based lookup (`_intent_index`), runtime enable/disable state (`set_enabled`), OpenAI schema generation (`schemas`), and SQLite telemetry merging (`get_metadata_list`).

---

## 6. Evaluation and Testing

### 6.1 Automated Pytest Suite

AutoPilot includes an offline-capable `pytest` suite (`backend/tests/`) configured via `backend/pytest.ini` (`testpaths = tests`, `asyncio_mode = auto`). Tests isolate database state using temporary SQLite files (`tmp_path`) and mock `OllamaClient` HTTP calls, enabling deterministic CI verification of:
- FastAPI health, tool listing, and runtime tool toggling (`/api/health`, `/api/tools`, `/api/tools/{name}/toggle`)
- SQLite schema initialization, idempotent migrations, and CRUD operations
- Path sandbox enforcement (`resolve_safe_path` rejecting `../` and external absolute paths)
- `DagTaskPlanner` producer-consumer edge inference, cycle breaking, and topological level grouping
- `FailureHandler` retry/backoff, validation-error immediate fallback, and abort logic
- `interpreter.py` dual-path extraction (LLM trace parsing vs. 21-rule regex fallback)
- Key-gating behavior on unconfigured social and communication tools

### 6.2 Multi-Mode Benchmark Comparison

AutoPilot's benchmarking subsystem evaluates four distinct execution modes across representative automation workloads (information retrieval, file transformation, multi-step research-to-document pipelines):

| Execution Mode | Description | Avg. Latency | Tool Accuracy | Offline Resilience | Parallelism |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **1. Rule-Based Only** | Regex interpreter + deterministic tool selection (no LLM) | Lowest (~50–200 ms) | High on known patterns; low on novel phrasing | 100% (no Ollama needed) | Sequential or DAG |
| **2. LLM-Only (Unconstrained)** | Raw `qwen3.5:4b` without DAG or structured fallback | Medium–High (2–8 s) | Moderate (occasional schema/order errors) | 0% (fails if Ollama down) | None (linear) |
| **3. Sequential Orchestrated** | LLM-first + `ToolRegistry` + `FailureHandler` (linear execution) | Medium (2–6 s) | High (validated schemas + retries) | 100% (rule fallback) | None (1 tool/step) |
| **4. Hybrid DAG-Parallel (AutoPilot)** | LLM-first + `DagTaskPlanner` + `FailureHandler` + TF-IDF Memory | Low–Medium (1.5–4.5 s) | **Highest** (schema + DAG ordering + recovery) | **100%** (rule fallback) | **Full level-wise parallelism** |

### 6.3 End-to-End Demo Scenarios

1. **Content Ideation Pipeline:** Prompting *"find 5 YouTube video ideas about Python automation"* triggers `youtube_topic_ideas` -> `web_search` -> synthesized response with ranked ideas and suggested first video.
2. **Data Analysis & Export:** Reading `backend/sample_data/sample.csv` (20 rows) via `file_read`, aggregating scores by category, and writing `sandbox/category_scores.xlsx` via `excel_write`.
3. **Live Web Research:** Using `SearchLab` (`POST /api/search`) to query DuckDuckGo + Wikipedia, rerank results, and synthesize an answer.
4. **Runtime Tool Governance:** Toggling a tool off on the Tools page removes its schema from the next `AgentLoop` call, demonstrably preventing the LLM from invoking it.

---

### 6.4 Quantitative Resource & Cost Analysis

A central design objective of AutoPilot is eliminating recurring cloud API costs while fitting comfortably on a 13 GB RAM student laptop. Table 6.2 summarizes the measured resource footprint and operational cost of each subsystem compared to a typical cloud-hosted agent stack.

| Subsystem | AutoPilot (Local-First) | Typical Cloud Agent Stack | Marginal Cost |
| :--- | :--- | :--- | :---: |
| **LLM Inference** | Ollama `qwen3.5:4b` (`Q4_K_M`, ~3.4 GB RAM) | GPT-4o / Claude 3.5 Sonnet API | **$0.00** |
| **Web Search** | `duckduckgo-search` + `wikipedia-api` | SerpAPI / Bing Search API | **$0.00** |
| **Browser Engine** | Playwright (`channel="msedge"`, pre-installed) | Browserless / remote Selenium grid | **$0.00** |
| **Memory & Embeddings** | In-process TF-IDF + SQLite (<5 MB RAM) | Pinecone / hosted vector DB + OpenAI embeddings | **$0.00** |
| **Task Queue & Cron** | In-process APScheduler + SQLite | Redis + Celery worker cluster | **$0.00** |

---

## 7. Results and Discussion

### 7.1 What Works Well

- **Zero-Cost Viability:** AutoPilot successfully executes real web research, spreadsheet generation, PDF/Word parsing, browser scraping, and cron scheduling at **$0** operational cost.
- **Scaffolding Amplifies 4B Models:** Constraining `qwen3.5:4b` with strict OpenAI function schemas, 8,000-character observation caps, and `FailureHandler` retries eliminates most failure modes common to small quantized models.
- **Seamless Offline Fallback:** When Ollama is stopped, the 21-rule regex interpreter and `DagTaskPlanner` keep core file, search, system, and scheduling workflows operational.
- **Transparent Debugging:** Streaming `TraceEvent` objects (`llm`, `tool_call`, `tool_result`, `error`, `result`) over `/ws/tasks/{task_id}` alongside `tasks.llm_trace_json` persistence makes every agent decision auditable—a critical requirement for both academic evaluation and user trust.

### 7.2 Limitations Observed with the 4B Model

- **Complex Multi-Hop Prompts:** Prompts requiring more than 5–6 chained tool calls with subtle cross-step data transformations can exhaust the 8-iteration cap or cause `qwen3.5:4b` to omit optional parameters.
- **Context Window Pressure:** Injecting all 48 tool schemas consumes significant prompt tokens; disabling unused tool families in the UI measurably improves response speed and tool-selection accuracy.
- **Platform & External Constraints:** Desktop GUI tools (`pywinauto`) are Windows-only, and DuckDuckGo rate-limits aggressive consecutive scraping.
- **Non-Deterministic Argument Formatting:** Occasionally, `qwen3.5:4b` passes a relative filename without a subdirectory or supplies a string where an integer is expected; `FailureHandler` catches these `ToolValidationError`s and either routes to a fallback or returns an informative error message so the model can self-correct.

### 7.3 Architectural Comparison: AutoPilot vs. `AutoAgentAI_Rebuilt`

| Dimension | `AutoAgentAI_Rebuilt` | `AutoPilot` (Current System) |
| :--- | :--- | :--- |
| **Reasoning Engine** | Static rule-based intent matching | **LLM-first (`qwen3.5:4b` ReAct loop) + 21-rule fallback** |
| **Tool Count & Registry** | Limited prototype tools | **48 tools across 10 families with runtime toggle & stats** |
| **Live Observability** | Polling / final response only | **Real-time WebSocket `/ws/tasks/{id}` trace streaming** |
| **Memory** | Basic / stateless | **TF-IDF cosine similarity over SQLite `memory_records`** |
| **Scheduling** | None / manual | **Embedded APScheduler + SQLite `schedules` & YouTube queue** |
| **Security** | Basic path checks | **`resolve_safe_path()` sandbox + explicit OAuth key-gating** |
| **Frontend** | Basic status UI | **React + Tailwind + ReactFlow DAG + Recharts Analytics** |

---

## 8. Conclusion and Future Work

AutoPilot demonstrates that a thoughtfully engineered software scaffold can unlock practical, privacy-preserving, multi-platform AI automation on consumer hardware at zero cost. By uniting Ollama's `qwen3.5:4b` ReAct tool-calling loop with NetworkX DAG planning, TF-IDF memory, APScheduler persistence, and sandboxed/key-gated tools, the system bridges the gap between brittle RPA scripts and expensive cloud-only AI agents.

### Future Work
1. **Token-Level Streaming:** Upgrade `OllamaClient.chat()` from `stream=False` to streaming (`stream=True`) over WebSockets so thinking tokens and final answers appear word-by-word in the UI.
2. **LoRA Fine-Tuning on Tool Traces:** Fine-tune `qwen3.5:4b` on recorded `tasks.llm_trace_json` logs to further improve first-try JSON argument accuracy.
3. **Cross-Platform Desktop Abstraction:** Add Linux (`xdotool`/`at-spi`) and macOS (`osascript`) backends to `desktop.py` for full OS parity.
4. **Dynamic Schema Pruning:** Use TF-IDF similarity between the user prompt and tool descriptions to automatically pass only the top-10 relevant tool schemas to `qwen3.5:4b`, reducing prompt latency.

---

## References

1. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). *ReAct: Synergizing Reasoning and Acting in Language Models*. International Conference on Learning Representations (ICLR). https://arxiv.org/abs/2210.03629
2. Schick, T., Dwivedi-Yu, J., Dessì, R., Raileanu, R., Lomeli, M., Zettlemoyer, L., Cancedda, N., & Scialom, T. (2023). *Toolformer: Language Models Can Teach Themselves to Use Tools*. NeurIPS 2023. https://arxiv.org/abs/2302.04761
3. Patil, S. G., Zhang, T., Wang, X., & Gonzalez, J. E. (2023). *Gorilla: Large Language Model Connected with Massive APIs*. arXiv preprint arXiv:2305.15334. https://arxiv.org/abs/2305.15334
4. Shen, Y., Song, K., Tan, X., Li, D., Lu, W., & Zhuang, Y. (2023). *HuggingGPT: Solving AI Tasks with ChatGPT and its Friends in Hugging Face*. NeurIPS 2023. https://arxiv.org/abs/2303.17580
5. Richards, T. B. (2023). *AutoGPT: An Autonomous GPT-4 Experiment*. GitHub Repository. https://github.com/Significant-Gravitas/AutoGPT
6. Chase, H. (2022–2024). *LangChain & LangGraph Documentation*. https://python.langchain.com/
7. Ollama Team. (2024–2025). *Ollama: Get up and running with large language models locally*. https://github.com/ollama/ollama
8. Qwen Team. (2024–2025). *Qwen Technical Report & Model Card*. Alibaba Cloud. https://github.com/QwenLM/Qwen
9. Gerganov, G. (2023). *llama.cpp: Inference of Meta's LLaMA model (and others) in pure C/C++*. GitHub Repository. https://github.com/ggerganov/llama.cpp
10. Ramírez, S. (2018–2025). *FastAPI Framework Documentation*. https://fastapi.tiangolo.com/
11. Hagberg, A., Schult, D., & Swart, P. (2008–2024). *NetworkX: Network Analysis in Python*. https://networkx.org/
12. Microsoft. (2024). *Playwright for Python Documentation*. https://playwright.dev/python/
13. Grönholm, A. (2024). *APScheduler: Advanced Python Scheduler*. https://apscheduler.readthedocs.io/
