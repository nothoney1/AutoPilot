# AutoPilot

![Python](https://img.shields.io/badge/Python-3.11%2B%20%7C%203.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115.5-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18.3-61DAFB?logo=react&logoColor=black)
![Ollama](https://img.shields.io/badge/Ollama-qwen3.5%3A4b-000000?logo=ollama&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Status](https://img.shields.io/badge/Status-Active%20Academic%20Prototype-brightgreen)

**AutoPilot is a 100% free, offline-first AI automation agent** powered by a local Ollama LLM (`qwen3.5:4b`), a ReAct-style tool-calling loop, a NetworkX Directed Acyclic Graph (DAG) parallel task planner, a TF-IDF long-term memory engine, and an APScheduler automation daemon. Designed to run on standard consumer hardware with zero paid API keys, AutoPilot exposes 48 built-in tools across 10 capability families through a FastAPI + WebSocket backend and a modern React + Tailwind + ReactFlow dashboard.

---

## Research Paper

**Autonomous AI Automation Agents: Architectures, Tool Use, Web & OS Interaction, Memory, Security, and Open Challenges**

A literature synthesis of 26 peer-reviewed and arXiv studies (2022–2025). It covers agent taxonomies, tool-use loops (ReAct, Toolformer, Reflexion, Voyager), context and memory systems (MemGPT, Agent Workflow Memory), web and workplace benchmarks (Mind2Web, SeeAct, WebArena), multi-agent coordination, and security of agent protocols.

**[Read the paper (PDF, 25 pages)](docs/Autonomous_AI_Automation_Agents_Research_Paper.pdf)**

Status: literature review, not yet peer reviewed. It is a preprint for reading and comment.

---

## Capability Demo

> **Demo Preview (GIF Placeholder):**
> `![AutoPilot Live Tool-Calling & DAG Execution Demo](docs/assets/autopilot-demo.gif)`
>
> *Walkthrough: Natural-language prompt in Chat -> Live WebSocket ReAct trace (`web_search` -> `youtube_topic_ideas` -> `excel_write`) -> ReactFlow DAG visualization -> Synthesized final response.*

---

## Tool Families (10 Families, 48 Tools)

| # | Tool Family | Module | Tools Included | What It Does |
| :---: | :--- | :--- | :--- | :--- |
| 1 | **System** | `app/tools/system.py` | `current_datetime`, `system_info`, `list_directory`, `uptime` | Reads OS/CPU/RAM/disk telemetry, current timestamps, process uptime, and directory listings |
| 2 | **Files & Documents** | `app/tools/files.py` | `file_read`, `file_write`, `json_write`, `csv_write`, `excel_read`, `excel_write`, `pdf_read`, `docx_write`, `docx_read` | Sandboxed read/write operations across plain text, JSON, CSV, Excel (`.xlsx`), PDF, and Word (`.docx`) |
| 3 | **Web Search & QA** | `app/tools/web_search.py` | `web_search`, `web_search_deep`, `answer_question` | Free DuckDuckGo + Wikipedia search with relevance reranking, deep page scraping, and answer synthesis |
| 4 | **Browser Automation** | `app/tools/browser.py` | `browser_navigate`, `browser_click`, `browser_type`, `browser_extract`, `browser_scrape`, `browser_screenshot` | Persistent Playwright session using the system Microsoft Edge channel (`channel="msedge"`) |
| 5 | **Desktop GUI** | `app/tools/desktop.py` | `desktop_open_app`, `desktop_window_list`, `desktop_click`, `desktop_type`, `desktop_keypress`, `desktop_screenshot` | Windows desktop application launching, window inspection, mouse/keyboard control, and screen capture |
| 6 | **Content & Ideation** | `app/tools/content.py` | `youtube_topic_ideas`, `youtube_competitor_topics`, `youtube_title_suggestions` | Researches trending topics, competitor angles, and high-CTR YouTube titles using free web search |
| 7 | **Social Media** | `app/tools/social.py` | `youtube_upload_video`, `youtube_create_post`, `instagram_post_media`, `instagram_post_reel`, `instagram_story`, `x_post_tweet`, `x_post_thread`, `x_delete_tweet` | Key-gated multi-platform publishing to YouTube Data API v3, Instagram Graph API, and X API v2 |
| 8 | **Communications** | `app/tools/comms.py` | `email_send`, `email_draft`, `calendar_create_event` | Key-gated Gmail email sending/drafting and Google Calendar event creation via OAuth 2.0 |
| 9 | **Scheduler** | `app/tools/scheduler_tool.py` | `schedule_create`, `schedule_list`, `schedule_delete`, `youtube_schedule_upload`, `youtube_scheduled_list` | Persistent cron/interval job scheduling via APScheduler and SQLite-backed YouTube upload queueing |
| 10 | **Benchmarks** | `app/tools/benchmarks.py` | `run_benchmarks` | Runs 4-mode evaluation suites comparing rule-based, LLM-only, sequential, and DAG-parallel execution |

---

## System Architecture

```mermaid
flowchart LR
    User(["User (Browser / Desktop)"]) --> FE["React + Vite Frontend\n(Tailwind, ReactFlow, Recharts)"]
    FE -->|REST /api/*| API["FastAPI Backend\n(app/main.py)"]
    FE <-->|WebSocket /ws/tasks/id| API

    API --> Orch["AutoPilotOrchestrator"]
    Orch --> Interp["LLM-First + Rule Fallback\nInterpreter"]
    Orch --> Mem["TF-IDF Memory Manager\n(SQLite)"]

    Interp -->|Ollama Online| Loop["ReAct AgentLoop\n(qwen3.5:4b, max 8 iters)"]
    Interp -->|Structured / Fallback| DAG["NetworkX DAG Planner\n(Topological Levels)"]

    Loop --> Reg["ToolRegistry\n(48 Tools, OpenAI Schemas)"]
    DAG --> Reg
    DAG --> FH["FailureHandler\n(Retry / Fallback / Abort)"]

    Reg --> Local["Local Services\n(Sandboxed FS, Edge, Win32)"]
    Reg --> FreeWeb["Free Web\n(DuckDuckGo, Wikipedia)"]
    Reg --> KeyGated["Key-Gated OAuth APIs\n(YouTube, IG, X, Gmail, Cal)"]

    API --> Sched["APScheduler\n(Cron / Interval Jobs)"]
    Orch --> DB[("SQLite\nautopilot.db")]
    Sched --> DB
```

---

## Quick Start (5 Steps)

### Prerequisites
- **Python 3.11+** (tested on Python 3.14)
- **Node.js 18+** & **npm**
- **Ollama** installed locally with `qwen3.5:4b` pulled (`ollama pull qwen3.5:4b`)

### 1. Clone the repository
```bash
git clone https://github.com/your-username/AutoPilot.git
cd AutoPilot
```

### 2. Install Python dependencies
```bash
cd backend
pip install -r requirements.txt
```

### 3. Configure environment variables
```bash
cp .env.example .env
# Optional: edit .env to add YouTube, Instagram, X, Gmail, or Calendar OAuth keys.
# AutoPilot boots and runs all local/web tools with zero credentials configured.
```

### 4. Start the FastAPI backend
```bash
python run.py
# Server starts at http://127.0.0.1:8000 (Swagger docs at /docs)
```

### 5. Install and start the React frontend
```bash
cd ../frontend
npm install
npm run dev
# Frontend dev server starts at http://localhost:5173
```

---

## Zero-Cost Stack Breakdown

| Component | Provider / Library | Cost | Notes |
| :--- | :--- | :---: | :--- |
| **Local LLM Inference** | Ollama (`qwen3.5:4b`, Q4_K_M) | **$0** | Runs 100% locally on CPU/GPU (~3.4 GB VRAM/RAM) |
| **Web Search** | `duckduckgo-search` + `wikipedia-api` | **$0** | No Bing/Google/SerpAPI key required |
| **Browser Automation** | Playwright (`channel="msedge"`) | **$0** | Reuses pre-installed Microsoft Edge; no extra browser download |
| **Desktop Automation** | `pyautogui`, `pywinauto`, `pillow` | **$0** | Native Windows GUI control and screenshots |
| **Document Processing** | `openpyxl`, `pandas`, `pypdf`, `pdfplumber`, `python-docx` | **$0** | Local CSV, Excel, PDF, and Word parsing/generation |
| **DAG & Scheduling** | `networkx`, `apscheduler` | **$0** | In-process graph planning and cron/interval daemon |
| **Persistence & Memory** | `sqlite3` + custom TF-IDF engine | **$0** | Zero external vector DB or cloud database required |
| **Backend & Frontend** | FastAPI, Uvicorn, React, Vite, Tailwind, ReactFlow, Recharts | **$0** | 100% open-source stack |
| **Social / Comms APIs** | YouTube, Instagram, X, Gmail, Google Calendar | **$0 (Free Tiers)** | Optional; cleanly key-gated until user adds OAuth credentials |

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Returns server status, Ollama reachability, active model, and registered tool count |
| `POST` | `/api/tasks/execute` | Executes a natural-language task via ReAct `AgentLoop` or `AutoPilotOrchestrator` |
| `GET` | `/api/tasks` | Lists persisted tasks from SQLite |
| `GET` | `/api/tasks/{task_id}` | Retrieves full task record, answer, DAG, and LLM trace |
| `GET` | `/api/tasks/{task_id}/trace` | Returns recorded `TraceEvent` list for a task |
| `WS` | `/ws/tasks/{task_id}` | Streams live trace events and completion payloads over WebSocket |
| `GET` | `/api/tools` | Lists all 48 registered tools with metadata, intents, and call statistics |
| `PATCH` | `/api/tools/{name}/toggle` | Enables or disables a tool at runtime (excludes disabled tools from LLM schemas) |
| `GET` | `/api/memory` | Queries long-term memory records using TF-IDF cosine similarity |
| `DELETE` | `/api/memory` | Clears stored memory records |
| `POST` | `/api/search` | Runs free DuckDuckGo + Wikipedia search with optional deep scraping and synthesis |
| `GET` / `POST` | `/api/schedules` | Lists or creates persistent APScheduler cron/interval automation jobs |
| `PATCH` / `DELETE` | `/api/schedules/{id}` | Toggles active state or deletes a scheduled job |
| `POST` | `/api/social/post` | Key-gated multi-platform social posting (returns `configured: false` if unconfigured) |
| `POST` | `/api/social/youtube-ideas` | Generates data-backed YouTube video ideas for a seed topic |
| `GET` | `/api/analytics` | Returns aggregated execution metrics and tool reliability stats |
| `POST` / `GET` | `/api/benchmarks/run`, `/api/benchmarks` | Runs and retrieves 4-mode benchmark comparisons |

---

## Testing

Run the full automated backend test suite with `pytest`:

```bash
cd backend
python -m pytest -v
```

Tests run offline without requiring live Ollama or OAuth credentials by using mocked LLM responses and isolated temporary SQLite databases.

---

## Known Limitations

1. **4B Parameter Context & Reasoning Ceiling:** `qwen3.5:4b` is fast and lightweight on 13 GB RAM laptops, but complex multi-hop prompts with >6–8 tool schemas can occasionally produce malformed arguments or premature stops (mitigated by the 8-iteration cap and `FailureHandler`).
2. **Windows-Only Desktop Tools:** `desktop.py` relies on `pywinauto` and Win32 window handles, so GUI automation tools are Windows-specific (all other 9 tool families run cross-platform on Windows, Linux, and macOS).
3. **DuckDuckGo Rate Limiting:** Heavy rapid-fire `web_search_deep` calls may encounter temporary DuckDuckGo rate limits; `FailureHandler` applies exponential backoff.
4. **OAuth Setup Burden:** YouTube, Instagram, X, Gmail, and Google Calendar require manual developer app registration and OAuth 2.0 token generation (documented step-by-step in [docs/SETUP_CREDENTIALS.md](docs/SETUP_CREDENTIALS.md)).
5. **Single-Process SQLite & In-Memory Scheduler:** Designed as a single-user local desktop/workstation prototype rather than a horizontally scaled multi-tenant cloud service.

---

## Documentation

- [Technical Architecture](docs/ARCHITECTURE.md) — Deep dive into subsystems, data flow, security sandbox, and design rationale
- [Academic Project Report](docs/REPORT.md) — Full formal report covering literature review, implementation, evaluation, and discussion
- [Viva Demo Script](docs/VIVA_DEMO_SCRIPT.md) — Minute-by-minute live demonstration guide and Q&A preparation
- [OAuth Credentials Setup](docs/SETUP_CREDENTIALS.md) — Step-by-step guide for wiring YouTube, Instagram, X, Gmail, and Calendar
- [Research Paper (PDF)](docs/Autonomous_AI_Automation_Agents_Research_Paper.pdf) — Literature synthesis of 26 studies on autonomous AI agents

---

## License

This project is licensed under the **MIT License**.
