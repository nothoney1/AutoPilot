"""File, Excel, PDF and document tools with a sandboxed path resolver."""
from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError


# --- path sandbox ----------------------------------------------------------

_BLOCKED_NAMES = {".env", ".git", ".ssh", "autopilot.db"}


def _allowed_roots() -> List[Path]:
    from app.config import SANDBOX_ROOT, SAMPLE_DATA_DIR

    roots = [Path(SANDBOX_ROOT).resolve(), Path(SAMPLE_DATA_DIR).resolve()]
    extra = os.getenv("AUTOPILOT_EXTRA_FILE_ROOTS", "").strip()
    if extra:
        for part in extra.split(os.pathsep):
            p = part.strip()
            if p:
                roots.append(Path(p).resolve())
    return roots


def resolve_safe_path(raw: str) -> Path:
    """Resolve a user-supplied path and refuse anything outside the strict sandbox."""
    if not raw or not str(raw).strip():
        raise ToolValidationError("A path is required.")
    raw_str = os.path.expanduser(os.path.expandvars(str(raw).strip().strip('"')))
    if ".." in Path(raw_str).parts:
        raise ToolValidationError(f"Path traversal ('..') is not permitted: '{raw_str}'")
    candidate = Path(raw_str)
    if not candidate.is_absolute():
        from app.config import SANDBOX_ROOT

        candidate = Path(SANDBOX_ROOT) / candidate
    candidate = candidate.resolve(strict=False)

    lowered_parts = {p.lower() for p in candidate.parts}
    if lowered_parts & _BLOCKED_NAMES or candidate.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
        raise ToolValidationError(f"Access to sensitive path '{candidate.name}' is restricted.")

    roots = _allowed_roots()
    for root in roots:
        if candidate.is_relative_to(root):
            return candidate
    raise ToolValidationError(
        f"Path '{candidate}' is outside the allowed sandbox roots: "
        + ", ".join(str(r) for r in roots)
    )


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


# --- plain text / structured files -----------------------------------------

class FileReadTool(BaseTool):
    name = "file_read"
    description = ("Read a text, markdown, JSON, CSV, Python or source file and return "
                   "its contents. Paths are sandboxed to the AutoPilot folders.")
    primary_intents = ["files", "read", "document"]
    secondary_intents = ["filesystem", "code"]
    required_inputs = ["path"]
    parameters = {
        "path": {"type": "string", "description": "File to read."},
        "max_chars": {"type": "integer", "description": "Truncate after this many characters."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        path = resolve_safe_path(payload["path"])
        if not path.exists():
            raise ToolExecutionError(f"File not found: {path}")
        if path.is_dir():
            raise ToolExecutionError(f"{path} is a directory, not a file.")
        limit = int(payload.get("max_chars") or 20000)
        suffix = path.suffix.lower()
        if suffix in {".xlsx", ".xls"}:
            raise ToolExecutionError("Use excel_read for spreadsheet files.")
        if suffix == ".pdf":
            raise ToolExecutionError("Use pdf_read for PDF files.")
        if suffix == ".docx":
            raise ToolExecutionError("Use docx_read for Word documents.")
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ToolExecutionError(f"Cannot read {path}: {exc}")
        return {
            "path": str(path),
            "size": path.stat().st_size,
            "truncated": len(text) > limit,
            "content": text[:limit],
        }


class FileWriteTool(BaseTool):
    name = "file_write"
    description = ("Write text content to a file (creating parent folders). Formats "
                   "txt, md, json, csv, py, html, yml are supported.")
    primary_intents = ["files", "write", "document"]
    secondary_intents = ["filesystem", "code"]
    required_inputs = ["path", "content"]
    parameters = {
        "path": {"type": "string", "description": "File to write."},
        "content": {"type": "string", "description": "Full file content."},
        "mode": {"type": "string", "description": "write (default) or append."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        path = resolve_safe_path(payload["path"])
        content = payload.get("content")
        if content is None:
            raise ToolValidationError("content is required.")
        mode = "a" if str(payload.get("mode", "w")).lower() == "a" else "w"
        _ensure_parent(path)
        try:
            with path.open(mode, encoding="utf-8", newline="") as handle:
                if suffix_is_csv(path) and mode == "w" and not content.startswith("["):
                    handle.write(content)
                else:
                    handle.write(str(content))
        except OSError as exc:
            raise ToolExecutionError(f"Cannot write {path}: {exc}")
        return {"path": str(path), "bytes_written": path.stat().st_size, "mode": mode}


def suffix_is_csv(path: Path) -> bool:
    return path.suffix.lower() == ".csv"


class JsonWriteTool(BaseTool):
    name = "json_write"
    description = "Write a JSON document to a file, pretty-printed."
    primary_intents = ["files", "write"]
    secondary_intents = ["data"]
    required_inputs = ["path", "data"]
    parameters = {
        "path": {"type": "string", "description": "File to write."},
        "data": {"type": "object", "description": "JSON-serialisable data."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        path = resolve_safe_path(payload["path"])
        data = payload.get("data")
        if data is None:
            raise ToolValidationError("data is required.")
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError as exc:
                raise ToolValidationError(f"data is not valid JSON: {exc}")
        _ensure_parent(path)
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        return {"path": str(path), "bytes_written": path.stat().st_size}


class CsvWriteTool(BaseTool):
    name = "csv_write"
    description = "Write rows to a CSV file."
    primary_intents = ["files", "write", "data"]
    secondary_intents = ["excel"]
    required_inputs = ["path", "rows"]
    parameters = {
        "path": {"type": "string", "description": "CSV file to write."},
        "rows": {"type": "array", "description": "List of row lists."},
        "header": {"type": "array", "description": "Optional header row."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        path = resolve_safe_path(payload["path"])
        rows = payload.get("rows") or []
        if not isinstance(rows, list):
            raise ToolValidationError("rows must be a list of lists.")
        _ensure_parent(path)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        header = payload.get("header")
        if header:
            writer.writerow(header)
        for row in rows:
            writer.writerow(row if isinstance(row, (list, tuple)) else [row])
        path.write_text(buffer.getvalue(), encoding="utf-8")
        return {"path": str(path), "rows_written": len(rows)}


# --- Excel ------------------------------------------------------------------

class ExcelReadTool(BaseTool):
    name = "excel_read"
    description = ("Read a spreadsheet (.xlsx) and return its sheets and cell values. "
                   "Use sheet_name to read a single sheet and max_rows to limit output.")
    primary_intents = ["excel", "files", "read", "data"]
    secondary_intents = ["document", "analysis"]
    required_inputs = ["path"]
    parameters = {
        "path": {"type": "string", "description": "Spreadsheet to read."},
        "sheet_name": {"type": "string", "description": "Sheet to read; default all."},
        "max_rows": {"type": "integer", "description": "Maximum rows per sheet."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover
            raise ToolExecutionError(f"openpyxl is not installed: {exc}")

        path = resolve_safe_path(payload["path"])
        if not path.exists():
            raise ToolExecutionError(f"Spreadsheet not found: {path}")
        try:
            workbook = load_workbook(str(path), data_only=True, read_only=True)
        except Exception as exc:
            raise ToolExecutionError(f"Cannot open {path}: {exc}")

        limit = int(payload.get("max_rows") or 200)
        wanted = payload.get("sheet_name")
        sheets: Dict[str, Any] = {}
        for name in workbook.sheetnames:
            if wanted and name != wanted:
                continue
            sheet = workbook[name]
            rows = []
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                if index >= limit:
                    break
                rows.append(list(row))
            sheets[name] = {"rows": rows, "row_count": len(rows),
                            "column_count": sheet.max_column}
        workbook.close()
        return {"path": str(path), "sheet_names": list(sheets.keys()), "sheets": sheets}


class ExcelWriteTool(BaseTool):
    name = "excel_write"
    description = "Write rows into a spreadsheet (.xlsx), optionally to a named sheet."
    primary_intents = ["excel", "files", "write", "data"]
    secondary_intents = ["document"]
    required_inputs = ["path", "rows"]
    parameters = {
        "path": {"type": "string", "description": "Spreadsheet to write."},
        "rows": {"type": "array", "description": "List of row lists."},
        "header": {"type": "array", "description": "Optional header row."},
        "sheet_name": {"type": "string", "description": "Sheet to write; default Sheet."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        try:
            from openpyxl import Workbook
        except ImportError as exc:  # pragma: no cover
            raise ToolExecutionError(f"openpyxl is not installed: {exc}")

        path = resolve_safe_path(payload["path"])
        rows = payload.get("rows") or []
        if not isinstance(rows, list):
            raise ToolValidationError("rows must be a list of lists.")
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = payload.get("sheet_name") or "Sheet1"
        header = payload.get("header")
        if header:
            sheet.append(list(header))
        for row in rows:
            sheet.append(list(row) if isinstance(row, (list, tuple)) else [row])
        _ensure_parent(path)
        workbook.save(str(path))
        return {"path": str(path), "rows_written": len(rows),
                "sheet_name": sheet.title}


# --- PDF / DOCX -------------------------------------------------------------

class PdfReadTool(BaseTool):
    name = "pdf_read"
    description = "Extract text from a PDF document."
    primary_intents = ["pdf", "files", "read", "document"]
    secondary_intents = ["analysis"]
    required_inputs = ["path"]
    parameters = {
        "path": {"type": "string", "description": "PDF file to read."},
        "max_pages": {"type": "integer", "description": "Maximum pages to extract."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        path = resolve_safe_path(payload["path"])
        if not path.exists():
            raise ToolExecutionError(f"PDF not found: {path}")
        max_pages = int(payload.get("max_pages") or 20)
        text = ""
        pages = 0
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            pages = len(reader.pages)
            for page in reader.pages[:max_pages]:
                text += (page.extract_text() or "") + "\n"
        except ImportError:
            try:
                import pdfplumber

                with pdfplumber.open(str(path)) as pdf:
                    pages = len(pdf.pages)
                    for page in pdf.pages[:max_pages]:
                        text += (page.extract_text() or "") + "\n"
            except ImportError as exc:
                raise ToolExecutionError(f"No PDF library installed: {exc}")
        except Exception as exc:
            raise ToolExecutionError(f"Cannot read {path}: {exc}")
        return {"path": str(path), "page_count": pages,
                "extracted_pages": min(pages, max_pages), "text": text[:40000]}


class DocxWriteTool(BaseTool):
    name = "docx_write"
    description = ("Create a Word (.docx) document. Supply a title and a list of "
                   "paragraphs or section headings.")
    primary_intents = ["docx", "files", "write", "document"]
    secondary_intents = ["report"]
    required_inputs = ["path"]
    parameters = {
        "path": {"type": "string", "description": "Where to write the .docx file."},
        "title": {"type": "string", "description": "Document title."},
        "paragraphs": {"type": "array", "description": "Paragraph texts."},
        "sections": {"type": "array",
                     "description": "List of {heading, body} objects."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        try:
            from docx import Document
        except ImportError as exc:  # pragma: no cover
            raise ToolExecutionError(f"python-docx is not installed: {exc}")

        path = resolve_safe_path(payload["path"])
        if path.suffix.lower() != ".docx":
            path = path.with_suffix(".docx")
        document = Document()
        title = payload.get("title")
        if title:
            document.add_heading(str(title), level=0)
        for paragraph in payload.get("paragraphs") or []:
            document.add_paragraph(str(paragraph))
        for section in payload.get("sections") or []:
            if isinstance(section, dict):
                if section.get("heading"):
                    document.add_heading(str(section["heading"]), level=1)
                for line in section.get("body") or []:
                    document.add_paragraph(str(line))
            else:
                document.add_paragraph(str(section))
        _ensure_parent(path)
        document.save(str(path))
        return {"path": str(path), "bytes_written": path.stat().st_size}


class DocxReadTool(BaseTool):
    name = "docx_read"
    description = "Extract the text of a Word (.docx) document."
    primary_intents = ["docx", "files", "read", "document"]
    secondary_intents = ["analysis"]
    required_inputs = ["path"]
    parameters = {
        "path": {"type": "string", "description": "Word file to read."},
    }

    def execute(self, payload=None) -> Dict[str, Any]:
        payload = payload or {}
        try:
            from docx import Document
        except ImportError as exc:  # pragma: no cover
            raise ToolExecutionError(f"python-docx is not installed: {exc}")

        path = resolve_safe_path(payload["path"])
        if not path.exists():
            raise ToolExecutionError(f"Document not found: {path}")
        document = Document(str(path))
        paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
        return {"path": str(path), "paragraph_count": len(paragraphs),
                "text": "\n".join(paragraphs)[:40000]}


TOOLS = [
    FileReadTool,
    FileWriteTool,
    JsonWriteTool,
    CsvWriteTool,
    ExcelReadTool,
    ExcelWriteTool,
    PdfReadTool,
    DocxWriteTool,
    DocxReadTool,
]
