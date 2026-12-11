"""Multi-format document parser with automatic scanned-PDF OCR fallback."""
from __future__ import annotations

import csv
import io
import ipaddress
import mimetypes
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import pymupdf as fitz  # PyMuPDF
import httpx
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from . import ocr


@dataclass
class ParsedSegment:
    page_no: int
    section_title: str
    text: str
    source_type: str = "text"  # "text" | "ocr"


@dataclass
class ExtractedImage:
    page_no: int
    image_bytes: bytes
    mime_type: str
    width: int
    height: int
    ocr_text: str = ""


def _decode_text_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_txt_or_md(path: Path) -> list[ParsedSegment]:
    text = _decode_text_bytes(path.read_bytes()).strip()
    return [ParsedSegment(page_no=1, section_title="", text=text, source_type="text")] if text else []


def _parse_docx(path: Path) -> list[ParsedSegment]:
    doc = DocxDocument(str(path))
    blocks: list[str] = []
    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name or "").lower() if para.style else ""
            if "heading 1" in style_name or style_name == "title":
                blocks.append(f"# {text}")
            elif "heading 2" in style_name:
                blocks.append(f"## {text}")
            elif "heading 3" in style_name:
                blocks.append(f"### {text}")
            else:
                blocks.append(text)
        elif isinstance(child, CT_Tbl):
            table = Table(child, doc)
            rows = []
            for r in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in r.cells]
                rows.append("| " + " | ".join(cells) + " |")
            if rows:
                if len(rows) > 1:
                    col_cnt = len(table.rows[0].cells)
                    sep = "| " + " | ".join(["---"] * col_cnt) + " |"
                    rows.insert(1, sep)
                blocks.append("\n".join(rows))
    joined = "\n\n".join(blocks).strip()
    return [ParsedSegment(page_no=1, section_title="", text=joined, source_type="text")] if joined else []


def _parse_xlsx(path: Path) -> list[ParsedSegment]:
    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    segments: list[ParsedSegment] = []
    try:
        for idx, name in enumerate(wb.sheetnames, start=1):
            ws = wb[name]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                continue
            headers = [str(h).strip() if h is not None else "" for h in rows[0]]
            lines: list[str] = []
            for row in rows[1:]:
                vals = [str(v).strip() if v is not None else "" for v in row]
                if not any(vals):
                    continue
                if any(headers):
                    pairs = [f"{headers[i] or f'列{i+1}'}: {vals[i]}" for i in range(min(len(headers), len(vals))) if vals[i]]
                    if pairs:
                        lines.append("；".join(pairs))
                else:
                    lines.append(" | ".join(v for v in vals if v))
            if lines:
                segments.append(
                    ParsedSegment(
                        page_no=idx,
                        section_title=f"工作表：{name}",
                        text=f"## {name}\n" + "\n".join(lines),
                        source_type="text",
                    )
                )
    finally:
        wb.close()
    return segments


def _parse_csv(path: Path) -> list[ParsedSegment]:
    text = _decode_text_bytes(path.read_bytes())
    reader = list(csv.reader(text.splitlines()))
    if not reader:
        return []
    headers = [h.strip() for h in reader[0]]
    lines: list[str] = []
    for row in reader[1:]:
        vals = [v.strip() for v in row]
        if not any(vals):
            continue
        if any(headers):
            pairs = [f"{headers[i] or f'列{i+1}'}: {vals[i]}" for i in range(min(len(headers), len(vals))) if vals[i]]
            if pairs:
                lines.append("；".join(pairs))
        else:
            lines.append(" | ".join(v for v in vals if v))
    joined = "\n".join(lines).strip()
    return [ParsedSegment(page_no=1, section_title="", text=joined, source_type="text")] if joined else []


def _parse_pptx(path: Path) -> list[ParsedSegment]:
    prs = Presentation(str(path))
    segments: list[ParsedSegment] = []
    for idx, slide in enumerate(prs.slides, start=1):
        parts: list[str] = []
        title = ""
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    if not title and shape == getattr(slide.shapes, "title", None):
                        title = txt
                    parts.append(txt)
            elif shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))
        if parts:
            segments.append(
                ParsedSegment(
                    page_no=idx,
                    section_title=title or f"第 {idx} 页",
                    text="\n".join(parts),
                    source_type="text",
                )
            )
    return segments


def _parse_html_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines()]
    return "\n".join(line for line in lines if line)


def _parse_pdf(
    path: Path,
    ocr_engine: str,
    vlm_model_cfg: dict[str, Any] | None,
    progress_cb: Callable[[str, int], None] | None = None,
) -> tuple[list[ParsedSegment], int]:
    segments: list[ParsedSegment] = []
    ocr_pages = 0
    doc = fitz.open(str(path))
    try:
        total = len(doc)
        for idx in range(total):
            page = doc[idx]
            page_no = idx + 1
            raw_text = (page.get_text("text") or "").strip()
            if len(raw_text) >= 30 or ocr_engine == "disabled":
                if raw_text:
                    segments.append(ParsedSegment(page_no=page_no, section_title="", text=raw_text, source_type="text"))
            else:
                if progress_cb:
                    progress_cb(f"OCR 识别第 {page_no}/{total} 页", ocr_pages)
                pix = page.get_pixmap(dpi=200, alpha=False)
                img_bytes = pix.tobytes("png")
                ocr_text = ocr.run_ocr(img_bytes, ocr_engine=ocr_engine, vlm_model_cfg=vlm_model_cfg, mime_type="image/png").strip()
                if ocr_text:
                    ocr_pages += 1
                    segments.append(ParsedSegment(page_no=page_no, section_title="", text=ocr_text, source_type="ocr"))
                elif raw_text:
                    segments.append(ParsedSegment(page_no=page_no, section_title="", text=raw_text, source_type="text"))
    finally:
        doc.close()
    return segments, ocr_pages


def _parse_image(
    path: Path,
    ocr_engine: str,
    vlm_model_cfg: dict[str, Any] | None,
) -> tuple[list[ParsedSegment], int]:
    if ocr_engine == "disabled":
        raise ValueError("当前知识库已关闭 OCR，无法解析纯图片文件。")
    mime, _ = mimetypes.guess_type(str(path))
    text = ocr.run_ocr(path.read_bytes(), ocr_engine=ocr_engine, vlm_model_cfg=vlm_model_cfg, mime_type=mime or "image/png").strip()
    if not text:
        return [], 1
    return [ParsedSegment(page_no=1, section_title="图片识别内容", text=text, source_type="ocr")], 1


def _inspect_image_dims(image_bytes: bytes) -> tuple[int, int]:
    try:
        with Image.open(io.BytesIO(image_bytes)) as im:
            return int(im.width), int(im.height)
    except Exception:
        return 0, 0


def _extract_docx_images(path: Path) -> list[ExtractedImage]:
    out: list[ExtractedImage] = []
    doc = DocxDocument(str(path))
    seen: set[bytes] = set()
    for part in doc.part.related_parts.values():
        ct = getattr(part, "content_type", "") or ""
        if not ct.startswith("image/"):
            continue
        blob = getattr(part, "blob", b"")
        if not blob or blob in seen:
            continue
        seen.add(blob)
        w, h = _inspect_image_dims(blob)
        if w >= 64 and h >= 64:
            out.append(ExtractedImage(page_no=1, image_bytes=blob, mime_type=ct, width=w, height=h))
        if len(out) >= 30:
            break
    return out


def _extract_pptx_images(path: Path) -> list[ExtractedImage]:
    out: list[ExtractedImage] = []
    prs = Presentation(str(path))
    for idx, slide in enumerate(prs.slides, start=1):
        for shape in slide.shapes:
            if hasattr(shape, "image"):
                try:
                    blob = shape.image.blob
                    ct = shape.image.content_type or "image/png"
                except Exception:
                    continue
                w, h = _inspect_image_dims(blob)
                if w >= 64 and h >= 64:
                    out.append(ExtractedImage(page_no=idx, image_bytes=blob, mime_type=ct, width=w, height=h))
                if len(out) >= 30:
                    return out
    return out


def _extract_pdf_images(path: Path) -> list[ExtractedImage]:
    out: list[ExtractedImage] = []
    doc = fitz.open(str(path))
    seen_xrefs: set[int] = set()
    try:
        for idx in range(len(doc)):
            page = doc[idx]
            for img_info in page.get_images(full=True):
                xref = int(img_info[0])
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                try:
                    info = doc.extract_image(xref)
                except Exception:
                    continue
                blob = info.get("image") or b""
                ext = (info.get("ext") or "png").lower()
                w = int(info.get("width") or 0)
                h = int(info.get("height") or 0)
                if not blob or w < 64 or h < 64:
                    continue
                mime = f"image/{'jpeg' if ext == 'jpg' else ext}"
                out.append(ExtractedImage(page_no=idx + 1, image_bytes=blob, mime_type=mime, width=w, height=h))
                if len(out) >= 30:
                    return out
    finally:
        doc.close()
    return out


def parse_file_with_images(
    path: Path,
    file_ext: str,
    ocr_engine: str = "rapidocr",
    vlm_model_cfg: dict[str, Any] | None = None,
    progress_cb: Callable[[str, int], None] | None = None,
) -> tuple[list[ParsedSegment], int, list[ExtractedImage]]:
    """Parse file into segments AND extract embedded images for multimodal gallery."""
    ext = file_ext.lower()
    segments, ocr_pages = parse_file(
        path,
        file_ext=ext,
        ocr_engine=ocr_engine,
        vlm_model_cfg=vlm_model_cfg,
        progress_cb=progress_cb,
    )
    images: list[ExtractedImage] = []
    if ext == ".pdf":
        images = _extract_pdf_images(path)
    elif ext == ".docx":
        images = _extract_docx_images(path)
    elif ext == ".pptx":
        images = _extract_pptx_images(path)
    elif ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        raw = path.read_bytes()
        w, h = _inspect_image_dims(raw)
        mime, _ = mimetypes.guess_type(str(path))
        ocr_txt = "\n".join(s.text for s in segments)
        images = [ExtractedImage(page_no=1, image_bytes=raw, mime_type=mime or "image/png", width=w, height=h, ocr_text=ocr_txt)]

    # Run OCR on extracted document images if enabled and not yet OCR'd
    if images and ocr_engine != "disabled":
        for img in images:
            if not img.ocr_text:
                try:
                    img.ocr_text = ocr.run_ocr(img.image_bytes, ocr_engine=ocr_engine, vlm_model_cfg=vlm_model_cfg, mime_type=img.mime_type).strip()
                except Exception:
                    img.ocr_text = ""

    return segments, ocr_pages, images


def parse_file(
    path: Path,
    file_ext: str,
    ocr_engine: str = "rapidocr",
    vlm_model_cfg: dict[str, Any] | None = None,
    progress_cb: Callable[[str, int], None] | None = None,
) -> tuple[list[ParsedSegment], int]:
    """Parse a local file into ordered segments and return (segments, ocr_pages_count)."""
    ext = file_ext.lower()
    if ext in (".txt", ".md", ".markdown"):
        return _parse_txt_or_md(path), 0
    if ext == ".docx":
        return _parse_docx(path), 0
    if ext == ".doc":
        raise ValueError("暂不支持旧版二进制 .doc 格式，请先另存为 .docx 或 .pdf 后上传。")
    if ext == ".xlsx":
        return _parse_xlsx(path), 0
    if ext == ".xls":
        raise ValueError("暂不支持旧版 .xls 格式，请先另存为 .xlsx 或 .csv 后上传。")
    if ext == ".csv":
        return _parse_csv(path), 0
    if ext == ".pptx":
        return _parse_pptx(path), 0
    if ext in (".html", ".htm"):
        txt = _parse_html_text(_decode_text_bytes(path.read_bytes()))
        return ([ParsedSegment(page_no=1, section_title="", text=txt, source_type="text")] if txt else []), 0
    if ext == ".pdf":
        return _parse_pdf(path, ocr_engine=ocr_engine, vlm_model_cfg=vlm_model_cfg, progress_cb=progress_cb)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        return _parse_image(path, ocr_engine=ocr_engine, vlm_model_cfg=vlm_model_cfg)
    raise ValueError(f"不支持的文件格式：{ext}")


def _assert_safe_public_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("请输入有效的 http/https 网页地址。")
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("禁止抓取本机回环地址。")
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise ValueError("禁止抓取内网或保留地址。")
    except socket.gaierror as exc:
        raise ValueError(f"无法解析域名：{host}") from exc


def fetch_url_content(url: str, timeout: float = 20.0) -> tuple[str, str]:
    """Fetch public web page and return (extracted_title, clean_text)."""
    _assert_safe_public_url(url)
    with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "UniversityPartyAI/1.0"}) as client:
        resp = client.get(url)
        if resp.status_code >= 400:
            raise ValueError(f"网页抓取失败（HTTP {resp.status_code}）。")
        soup = BeautifulSoup(resp.text, "html.parser")
        title = soup.title.string.strip() if soup.title and soup.title.string else ""
        text = _parse_html_text(resp.text)
        if not text:
            raise ValueError("网页未提取到有效正文内容。")
        return title[:200], text
