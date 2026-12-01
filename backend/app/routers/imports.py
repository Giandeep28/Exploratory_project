import json
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_manager_or_admin
from app.db import get_db
from app.models import ImportJob, User
from app.services.document_extractor import (
    MAX_ROWS,
    MAX_UPLOAD_BYTES,
    _number,
    detect_upload_format,
    extract_document_preview,
    parse_csv_rows,
    parse_flexible_date,
    parse_xlsx_rows,
)
from app.services.import_resolver import commit_import_rows, execute_auto_import

router = APIRouter(tags=["imports"])


def import_template():
    header = "medicine_name,company,price,threshold_qty,batch_no,manufacturing_date,expiry_date,quantity,hsn,o_mrp,mrp,purchase_rate,rate,sgst_percent,cgst_percent,shelf_section\n"
    return Response(header, media_type="text/csv", headers={
        "Content-Disposition": "attachment; filename=medicine_import_template.csv"})


router.add_api_route("/imports/template", import_template, methods=["GET"])


def _validate_reviewed_pdf_rows(payload: str):
    try:
        rows = json.loads(payload)
        if not isinstance(rows, list) or not rows or len(rows) > MAX_ROWS:
            raise ValueError(f"Add between 1 and {MAX_ROWS} medicine lines")
        checked = []
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                raise ValueError(f"Line {index}: invalid row")
            expiry = parse_flexible_date(row.get("expiry_date"), end_of_month=True)
            manufacturing = parse_flexible_date(row.get("manufacturing_date"))
            name, batch_no = str(row.get("medicine_name") or "").strip(), str(row.get("batch_no") or "").strip()
            qty, price = _number(row.get("quantity")), _number(row.get("price"), 0)
            threshold = _number(row.get("threshold_qty"), 10)
            if not name or not batch_no or expiry is None or qty is None or qty <= 0 or int(qty) != qty:
                raise ValueError(f"Line {index}: medicine, batch, expiry, and positive quantity are required")
            if manufacturing and manufacturing > expiry:
                raise ValueError(f"Line {index}: manufacturing date must precede expiry date")
            if price < 0 or threshold is None or threshold < 0 or int(threshold) != threshold:
                raise ValueError(f"Line {index}: price and threshold values must be zero or greater")
            percentages = [_number(row.get(key), 0) for key in ("sgst_percent", "cgst_percent")]
            if any(p < 0 or p > 100 for p in percentages):
                raise ValueError(f"Line {index}: GST rates must be between 0 and 100")
            checked.append({
                "line": index,
                "medicine_name": name,
                "brand_name": str(row.get("brand_name") or "").strip(),
                "company": str(row.get("company") or "").strip(),
                "price": price,
                "threshold_qty": int(threshold),
                "batch_no": batch_no,
                "manufacturing_date": manufacturing,
                "expiry_date": expiry,
                "quantity": int(qty),
                "hsn": str(row.get("hsn") or "").strip() or None,
                "o_mrp": _number(row.get("o_mrp")),
                "mrp": _number(row.get("mrp")),
                "purchase_rate": _number(row.get("purchase_rate")),
                "rate": _number(row.get("rate")),
                "sgst_percent": percentages[0],
                "cgst_percent": percentages[1],
                "shelf_section": str(row.get("shelf_section") or "").strip() or None,
            })
        return checked
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise HTTPException(422, f"Invalid reviewed PDF rows: {exc}") from exc


def _read_upload(file: UploadFile) -> bytes:
    raw = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File exceeds the 10 MB upload limit.")
    return raw


@router.post("/imports/preview")
def preview_import(file: UploadFile = File(...)):
    raw = _read_upload(file)
    result = extract_document_preview(raw, file.filename or "", file.content_type, strict_spreadsheet=True)
    if result["format"] in {"csv", "xlsx"}:
        return {
            "format": result["format"],
            "rows": result["count"],
            "sample": result["rows"][:10],
            "note": result.get("note", "Preview only. No database records were changed."),
        }
    return result


@router.post("/imports/commit")
def commit_import(
    file: UploadFile = File(...),
    reviewed_rows: str | None = Form(default=None),
    supplier_id: int | None = Form(default=None),
    duplicate_mode: Literal["fail", "add_qty", "skip"] = Form(default="fail"),
    user: User = Depends(require_manager_or_admin),
    db: Session = Depends(get_db),
):
    raw = _read_upload(file)
    fmt, _ = detect_upload_format(file.filename or "", file.content_type, raw)
    if fmt in {"pdf", "image"}:
        if fmt == "pdf" and not raw.startswith(b"%PDF-"):
            raise HTTPException(422, "The uploaded file is not a valid PDF.")
        if reviewed_rows is None:
            raise HTTPException(422, "Review the document lines before importing, or use automatic import.")
        rows = _validate_reviewed_pdf_rows(reviewed_rows)
    else:
        rows = parse_xlsx_rows(raw, strict_spreadsheet=True) if fmt == "xlsx" else parse_csv_rows(raw, strict_spreadsheet=True)
        for row in rows:
            row["expiry_date"] = parse_flexible_date(row["expiry_date"])
            row["manufacturing_date"] = parse_flexible_date(row["manufacturing_date"])
            row["hsn"] = row["hsn"] or None
            row["shelf_section"] = row["shelf_section"] or None
    res = commit_import_rows(rows, user, db, supplier_id=supplier_id, duplicate_mode=duplicate_mode, auto_fill_missing=False)
    return {"medicines_created": res["medicines_created"], "batches_created": res["batches_created"]}


@router.post("/imports/auto")
def auto_import(
    file: UploadFile = File(...),
    supplier_id: int | None = Form(default=None),
    duplicate_mode: Literal["fail", "add_qty", "skip"] = Form(default="add_qty"),
    force_reimport: bool = Form(default=False),
    user: User = Depends(require_manager_or_admin),
    db: Session = Depends(get_db),
):
    raw = _read_upload(file)
    return execute_auto_import(
        raw,
        file.filename or "uploaded_document",
        file.content_type,
        db,
        user=user,
        supplier_id=supplier_id,
        duplicate_mode=duplicate_mode,
        force_reimport=force_reimport,
        source_channel="browser",
    )


@router.get("/imports/history")
def list_import_history(db: Session = Depends(get_db)):
    jobs = db.scalars(select(ImportJob).order_by(ImportJob.created_at.desc(), ImportJob.id.desc()).limit(25)).all()
    return [
        {
            "id": j.id,
            "filename": j.filename,
            "source_channel": j.source_channel,
            "extractor_used": j.extractor_used,
            "status": j.status,
            "medicines_created": j.medicines_created,
            "batches_created": j.batches_created,
            "batches_updated": j.batches_updated,
            "warnings": json.loads(j.warnings_json) if j.warnings_json else [],
            "error_message": j.error_message,
            "created_at": j.created_at.isoformat() if j.created_at else None,
        }
        for j in jobs
    ]
