"""PDF -> per-page Markdown, converted once per file (cached by sha256 next to the page cache).

Docling (layout model + TableFormer, OCR through the local tesseract CLI) when it is installed and CONVERTER=docling;
otherwise PyMuPDF text + PyMuPDF table detection (tables rendered as Markdown) + local tesseract for pages without a
text layer. Pages Docling returns empty are filled from the PyMuPDF path, so nothing is lost on scanned or odd pages.
No page image ever leaves the machine."""
import json
import os
import time

import fitz

from . import config

CONVERT_VERSION = 1
LABEL_SKIP = {"page_header", "page_footer", "picture", "chart"}


def docling_available() -> bool:
    if config.CONVERTER != "docling":
        return False
    try:
        import importlib
        importlib.import_module("docling.document_converter")
        return True
    except Exception:
        return False


def _cache_file(sha, converter):
    return os.path.join(config.CACHE_DIR, sha, f"convert_{converter}_v{CONVERT_VERSION}.json")


def load_cached(sha):
    for conv in ("docling", "pymupdf"):
        if conv == "docling" and not docling_available():
            continue
        try:
            with open(_cache_file(sha, conv), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return None


def _save(sha, data):
    path = _cache_file(sha, data["converter"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)
    from . import storage
    storage.publish(path)


# ---------- PyMuPDF path ----------

def _ocr_text(page):
    return page.get_text(textpage=page.get_textpage_ocr(full=True, dpi=200))


def pymupdf_page(page, tables=True):
    """Markdown for one page: text blocks in reading order with detected tables as Markdown tables."""
    items, boxes = [], []
    if tables:
        try:
            for t in page.find_tables().tables:
                md = t.to_markdown().strip()
                if md and t.row_count >= 2:
                    boxes.append(fitz.Rect(t.bbox))
                    items.append((t.bbox[1], t.bbox[0], md))
        except Exception:
            boxes, items = [], []
    for b in page.get_text("blocks"):
        if b[6] != 0 or not b[4].strip():
            continue
        r = fitz.Rect(b[:4])
        if any(r.intersects(x) and (r & x).get_area() > 0.5 * r.get_area() for x in boxes):
            continue
        items.append((b[1], b[0], b[4].strip()))
    items.sort(key=lambda i: (round(i[0], 0), i[1]))
    return "\n\n".join(i[2] for i in items)


def convert_pymupdf(doc, raw, progress=None):
    pages, ocr = [], 0
    for i, page in enumerate(doc):
        text = raw[i]
        if len(text.strip()) < 40 and config.OCR_ENABLED and ocr < config.OCR_MAX_PAGES and (page.get_images() or page.get_drawings()):
            try:
                text = _ocr_text(page) or text
                raw[i] = text
                ocr += 1
            except Exception:
                pass
            pages.append(text)
        else:
            pages.append(pymupdf_page(page))
        if progress and i % 25 == 0:
            progress(i, len(doc), "pymupdf")
    return pages, ocr


# ---------- Docling path ----------

def _docling_converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (AcceleratorOptions, PdfPipelineOptions, TableFormerMode,
                                                    TesseractCliOcrOptions)
    from docling.document_converter import DocumentConverter, PdfFormatOption
    opts = PdfPipelineOptions()
    opts.do_ocr = config.DOCLING_OCR
    if config.DOCLING_OCR:
        opts.ocr_options = TesseractCliOcrOptions(lang=["eng"])
    opts.do_table_structure = True
    opts.table_structure_options.mode = TableFormerMode.FAST if config.DOCLING_TABLE_MODE == "fast" else TableFormerMode.ACCURATE
    opts.accelerator_options = AcceleratorOptions(num_threads=config.DOCLING_THREADS, device="cpu")
    opts.generate_page_images = opts.generate_picture_images = False
    if config.DOCLING_ARTIFACTS_PATH:
        opts.artifacts_path = config.DOCLING_ARTIFACTS_PATH
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})


def _item_markdown(item, level, ddoc):
    label = str(getattr(item.label, "value", item.label))
    if label in LABEL_SKIP:
        return None, None
    if label == "table":
        try:
            return item.export_to_markdown(doc=ddoc), None
        except TypeError:
            return item.export_to_markdown(), None
    text = (getattr(item, "text", "") or "").strip()
    if not text:
        return None, None
    if label in ("section_header", "title"):
        lvl = getattr(item, "level", None) or (0 if label == "title" else level or 1)
        return "#" * min(6, lvl + 1) + " " + text, (int(lvl), text)
    if label == "list_item":
        return "- " + text, None
    return text, None


def convert_docling(path, n, progress=None):
    """Docling over page batches (bounded RAM). Returns (pages_md, headings, tables)."""
    conv = _docling_converter()
    pages, headings, tables = [[] for _ in range(n)], [], 0
    step = max(1, config.DOCLING_BATCH_PAGES)
    for a in range(1, n + 1, step):
        b = min(n, a + step - 1)
        res = conv.convert(path, page_range=(a, b), raises_on_error=False)
        ddoc = res.document
        for item, level in ddoc.iterate_items():
            prov = getattr(item, "prov", None) or []
            if not prov:
                continue
            p = prov[0].page_no
            if not (1 <= p <= n):
                continue
            md, head = _item_markdown(item, level, ddoc)
            if md:
                pages[p - 1].append(md)
                tables += md.startswith("|")
            if head:
                headings.append([head[0], head[1], p])
        if progress:
            progress(b, n, "docling")
    return ["\n\n".join(x) for x in pages], headings, tables


def convert(path, sha, progress=None):
    """Per-page Markdown for a PDF, cached per file hash. progress(done, total, converter)."""
    cached = load_cached(sha)
    if cached:
        return cached
    t0 = time.time()
    doc = fitz.open(path)
    n = len(doc)
    raw = [p.get_text() for p in doc]
    converter, headings, tables, error, fallback_pages = "pymupdf", [], 0, None, []
    pages = None
    if docling_available():
        try:
            pages, headings, tables = convert_docling(path, n, progress)
            converter = "docling"
        except Exception as e:  # model files missing, OOM in a batch, ... -> local fallback
            error = f"{type(e).__name__}: {str(e)[:200]}"
            pages = None
    ocr = 0
    if pages is None:
        pages, ocr = convert_pymupdf(doc, raw, progress)
        tables = sum(p.count("\n|---") + p.count("\n|:--") for p in pages)
    else:  # fill pages Docling returned empty (no text layer it could read) from PyMuPDF/tesseract
        for i, md in enumerate(pages):
            if len(md.strip()) < 40:
                page = doc[i]
                alt = raw[i]
                if len(alt.strip()) < 40 and config.OCR_ENABLED and ocr < config.OCR_MAX_PAGES and (page.get_images() or page.get_drawings()):
                    try:
                        alt = _ocr_text(page) or alt
                        raw[i] = alt
                        ocr += 1
                    except Exception:
                        pass
                if len(alt.strip()) > len(md.strip()):
                    pages[i] = pymupdf_page(page) if raw[i] == alt and len(alt.strip()) >= 40 else alt
                    fallback_pages.append(i + 1)
    data = {"version": CONVERT_VERSION, "converter": converter, "pages": pages, "raw": raw, "headings": headings,
            "tables": tables, "ocr_pages": ocr, "fallback_pages": fallback_pages, "error": error,
            "seconds": round(time.time() - t0, 1)}
    _save(sha, data)
    return data
