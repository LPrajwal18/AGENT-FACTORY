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
INGESTABLE = TEXT | IMAGES | {".pdf", ".docx", ".xlsx", ".xlsm"}


_ocr = None


def ocr(image) -> str:
    """Local OCR (RapidOCR, ONNX models bundled in the wheel). `image` is a path or encoded image bytes."""
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    result, _ = _ocr(image)
    lines: list[list] = []  # [center_y, height, [(x, text)]]
    for box, text, _score in sorted(result or [], key=lambda r: r[0][0][1]):
        ys = [p[1] for p in box]
        cy, h = sum(ys) / 4, max(ys) - min(ys)
        line = next((ln for ln in lines if abs(ln[0] - cy) < max(ln[1], h) / 2), None)
        if line is None:
            lines.append(line := [cy, h, []])
        line[2].append((box[0][0], text))
    return "\n".join(" ".join(t for _, t in sorted(ln[2])) for ln in lines)


def extract_text(path: Path) -> str:
    """Plain text of a supported file; also used by memory ingest."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        # pages without a text layer are scans: OCR their images
        return "\n\n".join(p.extract_text() or "\n".join(ocr(i.data) for i in p.images) for p in PdfReader(path).pages)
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
        with Image.open(path) as im:
            head = f"[image {path.name} {im.width}x{im.height}]"
        return f"{head}\n{ocr(str(path))}".strip()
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


@tool("file_read", "Read a file as text (PDF incl. scanned, DOCX, XLSX, CSV, Markdown, text, images via OCR). "
      "Relative paths are in the run workspace.",
      {"path": {"type": "string"}, "max_chars": {"type": "integer", "default": 20000}}, READ, ["path"])
async def file_read(args, ctx):
    return clip(await asyncio.to_thread(extract_text, _readable(ctx, args["path"])), int(args.get("max_chars", 20_000)))


@tool("file_list", "List files under a workspace directory.", {"path": {"type": "string", "default": "."}}, READ, [])
async def file_list(args, ctx):
    root = in_workspace(ctx, args.get("path", "."))
    return "\n".join(str(p.relative_to(root)) for p in sorted(root.rglob("*")) if p.is_file())[:20_000] or "empty"


def _lines(content: str):
    """(heading level or 0, text) per line; '# ' style headings."""
    for line in content.splitlines():
        h = len(line) - len(line.lstrip("#"))
        yield (h, line[h:].strip()) if h and line[h:h + 1] == " " else (0, line)


DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def _pdf(p: Path, content: str, rows) -> None:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    if DEJAVU.exists():
        pdf.add_font("body", "", str(DEJAVU))
        pdf.add_font("body", "B", str(DEJAVU.with_name("DejaVuSans-Bold.ttf")))  # table headings are bold
        font = "body"
    else:  # core fonts are latin-1 only
        font, content = "helvetica", content.encode("latin-1", "replace").decode("latin-1")
    for h, line in _lines(content):
        pdf.set_font(font, size=max(20 - 3 * h, 13) if h else 11)
        pdf.multi_cell(0, 8 if h else 6, line, new_x="LMARGIN", new_y="NEXT")
    if rows:
        pdf.set_font(font, size=9)
        with pdf.table() as t:
            for r in rows:
                cells = t.row()
                for v in r:
                    cells.cell("" if v is None else str(v))
    pdf.output(str(p))



def expand_newlines(content: str) -> str:
    """Models often put literal \n sequences in file_write content; expand when they dominate."""
    if not isinstance(content, str) or not content:
        return content if isinstance(content, str) else ""
    esc, real = content.count('\\n'), content.count('\n')
    if esc >= 2 and real <= max(1, esc // 4):
        return (content.replace('\\n', '\n').replace('\\t', '\t').replace('\\r', '\r'))
    return content


@tool("file_write", "Write a file into the run workspace. .xlsx/.csv take `rows` (list of lists, first row header); "
      ".docx/.pdf take `content` (one paragraph per line, '# ' for headings; .pdf also renders `rows` as a table); "
      "anything else writes `content` as text.",
      {"path": {"type": "string"}, "content": {"type": "string"}, "rows": {"type": "array", "items": {"type": "array"}}},
      SANDBOX, ["path"])
async def file_write(args, ctx):
    p = in_workspace(ctx, args["path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    ext, rows, content = p.suffix.lower(), args.get("rows"), expand_newlines(args.get("content", "") or "")
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.Workbook()
        for r in rows or []:
            wb.active.append(r)
        wb.save(p)
    elif ext == ".docx":
        import docx
        d = docx.Document()
        for h, line in _lines(content):
            if h:
                d.add_heading(line, min(h, 9))
            else:
                d.add_paragraph(line)
        d.save(p)
    elif ext == ".pdf":
        _pdf(p, content, rows)
    elif ext == ".csv" and rows is not None:
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        p.write_text(buf.getvalue())
    else:
        p.write_text(content)
    return f"wrote {p.relative_to(Path(ctx.workspace).resolve())} ({p.stat().st_size} bytes)"


TOOLS = [file_read, file_list, file_write]
