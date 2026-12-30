"""Structured PDF outline, page-range reader, scanned-page detector, and single-page PNG renderer."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional


def _pdf_page_cache_dir() -> Path:
    root = Path.home() / ".sam" / "media_cache" / "pdf_pages"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _has_pymupdf() -> bool:
    try:
        import fitz  # noqa: F401
        return True
    except Exception:
        return False


def inspect_pdf_outline(file_path: str) -> Dict[str, Any]:
    """Return compact PDF metadata, page count, TOC bookmarks, and 1-line preview per page."""
    p = Path(str(file_path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "remarks": f"PDF does not exist: '{file_path}'", "result": None}

    size_bytes = p.stat().st_size
    try:
        if _has_pymupdf():
            import fitz

            doc = fitz.open(str(p))
            try:
                page_count = doc.page_count
                meta = doc.metadata or {}
                toc_raw = doc.get_toc(simple=True) or []
                toc = [
                    {"level": int(it[0]), "title": str(it[1]).strip(), "page": int(it[2])}
                    for it in toc_raw[:80]
                ]
                page_previews: List[Dict[str, Any]] = []
                for idx in range(min(page_count, 100)):
                    page = doc.load_page(idx)
                    txt = (page.get_text("text") or "").strip()
                    first_line = next((ln.strip()[:120] for ln in txt.splitlines() if ln.strip()), "")
                    needs_ocr = len(txt) < 35 and len(page.get_images()) > 0
                    page_previews.append({
                        "page": idx + 1,
                        "chars": len(txt),
                        "needs_ocr": needs_ocr,
                        "preview": first_line or ("(Scanned/image page — render & inspect via inspect_media_notes)" if needs_ocr else "(Empty page)"),
                    })
            finally:
                doc.close()
        else:
            from pypdf import PdfReader

            reader = PdfReader(str(p))
            page_count = len(reader.pages)
            info = reader.metadata or {}
            meta = {k.lstrip("/").lower(): str(v) for k, v in info.items() if v is not None}
            toc = []
            page_previews = []
            for idx in range(min(page_count, 100)):
                txt = (reader.pages[idx].extract_text() or "").strip()
                first_line = next((ln.strip()[:120] for ln in txt.splitlines() if ln.strip()), "")
                needs_ocr = len(txt) < 35
                page_previews.append({
                    "page": idx + 1,
                    "chars": len(txt),
                    "needs_ocr": needs_ocr,
                    "preview": first_line or "(Low/no text — may be scanned image)",
                })

        lines = [
            f"PDF Outline: '{p.name}' ({page_count} pages, {size_bytes} bytes)",
        ]
        if meta.get("title"):
            lines.append(f"Title: {meta['title']}")
        if toc:
            lines.append("Table of Contents:")
            for item in toc[:30]:
                indent = "  " * max(0, item["level"] - 1)
                lines.append(f"  {indent}- {item['title']} (p.{item['page']})")
        lines.append("Pages:")
        for pp in page_previews[:60]:
            flag = " [SCANNED/IMAGE]" if pp["needs_ocr"] else f" [{pp['chars']} chars]"
            lines.append(f"  P{pp['page']}{flag}: {pp['preview']}")
        if page_count > 60:
            lines.append(f"  ... ({page_count - 60} more pages)")
        lines.append("\nTip: Call `read_file [path, start_page, end_page]` to extract text cleanly per page.")
        content = "\n".join(lines)
        return {
            "status": "success",
            "remarks": f"Outline of PDF '{p.name}' ({page_count} pages, {size_bytes} bytes).",
            "result": {
                "path": str(p),
                "file_name": p.name,
                "size_bytes": size_bytes,
                "total_pages": page_count,
                "mode": "pdf_outline",
                "metadata": meta,
                "toc": toc,
                "pages": page_previews,
                "content": content,
            },
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"Failed to inspect PDF '{p.name}': {exc}", "result": None}


def read_pdf_pages(
    file_path: str,
    start_page: Optional[int] = None,
    end_page: Optional[int] = None,
) -> Dict[str, Any]:
    """Extract clean text from a PDF page range (default 1-5), flagging scanned image pages cleanly."""
    p = Path(str(file_path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "remarks": f"PDF does not exist: '{file_path}'", "result": None}

    size_bytes = p.stat().st_size
    s_page = max(1, int(start_page or 1))
    e_page_req = int(end_page) if end_page is not None else (s_page + 4)

    try:
        pages_out: List[Dict[str, Any]] = []
        scanned_pages: List[int] = []
        rendered_hints: List[str] = []

        if _has_pymupdf():
            import fitz

            doc = fitz.open(str(p))
            try:
                total_pages = doc.page_count
                e_page = min(total_pages, max(s_page, min(e_page_req, s_page + 19)))
                for pno in range(s_page, e_page + 1):
                    page = doc.load_page(pno - 1)
                    txt = (page.get_text("text") or "").strip()
                    needs_ocr = len(txt) < 35 and len(page.get_images()) > 0
                    if needs_ocr:
                        scanned_pages.append(pno)
                        # Auto-render scanned page once so SAM can call inspect_media_notes directly
                        if len(rendered_hints) < 3:
                            out_png = _pdf_page_cache_dir() / f"{p.stem}_p{pno}.png"
                            pix = page.get_pixmap(dpi=150)
                            pix.save(str(out_png))
                            rendered_hints.append(str(out_png))
                    pages_out.append({
                        "page": pno,
                        "text": txt,
                        "needs_ocr": needs_ocr,
                    })
            finally:
                doc.close()
        else:
            from pypdf import PdfReader

            reader = PdfReader(str(p))
            total_pages = len(reader.pages)
            e_page = min(total_pages, max(s_page, min(e_page_req, s_page + 19)))
            for pno in range(s_page, e_page + 1):
                txt = (reader.pages[pno - 1].extract_text() or "").strip()
                needs_ocr = len(txt) < 35
                if needs_ocr:
                    scanned_pages.append(pno)
                pages_out.append({"page": pno, "text": txt, "needs_ocr": needs_ocr})

        chunks: List[str] = []
        for pg in pages_out:
            flag = " [SCANNED/LOW TEXT]" if pg["needs_ocr"] else ""
            chunks.append(f"=== PAGE {pg['page']} of {total_pages}{flag} ===\n{pg['text'] or '(No selectable text)'}")
        full_txt = "\n\n".join(chunks)
        if len(full_txt) > 9000:
            full_txt = full_txt[:9000] + "\n... (truncated — request a smaller page range)"
        if rendered_hints:
            full_txt += (
                "\n\n[SCANNED PAGE PNG READY — inspect directly via `inspect_media_notes`]:\n"
                + "\n".join(f"- {rp}" for rp in rendered_hints)
            )
        elif scanned_pages:
            full_txt += f"\n\n[NOTE]: Page(s) {scanned_pages} appear scanned or image-based."

        hint = (
            f" Showing pages {s_page}-{e_page} of {total_pages}. Pass start_page, end_page (or 'outline') for other pages."
            if e_page < total_pages
            else f" Showing pages {s_page}-{e_page} of {total_pages}."
        )
        return {
            "status": "success",
            "remarks": f"Read PDF '{p.name}' ({size_bytes} bytes).{hint}",
            "result": {
                "path": str(p),
                "file_name": p.name,
                "size_bytes": size_bytes,
                "total_pages": total_pages,
                "start_page": s_page,
                "end_page": e_page,
                "scanned_pages": scanned_pages,
                "rendered_pages": rendered_hints,
                "content": full_txt,
            },
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"Failed to read PDF '{p.name}': {exc}", "result": None}


def render_pdf_page_png(file_path: str, page_num: int = 1, dpi: int = 150, output_path: str = "") -> Optional[str]:
    """Render a single PDF page to PNG using PyMuPDF (fitz) when installed."""
    if not _has_pymupdf():
        return None
    import fitz

    p = Path(str(file_path or "").strip()).expanduser().resolve()
    if not p.exists():
        return None
    doc = fitz.open(str(p))
    try:
        idx = max(0, min(doc.page_count - 1, int(page_num or 1) - 1))
        page = doc.load_page(idx)
        out_p = Path(output_path).expanduser() if output_path else (_pdf_page_cache_dir() / f"{p.stem}_p{idx + 1}_{dpi}dpi.png")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        pix = page.get_pixmap(dpi=max(72, min(300, int(dpi or 150))))
        pix.save(str(out_p))
        return str(out_p.resolve())
    finally:
        doc.close()
