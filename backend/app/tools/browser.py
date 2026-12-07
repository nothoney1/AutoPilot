"""Browser automation tools built on Playwright.

Uses the Microsoft Edge channel so no browser binary has to be downloaded.
A single browser context is reused across calls so the agent can navigate,
click, type and extract in one continuous session.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError

_LOCK = threading.RLock()
_STATE: Dict[str, Any] = {"pw": None, "browser": None, "context": None, "page": None}


def _screenshot_dir() -> Path:
    from app.config import SANDBOX_ROOT

    path = Path(SANDBOX_ROOT) / "screenshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ToolExecutionError(f"playwright is not installed: {exc}")
    return sync_playwright()


def _ensure_browser(headless: bool = True):
    """Start (or reuse) a browser context and return the live page."""
    with _LOCK:
        if _STATE["page"] is not None:
            try:
                if not _STATE["page"].is_closed():
                    return _STATE["page"]
            except Exception:
                pass
            _STATE["page"] = None
        pw = _STATE["pw"]
        if pw is None:
            pw = _playwright().start()
            _STATE["pw"] = pw
        try:
            browser = pw.chromium.launch(channel="msedge", headless=headless)
        except Exception as exc:
            try:
                browser = pw.chromium.launch(headless=headless)
            except Exception:
                raise ToolExecutionError(f"Cannot start a browser: {exc}")
        _STATE["browser"] = browser
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        _STATE["context"] = context
        _STATE["page"] = context.new_page()
        return _STATE["page"]


def _page(required: bool = True):
    with _LOCK:
        page = _STATE["page"]
        if page is None:
            if not required:
                return None
            raise ToolValidationError(
                "No browser session is open. Call browser_navigate first.")
        if page.is_closed():
            _STATE["page"] = None
            if not required:
                return None
            raise ToolValidationError(
                "The browser tab was closed. Call browser_navigate to reopen it.")
        return page


def close_session() -> None:
    """Tear down the shared browser session (used by tests and shutdown)."""
    with _LOCK:
        for key in ("context", "browser"):
            obj = _STATE.get(key)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
            _STATE[key] = None
        pw = _STATE.get("pw")
        if pw is not None:
            try:
                pw.stop()
            except Exception:
                pass
        _STATE["pw"] = None
        _STATE["page"] = None


def _texts(page) -> List[Dict[str, Any]]:
    items = []
    for index, node in enumerate(page.query_selector_all(
            "a, button, input, textarea, select, [role=button], h1, h2, h3")):
        try:
            label = (node.inner_text() or "").strip()
            if not label:
                label = node.get_attribute("aria-label") or node.get_attribute("placeholder") or ""
            tag = (node.get_attribute("name") or node.get_attribute("type")
                   or node.get_attribute("role") or "")
            href = node.get_attribute("href") or ""
            if not label and not tag:
                continue
            items.append({"index": index, "tag": tag, "text": label[:120],
                          "href": href[:300]})
        except Exception:
            continue
        if len(items) >= 200:
            break
    return items


class BrowserNavigateTool(BaseTool):
    name = "browser_navigate"
    description = ("Open a URL in a real browser and return the page title and "
                   "the first part of its text.")
    primary_intents = ["browser", "web", "navigate"]
    secondary_intents = ["research", "scrape"]
    required_inputs = ["url"]
    parameters = {
        "url": {"type": "string", "description": "URL to open."},
        "headless": {"type": "boolean", "description": "Hide the window; default true."},
        "wait_until": {"type": "string", "description": "load, domcontentloaded or networkidle."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        url = str(payload.get("url") or "").strip()
        if not url:
            raise ToolValidationError("url is required.")
        if not url.startswith(("http://", "https://", "about:", "file:")):
            url = "https://" + url
        headless = bool(payload.get("headless", True))
        wait_until = str(payload.get("wait_until") or "load")
        page = _ensure_browser(headless=headless)
        try:
            page.goto(url, wait_until=wait_until, timeout=45000)
        except Exception as exc:
            raise ToolExecutionError(f"Cannot open {url}: {exc}")
        try:
            title = page.title()
        except Exception:
            title = ""
        try:
            text = page.inner_text("body")[:6000]
        except Exception:
            text = ""
        return {"url": page.url, "title": title, "text": text,
                "truncated": len(text) >= 6000}


class BrowserClickTool(BaseTool):
    name = "browser_click"
    description = ("Click an element on the current page. Give either a CSS "
                   "selector, or the visible text of the element to click.")
    primary_intents = ["browser", "web", "click"]
    secondary_intents = ["gui", "forms"]
    required_inputs = []
    parameters = {
        "selector": {"type": "string", "description": "CSS selector to click."},
        "text": {"type": "string", "description": "Visible text of the element."},
        "index": {"type": "integer", "description": "Index from browser_extract."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        page = _page()
        selector = str(payload.get("selector") or "").strip()
        text = str(payload.get("text") or "").strip()
        index = payload.get("index")
        try:
            if selector:
                page.click(selector, timeout=15000)
            elif text:
                page.get_by_text(text, exact=False).first.click(timeout=15000)
            elif index is not None:
                nodes = page.query_selector_all(
                    "a, button, input, textarea, select, [role=button]")
                nodes[int(index)].click(timeout=15000)
            else:
                raise ToolValidationError(
                    "Provide one of selector, text or index to click.")
        except ToolValidationError:
            raise
        except Exception as exc:
            raise ToolExecutionError(f"Click failed: {exc}")
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass
        return {"clicked": selector or text or index, "url": page.url,
                "title": page.title()}


class BrowserTypeTool(BaseTool):
    name = "browser_type"
    description = ("Type text into a field on the current page, optionally "
                   "submitting it afterwards.")
    primary_intents = ["browser", "web", "forms"]
    secondary_intents = ["gui", "search"]
    required_inputs = ["text"]
    parameters = {
        "selector": {"type": "string", "description": "CSS selector of the field."},
        "text": {"type": "string", "description": "Text to type."},
        "submit": {"type": "boolean", "description": "Press Enter afterwards."},
        "clear": {"type": "boolean", "description": "Clear the field first."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        page = _page()
        selector = str(payload.get("selector") or "").strip()
        value = str(payload.get("text") or "")
        if not selector:
            raise ToolValidationError("selector is required to know which field "
                                      "to type into.")
        try:
            locator = page.locator(selector).first
            if payload.get("clear", True):
                try:
                    locator.fill("")
                except Exception:
                    pass
            locator.fill(value)
            if payload.get("submit"):
                locator.press("Enter")
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=15000)
                except Exception:
                    pass
        except Exception as exc:
            raise ToolExecutionError(f"Typing failed: {exc}")
        return {"selector": selector, "typed": value[:200], "url": page.url}


class BrowserExtractTool(BaseTool):
    name = "browser_extract"
    description = ("Read the current page: its title, readable text and a list "
                   "of clickable elements with their indices.")
    primary_intents = ["browser", "web", "extract"]
    secondary_intents = ["scrape", "research"]
    required_inputs = []
    parameters = {
        "selector": {"type": "string", "description": "Limit text to this selector."},
        "max_chars": {"type": "integer", "description": "Truncate the text."},
        "elements": {"type": "boolean", "description": "Include clickable elements."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        page = _page()
        limit = int(payload.get("max_chars") or 8000)
        selector = str(payload.get("selector") or "").strip()
        try:
            if selector:
                text = page.inner_text(selector)[:limit]
            else:
                text = page.inner_text("body")[:limit]
        except Exception as exc:
            raise ToolExecutionError(f"Cannot read the page: {exc}")
        result: Dict[str, Any] = {"url": page.url, "title": page.title(),
                                  "text": text, "truncated": len(text) >= limit}
        if payload.get("elements", True):
            result["elements"] = _texts(page)
        return result


class BrowserScrapeTool(BaseTool):
    name = "browser_scrape"
    description = ("Scrape a page for structured content: page title, all links "
                   "and the page text, without clicking anything.")
    primary_intents = ["browser", "scrape", "web"]
    secondary_intents = ["research", "extract"]
    required_inputs = ["url"]
    parameters = {
        "url": {"type": "string", "description": "URL to scrape."},
        "max_links": {"type": "integer", "description": "Maximum links to return."},
        "max_chars": {"type": "integer", "description": "Truncate the text."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        url = str(payload.get("url") or "").strip()
        if not url:
            raise ToolValidationError("url is required.")
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        page = _ensure_browser(headless=True)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception as exc:
            raise ToolExecutionError(f"Cannot open {url}: {exc}")
        max_links = int(payload.get("max_links") or 60)
        limit = int(payload.get("max_chars") or 6000)
        links: List[Dict[str, str]] = []
        try:
            for node in page.query_selector_all("a[href]"):
                href = node.get_attribute("href") or ""
                label = (node.inner_text() or "").strip()
                if href and label:
                    links.append({"text": label[:120], "href": href[:400]})
                if len(links) >= max_links:
                    break
        except Exception:
            pass
        try:
            text = page.inner_text("body")[:limit]
        except Exception:
            text = ""
        return {"url": page.url, "title": page.title(), "links": links,
                "link_count": len(links), "text": text}


class BrowserScreenshotTool(BaseTool):
    name = "browser_screenshot"
    description = ("Take a screenshot of the current page and save it inside "
                   "the AutoPilot sandbox.")
    primary_intents = ["browser", "screenshot"]
    secondary_intents = ["gui", "evidence"]
    required_inputs = []
    parameters = {
        "path": {"type": "string", "description": "Where to save the PNG file."},
        "full_page": {"type": "boolean", "description": "Capture the whole page."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        page = _page()
        target = payload.get("path")
        if not target:
            from app.config import SANDBOX_ROOT

            target = str(_screenshot_dir() / "browser.png")
        else:
            from app.tools.files import resolve_safe_path

            target = str(resolve_safe_path(str(target)))
        if not target.lower().endswith(".png"):
            target += ".png"
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        try:
            page.screenshot(path=target, full_page=bool(payload.get("full_page")))
        except Exception as exc:
            raise ToolExecutionError(f"Cannot take a screenshot: {exc}")
        return {"path": target, "url": page.url, "title": page.title()}


TOOLS = [
    BrowserNavigateTool,
    BrowserClickTool,
    BrowserTypeTool,
    BrowserExtractTool,
    BrowserScrapeTool,
    BrowserScreenshotTool,
]
