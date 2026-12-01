"""Hybrid document extraction for CSV, Excel, digital PDFs, scanned bills, and handwritten slips."""

import base64
import calendar
import csv
import logging
import re
from datetime import date, datetime
from io import BytesIO, StringIO
from math import isfinite

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ROWS = 5000
MAX_PDF_PAGES = 20

IMAGE_MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

HEADER_ALIASES = {
    "medicine_name": {"medicine", "medicinename", "productname", "product", "item", "itemname", "drug", "description", "particulars", "goodsname", "itemdescription"},
    "brand_name": {"brand", "brandname"},
    "company": {"company", "manufacturer", "mfr", "mfgby", "make"},
    "batch_no": {"batchno", "batchnumber", "batch", "lotno", "lotnumber", "lot"},
    "manufacturing_date": {"manufacturingdate", "mfgdate", "mfg", "manufacturedate"},
    "expiry_date": {"expirydate", "expiry", "expdate", "exp"},
    "quantity": {"quantity", "qty", "units", "packqty", "packs", "pcs"},
    "free_qty": {"free", "freeqty", "bonus", "sch"},
    "price": {"price", "unitprice", "ptr", "rate", "purchaserate", "unitrate", "mrp"},
    "threshold_qty": {"thresholdqty", "threshold", "reorderlevel"},
    "hsn": {"hsn", "hsncode"},
    "o_mrp": {"omrp", "originalmrp"},
    "mrp": {"mrp", "printedmrp"},
    "purchase_rate": {"purchaserate", "cost", "costprice", "buyrate", "netrate"},
    "rate": {"rate", "ptr", "unitrate", "salerate", "price"},
    "sgst_percent": {"sgst", "sgstpercent"},
    "cgst_percent": {"cgst", "cgstpercent"},
    "shelf_section": {"shelf", "shelfsection", "rack", "racksection"},
}

_SKIP_ROW_TOKENS = {
    "total", "subtotal", "grandtotal", "taxablevalue", "continued", "medicinename", "productname", "particulars", "description",
}


class ExtractedLineItem(BaseModel):
    medicine_name: str = Field(description="Medicine name including dosage strength if shown, e.g. 'Paracetamol 500 mg'.")
    brand_name: str | None = Field(default=None, description="Brand name if distinct from medicine/generic name, e.g. 'Crocin'.")
    company: str | None = Field(default=None, description="Manufacturer or brand owner if shown.")
    power_or_volume: str | None = Field(default=None, description="Strength or pack size if written separately, e.g. '500 mg', '60 ml'.")
    batch_no: str | None = Field(default=None, description="Batch or lot number if present; null if omitted.")
    manufacturing_date: str | None = Field(default=None, description="Manufacturing date formatted YYYY-MM-DD or MM/YYYY if present.")
    expiry_date: str | None = Field(default=None, description="Expiry date formatted YYYY-MM-DD or MM/YYYY if present; null if omitted.")
    quantity: int = Field(description="Purchased/received positive integer quantity.")
    free_qty: int = Field(default=0, description="Free/scheme integer quantity if listed separately; 0 otherwise.")
    price: float | None = Field(default=None, description="Unit price/rate if printed; null if omitted.")
    mrp: float | None = Field(default=None, description="MRP if printed.")
    purchase_rate: float | None = Field(default=None, description="Purchase/cost rate if printed.")
    rate: float | None = Field(default=None, description="Sale rate / PTR if printed.")
    hsn: str | None = Field(default=None, description="HSN code if printed.")
    sgst_percent: float = Field(default=0.0, description="SGST percentage if printed; 0 if absent.")
    cgst_percent: float = Field(default=0.0, description="CGST percentage if printed; 0 if absent.")
    shelf_section: str | None = Field(default=None, description="Rack/shelf section if written.")
    confidence: float = Field(default=0.9, description="Estimated extraction confidence from 0.0 to 1.0.")


class ExtractedDocumentSchema(BaseModel):
    supplier_name: str | None = Field(default=None, description="Supplier/distributor name if shown at the top of the bill.")
    document_number: str | None = Field(default=None, description="Invoice/challan/slip number if shown.")
    items: list[ExtractedLineItem] = Field(default_factory=list, description="Extracted medicine stock line items.")


def _number(value, default=None):
    if value is None or str(value).strip() == "":
        return default
    match = re.search(r"-?\d+(?:[.,]\d+)*", str(value).replace("\u00a0", " "))
    if not match:
        return default
    try:
        parsed = float(match.group(0).replace(",", ""))
        return parsed if isfinite(parsed) else default
    except ValueError:
        return default


def parse_flexible_date(value, end_of_month=False):
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%m/%Y", "%m/%y", "%m-%Y", "%m-%y"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            if fmt in ("%m/%Y", "%m/%y", "%m-%Y", "%m-%y") and end_of_month:
                return date(parsed.year, parsed.month, calendar.monthrange(parsed.year, parsed.month)[1])
            return parsed
        except ValueError:
            continue
    return None


def _normalized_header(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def detect_upload_format(filename: str, content_type: str | None, raw: bytes) -> tuple[str, str]:
    """Identify upload format from filename, MIME type, and file header bytes."""
    fname = (filename or "").lower().strip()
    ctype = (content_type or "").lower().split(";")[0].strip()

    if fname.endswith(".pdf") or ctype == "application/pdf" or raw.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if fname.endswith(".xlsx") or ctype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
        return "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    for ext, mime in IMAGE_MIME_BY_EXT.items():
        if fname.endswith(ext):
            return "image", mime
    if ctype in IMAGE_MIME_BY_EXT.values():
        return "image", ctype
    if raw.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image", "image/webp"
    return "csv", "text/csv"


def _header_map(header):
    mapping = {}
    for index, label in enumerate(header):
        token = _normalized_header(label)
        for field, aliases in HEADER_ALIASES.items():
            if token in aliases and field not in mapping:
                mapping[field] = index
    return mapping


def _build_row(
    line: int,
    *,
    medicine_name: str,
    brand_name: str = "",
    company: str = "",
    power_or_volume: str = "",
    price=None,
    threshold_qty: int = 10,
    batch_no: str = "",
    manufacturing_date: str = "",
    expiry_date: str = "",
    quantity: int = 1,
    hsn: str = "",
    o_mrp=None,
    mrp=None,
    purchase_rate=None,
    rate=None,
    sgst_percent=0,
    cgst_percent=0,
    shelf_section: str = "",
    confidence: float = 1.0,
):
    effective_price = _number(price, _number(rate, _number(mrp, _number(purchase_rate, 0))))
    if effective_price is None or effective_price < 0:
        effective_price = 0
    return {
        "line": line,
        "medicine_name": medicine_name,
        "brand_name": brand_name.strip(),
        "company": (company or brand_name).strip(),
        "power_or_volume": power_or_volume.strip(),
        "price": effective_price,
        "threshold_qty": max(0, int(threshold_qty)),
        "batch_no": re.sub(r"\s+", "", batch_no or ""),
        "manufacturing_date": manufacturing_date,
        "expiry_date": expiry_date,
        "quantity": int(quantity),
        "hsn": hsn.strip(),
        "o_mrp": _number(o_mrp),
        "mrp": _number(mrp),
        "purchase_rate": _number(purchase_rate),
        "rate": _number(rate),
        "sgst_percent": _number(sgst_percent, 0),
        "cgst_percent": _number(cgst_percent, 0),
        "shelf_section": shelf_section.strip(),
        "confidence": float(confidence),
    }


def _table_rows(table):
    if not table:
        return []
    header_index, mapping = None, {}
    for i, row in enumerate(table[:6]):
        candidate = _header_map(row)
        if "medicine_name" in candidate and "quantity" in candidate:
            header_index, mapping = i, candidate
            break
    if header_index is None:
        return []
    parsed = []
    for line, cells in enumerate(table[header_index + 1:], start=header_index + 2):
        if not cells or len([c for c in cells if str(c or "").strip()]) < 2:
            continue
        value = lambda field: cells[mapping[field]] if field in mapping and mapping[field] < len(cells) else ""
        name = re.sub(r"\s+", " ", str(value("medicine_name") or "")).strip()
        if not name or _normalized_header(name) in _SKIP_ROW_TOKENS:
            continue
        quantity = _number(value("quantity"))
        free_qty = int(_number(value("free_qty"), 0) or 0)
        if quantity is None or quantity <= 0 or int(quantity) != quantity:
            continue
        expiry = parse_flexible_date(value("expiry_date"), end_of_month=True)
        mfg = parse_flexible_date(value("manufacturing_date"))
        brand_val = str(value("brand_name") or "").strip()
        company_val = str(value("company") or "").strip() or brand_val
        rate = _number(value("rate"))
        mrp = _number(value("mrp"))
        purchase_rate = _number(value("purchase_rate"))
        price = _number(value("price"), rate if rate is not None else (mrp if mrp is not None else 0))
        parsed.append(_build_row(
            line,
            medicine_name=name,
            brand_name=brand_val,
            company=company_val,
            price=price,
            threshold_qty=int(_number(value("threshold_qty"), 10)),
            batch_no=str(value("batch_no") or ""),
            manufacturing_date=mfg.isoformat() if mfg else "",
            expiry_date=expiry.isoformat() if expiry else "",
            quantity=int(quantity) + max(0, free_qty),
            hsn=str(value("hsn") or ""),
            o_mrp=_number(value("o_mrp")),
            mrp=mrp,
            purchase_rate=purchase_rate,
            rate=rate,
            sgst_percent=_number(value("sgst_percent"), 0),
            cgst_percent=_number(value("cgst_percent"), 0),
            shelf_section=str(value("shelf_section") or ""),
            confidence=0.98,
        ))
    return parsed


def _line_item_rows(text: str):
    """Extract full invoice lines first, then clean 2-3 column handwritten/typed slips."""
    full_pattern = re.compile(
        r"^\s*(?:\d+[.)]?\s+)?(?P<name>.+?)\s+(?P<batch>[A-Za-z0-9][A-Za-z0-9./_-]{1,79})\s+"
        r"(?P<expiry>\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\s+(?P<quantity>\d{1,6})\s+"
        r"(?P<price>[\d,]+(?:\.\d{1,2})?)\s*$"
    )
    slip_pipe_pattern = re.compile(
        r"^\s*(?:\d+[.)]?\s+)?(?P<name>[^|]{2,150}?)\s*\|\s*(?:(?P<brand>[^|]{1,100}?)\s*\|\s*)?(?P<quantity>\d{1,6})\s*$"
    )
    slip_gap_pattern = re.compile(
        r"^\s*(?:\d+[.)]?\s+)?(?P<name>[A-Za-z][A-Za-z0-9 .+/-]{2,100}?)\s{2,}(?P<brand>[A-Za-z][A-Za-z0-9 .-]{1,80}?)\s{2,}(?P<quantity>\d{1,5})\s*$"
    )
    rows = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        collapsed = re.sub(r"\s+", " ", stripped)
        full_match = full_pattern.match(collapsed)
        if full_match:
            name = full_match.group("name").strip(" .-")
            expiry = parse_flexible_date(full_match.group("expiry"), end_of_month=True)
            quantity, price = _number(full_match.group("quantity")), _number(full_match.group("price"))
            if name and expiry and quantity and quantity > 0 and int(quantity) == quantity and price is not None:
                if _normalized_header(name) not in _SKIP_ROW_TOKENS:
                    rows.append(_build_row(
                        line_no,
                        medicine_name=name,
                        price=price,
                        batch_no=full_match.group("batch"),
                        expiry_date=expiry.isoformat(),
                        quantity=int(quantity),
                        rate=price,
                        confidence=0.9,
                    ))
                    continue

        slip_match = slip_pipe_pattern.match(stripped) or slip_gap_pattern.match(stripped)
        if slip_match:
            name = re.sub(r"\s+", " ", slip_match.group("name")).strip(" .-")
            brand = re.sub(r"\s+", " ", slip_match.group("brand") or "").strip(" .-")
            qty = _number(slip_match.group("quantity"))
            if not name or not qty or qty <= 0 or int(qty) != qty:
                continue
            if _normalized_header(name) in _SKIP_ROW_TOKENS or _normalized_header(brand) in {"qty", "quantity", "brand"}:
                continue
            rows.append(_build_row(
                line_no,
                medicine_name=name,
                brand_name=brand,
                company=brand,
                quantity=int(qty),
                confidence=0.82,
            ))
    return rows


def parse_csv_rows(raw: bytes, strict_spreadsheet: bool = True):
    try:
        if len(raw) > MAX_UPLOAD_BYTES:
            raise ValueError("file exceeds 10 MB limit")
        text = raw.decode("utf-8-sig")
        reader = csv.DictReader(StringIO(text))
        fields = {_normalized_header(name) for name in (reader.fieldnames or [])}
        med_aliases = HEADER_ALIASES["medicine_name"] | {"medicinename"}
        if not reader.fieldnames or not ("medicine_name" in reader.fieldnames or fields & med_aliases) or not any(_normalized_header(f) in HEADER_ALIASES["quantity"] for f in reader.fieldnames):
            raise ValueError("CSV needs medicine_name and quantity columns")
        if strict_spreadsheet and (not any(_normalized_header(f) in HEADER_ALIASES["batch_no"] for f in reader.fieldnames) or not any(_normalized_header(f) in HEADER_ALIASES["expiry_date"] for f in reader.fieldnames)):
            raise ValueError("CSV needs medicine_name, batch_no, expiry_date, and quantity columns")
        rows = []
        for line, raw_row in enumerate(reader, start=2):
            if line > MAX_ROWS + 1:
                raise ValueError(f"CSV exceeds {MAX_ROWS} rows")
            normalized = {_normalized_header(key): value for key, value in raw_row.items() if key}
            get = lambda field: next((normalized.get(alias) for alias in HEADER_ALIASES[field] if alias in normalized), "")
            name = str(get("medicine_name") or "").strip()
            batch_no = str(get("batch_no") or "").strip()
            expiry = parse_flexible_date(get("expiry_date"), end_of_month=True)
            quantity = _number(get("quantity"))
            if strict_spreadsheet and (not name or not batch_no or not expiry or quantity is None or quantity <= 0 or int(quantity) != quantity):
                raise ValueError(f"Line {line}: medicine, batch, expiry, and positive quantity are required")
            if not strict_spreadsheet and (not name or quantity is None or quantity <= 0 or int(quantity) != quantity):
                raise ValueError(f"Line {line}: medicine name and positive quantity are required")
            manufacturing = parse_flexible_date(get("manufacturing_date"))
            price = _number(get("price"), _number(get("rate"), 0))
            threshold = _number(get("threshold_qty"), 10)
            if price < 0 or threshold < 0 or int(threshold) != threshold:
                raise ValueError(f"Line {line}: price must be zero or greater and threshold must be a whole number")
            if manufacturing and expiry and manufacturing > expiry:
                raise ValueError(f"Line {line}: manufacturing date must precede expiry date")
            brand_val = str(get("brand_name") or "").strip()
            company_val = str(get("company") or "").strip() or brand_val
            rows.append(_build_row(
                line,
                medicine_name=name,
                brand_name=brand_val,
                company=company_val,
                price=price,
                threshold_qty=int(threshold),
                batch_no=batch_no,
                manufacturing_date=manufacturing.isoformat() if manufacturing else "",
                expiry_date=expiry.isoformat() if expiry else "",
                quantity=int(quantity),
                hsn=str(get("hsn") or "").strip(),
                o_mrp=_number(get("o_mrp")),
                mrp=_number(get("mrp")),
                purchase_rate=_number(get("purchase_rate")),
                rate=_number(get("rate")),
                sgst_percent=_number(get("sgst_percent"), 0),
                cgst_percent=_number(get("cgst_percent"), 0),
                shelf_section=str(get("shelf_section") or "").strip(),
                confidence=1.0,
            ))
        if not rows:
            raise ValueError("CSV contains no data rows")
        return rows
    except (UnicodeDecodeError, KeyError, TypeError, AttributeError, ValueError, csv.Error) as exc:
        raise HTTPException(422, f"Invalid CSV: {exc}") from exc


def parse_xlsx_rows(raw: bytes, strict_spreadsheet: bool = True):
    try:
        import openpyxl

        wb = openpyxl.load_workbook(BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        rows_raw = [[("" if cell is None else str(cell)) for cell in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
        if not rows_raw:
            raise ValueError("Workbook is empty")
        out = StringIO()
        writer = csv.writer(out)
        for row in rows_raw[: MAX_ROWS + 1]:
            writer.writerow(row)
        return parse_csv_rows(out.getvalue().encode("utf-8"), strict_spreadsheet=strict_spreadsheet)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, f"Invalid Excel workbook: {exc}") from exc


def _configured_gemini_keys() -> list[str]:
    candidates = [settings.gemini_api_key, *settings.gemini_api_keys.split(",")]
    keys: list[str] = []
    for raw_key in candidates:
        for part in str(raw_key or "").split(","):
            token = part.strip()
            if token and token not in keys:
                keys.append(token)
    return keys


def _configured_gemini_models() -> list[str]:
    candidates = [
        settings.gemini_vision_model or "gemini-3.5-flash-lite",
        *(settings.gemini_fallback_models or "").split(","),
    ]
    models: list[str] = []
    for m in candidates:
        token = str(m or "").strip()
        if token and token not in models:
            models.append(token)
    return models or ["gemini-3.5-flash-lite"]


def _extract_with_gemini_vision(raw: bytes, mime_type: str) -> tuple[list[dict], str, str]:
    """Use free-tier Gemini Vision models with automatic model and key fallback on quota limits."""
    keys = _configured_gemini_keys()
    models = _configured_gemini_models()
    if not keys:
        return [], "", ""
    from google import genai
    from google.genai import types

    prompt = (
        "You are reading a pharmacy stock slip, purchase challan, or GST supplier invoice "
        "(it may be handwritten on ruled paper or typed/printed).\n"
        "Extract every real medicine stock line item into the JSON schema.\n"
        "Rules:\n"
        "- Include dosage/strength in medicine_name when written together (e.g. 'Paracetamol 500 mg').\n"
        "- Put brand name in brand_name and company/manufacturer in company when shown (e.g. 'Crocin').\n"
        "- Extract batch_no and expiry_date if visible; otherwise leave them null (do NOT invent fake values).\n"
        "- quantity must be a positive integer. If a free/bonus quantity column exists, put it in free_qty.\n"
        "- Ignore blank stamps (like empty 'Date: __/__/__' or 'Page:'), table column headers, and totals rows."
    )
    part = types.Part.from_bytes(data=raw, mime_type=mime_type)
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=ExtractedDocumentSchema,
    )

    last_exc: Exception | None = None
    for key_idx, api_key in enumerate(keys, start=1):
        client = genai.Client(api_key=api_key)
        for model_name in models:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[part, prompt],
                    config=config,
                )
                parsed = ExtractedDocumentSchema.model_validate_json(response.text)
                rows = []
                for idx, item in enumerate(parsed.items[:MAX_ROWS], start=1):
                    name = re.sub(r"\s+", " ", item.medicine_name or "").strip()
                    if not name or item.quantity <= 0 or _normalized_header(name) in _SKIP_ROW_TOKENS:
                        continue
                    expiry = parse_flexible_date(item.expiry_date, end_of_month=True)
                    mfg = parse_flexible_date(item.manufacturing_date)
                    rows.append(_build_row(
                        idx,
                        medicine_name=name,
                        brand_name=item.brand_name or "",
                        company=item.company or item.brand_name or "",
                        power_or_volume=item.power_or_volume or "",
                        price=item.price,
                        batch_no=item.batch_no or "",
                        manufacturing_date=mfg.isoformat() if mfg else "",
                        expiry_date=expiry.isoformat() if expiry else "",
                        quantity=int(item.quantity) + max(0, int(item.free_qty or 0)),
                        hsn=item.hsn or "",
                        mrp=item.mrp,
                        purchase_rate=item.purchase_rate,
                        rate=item.rate,
                        sgst_percent=item.sgst_percent,
                        cgst_percent=item.cgst_percent,
                        shelf_section=item.shelf_section or "",
                        confidence=item.confidence,
                    ))
                summary = ", ".join(filter(None, [parsed.supplier_name, parsed.document_number]))
                text_lines = [f"{r['medicine_name']} | {r['brand_name'] or r['company'] or '-'} | {r['quantity']}" for r in rows]
                extracted_text = (f"Header: {summary}\n" if summary else "") + "\n".join(text_lines)
                return rows, extracted_text.strip(), model_name
            except Exception as exc:
                last_exc = exc
                logger.warning("Gemini extraction failed on model=%s key#%d (%s); trying next fallback", model_name, key_idx, type(exc).__name__)
    if last_exc is not None:
        raise last_exc
    return [], "", ""


def _encode_preview_jpeg(image) -> str:
    from PIL import Image

    preview = image.convert("RGB")
    preview.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
    buf = BytesIO()
    preview.save(buf, format="JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _ocr_image(image) -> str:
    import pytesseract
    from PIL import Image, ImageOps

    gray = ImageOps.autocontrast(image.convert("L"))
    max_side = max(gray.width, gray.height, 1)
    if max_side > 2000:
        scale = 2000.0 / max_side
        gray = gray.resize((max(1, int(gray.width * scale)), max(1, int(gray.height * scale))), Image.Resampling.LANCZOS)
    return pytesseract.image_to_string(gray, lang="eng", config="--psm 6").strip()


def _extract_pdf_or_image(raw: bytes, fmt: str, mime_type: str) -> dict:
    from PIL import Image, ImageOps

    rows: list[dict] = []
    page_images: list[str] = []
    extracted_text = ""
    extractor_used = "none"
    needs_vision_or_ocr = fmt == "image"

    if fmt == "pdf":
        if not raw.startswith(b"%PDF-"):
            raise HTTPException(422, "The uploaded file is not a valid PDF.")
        try:
            import pdfplumber

            with pdfplumber.open(BytesIO(raw)) as pdf:
                if not 1 <= len(pdf.pages) <= MAX_PDF_PAGES:
                    raise HTTPException(422, f"PDF must have between 1 and {MAX_PDF_PAGES} pages.")
                text_parts = []
                for page in pdf.pages:
                    text_parts.append(page.extract_text() or "")
                    for table in page.extract_tables() or []:
                        rows.extend(_table_rows(table))
            extracted_text = "\n".join(part for part in text_parts if part).strip()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "Could not read this PDF. Try exporting it again or use CSV/XLSX.") from exc

        deduped, seen = [], set()
        for row in rows:
            key = (row["medicine_name"].casefold(), row["batch_no"].casefold(), row["line"])
            if key not in seen:
                seen.add(key)
                deduped.append(row)
        rows = deduped
        if not rows and extracted_text:
            rows = _line_item_rows(extracted_text)
        if rows:
            extractor_used = "digital"
        needs_vision_or_ocr = len(extracted_text) < 40 or not rows

        try:
            import pymupdf

            document = pymupdf.open(stream=raw, filetype="pdf")
            try:
                for idx, page in enumerate(document):
                    if idx >= 5:
                        break
                    max_side = max(page.rect.width, page.rect.height, 1.0)
                    thumb_scale = min(1.5, 1000.0 / max_side)
                    thumb_pix = page.get_pixmap(matrix=pymupdf.Matrix(thumb_scale, thumb_scale), alpha=False)
                    page_images.append(_encode_preview_jpeg(Image.open(BytesIO(thumb_pix.tobytes("png")))))
            finally:
                document.close()
        except Exception:
            logger.debug("PDF thumbnail rendering failed", exc_info=True)
    else:
        try:
            img = ImageOps.exif_transpose(Image.open(BytesIO(raw)))
            page_images.append(_encode_preview_jpeg(img))
        except Exception as exc:
            raise HTTPException(422, "Could not open the uploaded image file.") from exc

    vision_configured = bool(_configured_gemini_keys())
    vision_model_used = ""
    if needs_vision_or_ocr and not rows and vision_configured:
        try:
            vision_rows, vision_text, vision_model_used = _extract_with_gemini_vision(raw, mime_type)
            if vision_rows:
                rows = vision_rows
                extractor_used = "gemini_vision"
                if vision_text:
                    extracted_text = vision_text
        except Exception:
            logger.warning("Gemini Vision extraction failed across configured fallback chain; falling back to local OCR", exc_info=True)

    if needs_vision_or_ocr and not rows:
        ocr_parts = []
        try:
            if fmt == "pdf":
                import pymupdf

                document = pymupdf.open(stream=raw, filetype="pdf")
                try:
                    for page in document:
                        max_side = max(page.rect.width, page.rect.height, 1.0)
                        ocr_scale = min(2.0, 2000.0 / max_side)
                        pix = page.get_pixmap(matrix=pymupdf.Matrix(ocr_scale, ocr_scale), alpha=False)
                        ocr_parts.append(_ocr_image(Image.open(BytesIO(pix.tobytes("png")))))
                finally:
                    document.close()
            else:
                ocr_parts.append(_ocr_image(ImageOps.exif_transpose(Image.open(BytesIO(raw)))))
        except Exception:
            logger.debug("Local OCR fallback skipped or failed", exc_info=True)
        ocr_text = "\n".join(part for part in ocr_parts if part).strip()
        if ocr_text:
            extracted_text = ocr_text
            ocr_rows = _line_item_rows(ocr_text)
            if ocr_rows:
                rows = ocr_rows
                extractor_used = "tesseract_ocr"

    if rows:
        msg = f"Recognized {len(rows)} medicine line{'s' if len(rows) == 1 else ''} ({extractor_used.replace('_', ' ')})."
    elif vision_configured:
        msg = "No medicine lines were recognized automatically. Use the preview image below to review or enter lines manually."
    else:
        msg = (
            "No structured table was recognized automatically by local OCR. "
            "Set GEMINI_API_KEY in .env for automatic handwritten & scanned invoice recognition, or use the preview image below to add lines manually."
        )

    return {
        "format": fmt,
        "extractor_used": extractor_used,
        "vision_model": vision_model_used,
        "vision_configured": vision_configured,
        "rows": rows[:MAX_ROWS],
        "count": len(rows),
        "extracted_text": extracted_text[:12000],
        "page_images": page_images,
        "message": msg,
    }


def extract_document_preview(raw: bytes, filename: str, content_type: str | None = None, *, strict_spreadsheet: bool = True) -> dict:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File exceeds the 10 MB upload limit.")
    fmt, mime_type = detect_upload_format(filename, content_type, raw)
    if fmt in {"pdf", "image"}:
        return _extract_pdf_or_image(raw, fmt, mime_type)
    rows = parse_xlsx_rows(raw, strict_spreadsheet=strict_spreadsheet) if fmt == "xlsx" else parse_csv_rows(raw, strict_spreadsheet=strict_spreadsheet)
    return {
        "format": fmt,
        "extractor_used": "digital",
        "vision_model": "",
        "vision_configured": bool(_configured_gemini_keys()),
        "rows": rows,
        "count": len(rows),
        "note": "Preview only. No database records were changed.",
    }
