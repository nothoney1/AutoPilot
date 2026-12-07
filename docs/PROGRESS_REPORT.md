# College Project Progress Report

**Project Title:** AutoPilot — A Free, Offline-First AI Automation Agent Platform  
**Domain:** Artificial Intelligence, Autonomous Agents & Workflow Automation  
**Report Date:** December 1, 2026  
**Student Name(s):** Mohit Singh, Harsh Kumar, Prince Raj | **Roll No.:** 25SCSE2240031 (Mohit), 25SCSE2240058 (Harsh), 25SCSE2240144 (Prince)  
**Department / Semester:** MCA AI/ML, SEM 3rd | **Project Guide:**   
**Overall Completion Status:** **95% Complete — Core System, UI, and Verification Passing**

---

## 1. Objective & Problem Statement

Most modern AI automation agents depend on paid cloud LLM APIs and lack structured safety mechanisms when small local models fail. Prior work (`AutoAgentAI_Rebuilt`) proved a deterministic DAG orchestrator without an LLM, leaving natural-language reasoning and real-world automation unsupported.

**AutoPilot** bridges this gap by delivering a **100% free, offline-first autonomous AI agent** powered locally by **Ollama (`qwen3.5:4b`)** with optional free-tier cloud failover (`Gemini`, `Groq`, `OpenRouter`), capable of executing real desktop, browser, file/office, web search, scheduling, n8n workflow, and social media actions behind a unified web platform.

---

## 2. Work Completed & Key Milestones

| Phase | Deliverables Implemented | Status |
|---|---|---|
| **1. Core Backend & Persistence** | FastAPI app factory (`app/main.py`), raw `sqlite3` persistence across 8 tables (`database.py`), Pydantic v2 schemas (`schemas.py`), 20+ REST endpoints + live WebSocket `/ws/tasks/{task_id}` (`routes.py`). | **Completed** |
| **2. Multi-Provider LLM Brain** | `OllamaClient` + `ToolCallingLoop` (`loop.py`) + `LLMRouter` (`providers.py`) supporting `gemini → groq → openrouter → ollama` failover, `is_task()` chat vs. task routing, 6-tool `shortlist_tools()` filtering, and JSON text tool-call rescue. | **Completed** |
| **3. Deterministic DAG & Memory** | `LLMInterpreter` (LLM trace + regex fallback), NetworkX `DagTaskPlanner` (`topological_generations`), `DynamicToolSelector`, 5-class `FailureHandler` (retry/replan/abort), and pure-Python TF-IDF `MemoryManager`. | **Completed** |
| **4. 49 Tools (10 Families + n8n)** | Playwright Edge browser control (`browser.py`), PyWinAuto/PyAutoGUI desktop control (`desktop.py`), sandboxed TXT/CSV/Excel/PDF/DOCX (`files.py`), keyless DuckDuckGo + Wikipedia search (`web_search.py`), YouTube ideation (`content.py`), APScheduler jobs (`scheduler_tool.py`), key-gated YouTube/IG/X/Gmail/Calendar (`social.py`, `comms.py`), system utilities (`system.py`), and `n8n_webhook` (`n8n_tool.py`). | **Completed** |
| **5. Glassmorphic Bento OS UI** | React 18 + Vite 6 + Tailwind CSS frontend across 10 routes (`Overview`, `Chat & Trace / DAG`, `Workflows & Weekly Calendar`, `Social Studio`, `Search Lab`, `Browser & Desktop`, `Tool Registry`, `Memory Explorer`, `Analytics & Benchmarks`, `Settings`) with live 4-color accent switching and Dynamic Island notifications. | **Completed** |
| **6. Testing & Documentation** | 42-test mocked `pytest` suite (`tests/`), `README.md`, `ARCHITECTURE.md`, `REPORT.md`, `VIVA_DEMO_SCRIPT.md`, and `SETUP_CREDENTIALS.md`. | **Completed** |

---

## 3. Key Technical Contributions & Challenges Resolved

1. **Solving Small-Model Latency & Schema Choking:** Sending all 49 OpenAI tool schemas to a 4B local model (`qwen3.5:4b`) with thinking enabled initially caused timeouts. Integrating `shortlist_tools(query, tools, k=6)`, `think: False`, `num_ctx: 4096`, and `keep_alive: "15m"` reduced multi-tool inference to a few seconds while keeping tool selection accurate.
2. **Guaranteed Reliability via Dual-Path Execution:** If all LLM providers are offline or emit empty output on a task prompt, `AutoPilotOrchestrator` seamlessly executes the deterministic NetworkX DAG fallback path (`_run_deterministic_fallback`), ensuring demonstrations never crash.
3. **Zero-Cost, Key-Gated External Integrations:** Keyless tools run completely free; OAuth-dependent APIs (YouTube, Instagram, X, Gmail, Google Calendar) validate credentials first and return structured `"configured": false` setup guidance rather than runtime errors.
4. **Sandboxed Path Security:** File and Office tools enforce `resolve_safe_path`, blocking `..` traversal attempts and confining reads/writes to approved project and user workspace directories.

---

## 4. System Architecture & Execution Flow

```text
User (Glassmorphic Bento OS) ──▶ FastAPI + WebSocket (/api/tasks/execute, /ws/tasks/{id})
                                       │
                                       ▼
                           AutoPilotOrchestrator
             ┌─────────────────────────┴─────────────────────────┐
             ▼ (Cloud / Ollama Online)                           ▼ (Offline / Empty Fallback)
     ToolCallingLoop + LLMRouter                        LLMInterpreter (Regex Rules)
   (Gemini → Groq → OpenRouter → Ollama)                         │
     • is_task(): Chat vs. Task routing                          ▼
     • shortlist_tools(k=6) + JSON rescue               DagTaskPlanner (NetworkX DiGraph)
             │                                                   │
             └─────────────────────────┬─────────────────────────┘
                                       ▼
         ToolRegistry (49 Tools · 10 Families + n8n) + TF-IDF Memory + SQLite DB
```

---

## 5. Testing & Verification Summary

- **Automated Backend Suite (`pytest`):** **42 / 42 tests passed** (`10.06s`) covering LLM tool-calling & failover (`test_llm_loop.py`, `test_providers.py`), tool validation & mocking (`test_tools.py`), DAG/selector/failure/memory logic (`test_agent.py`), and FastAPI `TestClient` endpoints (`test_api.py`).
- **Frontend Production Build (`vite build`):** Transformed **2,098 modules** cleanly into `frontend/dist/` with zero build errors.
- **Live End-to-End Browser Verification (`http://127.0.0.1:8000`):**
  - All 10 routes loaded with HTTP `200`, `0` console errors, and `0` horizontal overflow across `1366×800` and `860×780` viewports.
  - Verified live Accent Theme switching (`Settings`), Scheduler CRUD (`create → toggle → delete`), `49` registered tools (`Tools`), conversational routing (`"hi"` answered directly without spurious search), and live multi-tool execution on `ollama:qwen3.5:4b` (`"Get current system date, time, and platform info"` invoked `current_datetime` in `22ms` and `system_info` in `124ms`, rendering a 2-node `Execution DAG`).

---

## 6. Known Constraints & Remaining Tasks Before Final Submission

1. Fill in student/guide header details and export final `docs/REPORT.md` to `docs/REPORT.pdf`.
2. *(Optional for live social demo)* Populate OAuth tokens in `backend/.env` using `docs/SETUP_CREDENTIALS.md` to showcase live YouTube/X/Gmail dispatch.
3. Conduct final rehearsal using `docs/VIVA_DEMO_SCRIPT.md` and `backend/sample_data/` fixtures.

---

**Submitted by:** Mohit Singh, Harsh Kumar, Prince Raj  
**Approved by (Faculty Guide):** `_________________________` &nbsp;&nbsp;&nbsp; **Date:** `____ / ____ / 2026`
