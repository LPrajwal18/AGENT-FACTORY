"""Read PDF, Word, Excel, CSV, Markdown, text and images; write text/CSV/Markdown/Excel/Word into the run workspace."""

from __future__ import annotations

import asyncio
import csv
import io
from pathlib import Path

from . import base
from .base import READ, SANDBOX, clip, in_workspace, settings, tool

TEXT = {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".xml", ".html", ".py", ".js", ".ts", ".sql", ".log"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def extract_text(path: Path) -> str:
    """Plain text of a supported file; also used by memory ingest."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    if ext == ".docx":
        import docx
        d = docx.Document(path)
        rows = ["\t".join(c.text for c in r.cells) for t in d.tables for r in t.rows]
        return "\n".join([p.text for p in d.paragraphs] + rows)
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        return "\n\n".join(f"# {ws.title}\n" + "\n".join("\t".join("" if v is None else str(v) for v in r)
                                                          for r in ws.iter_rows(values_only=True)) for ws in wb)
    if ext in IMAGES:
        from PIL import Image
        with Image.open(path) as im:  # shortcut: metadata only, add OCR/vision when a multimodal Message lands
            return f"[image {path.name} {im.width}x{im.height} {im.mode}]"
    if ext in TEXT or not ext:
        return path.read_text("utf-8", "replace")
    raise ValueError(f"unsupported file type {ext}")


def _readable(ctx, path: str) -> Path:
    """Workspace, `.local/uploads` and `tools.files.read_roots`; never the settings file."""
    p = Path(path)
    if not p.is_absolute():
        return in_workspace(ctx, path)
    p = p.resolve()
    roots = [Path(ctx.workspace), base.LOCAL_DIR / "uploads", *map(Path, settings().get("files", {}).get("read_roots", []))]
    if p.name == "settings.json" or not any(p.is_relative_to(r.resolve()) for r in roots):
        raise PermissionError(f"not readable: {path}")
    return p


@tool("file_read", "Read a file as text (PDF, DOCX, XLSX, CSV, Markdown, text, images as metadata). "
      "Relative paths are in the run workspace.",
      {"path": {"type": "string"}, "max_chars": {"type": "integer", "default": 20000}}, READ, ["path"])
async def file_read(args, ctx):
    return clip(await asyncio.to_thread(extract_text, _readable(ctx, args["path"])), int(args.get("max_chars", 20_000)))


@tool("file_list", "List files under a workspace directory.", {"path": {"type": "string", "default": "."}}, READ, [])
async def file_list(args, ctx):
    root = in_workspace(ctx, args.get("path", "."))
    return "\n".join(str(p.relative_to(root)) for p in sorted(root.rglob("*")) if p.is_file())[:20_000] or "empty"


@tool("file_write", "Write a file into the run workspace. .xlsx/.csv take `rows` (list of lists, first row header); "
      ".docx takes `content` (one paragraph per line, '# ' for headings); anything else writes `content` as text.",
      {"path": {"type": "string"}, "content": {"type": "string"}, "rows": {"type": "array", "items": {"type": "array"}}},
      SANDBOX, ["path"])
async def file_write(args, ctx):
    p = in_workspace(ctx, args["path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    ext, rows, content = p.suffix.lower(), args.get("rows"), args.get("content", "")
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.Workbook()
        for r in rows or []:
            wb.active.append(r)
        wb.save(p)
    elif ext == ".docx":
        import docx
        d = docx.Document()
        for line in content.splitlines():
            h = len(line) - len(line.lstrip("#"))
            if h and line[h:h + 1] == " ":
                d.add_heading(line[h:].strip(), min(h, 9))
            else:
                d.add_paragraph(line)
        d.save(p)
    elif ext == ".csv" and rows is not None:
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        p.write_text(buf.getvalue())
    else:
        p.write_text(content)
    return f"wrote {p.relative_to(Path(ctx.workspace).resolve())} ({p.stat().st_size} bytes)"


TOOLS = [file_read, file_list, file_write]
