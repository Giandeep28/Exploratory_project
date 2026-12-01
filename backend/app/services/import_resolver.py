"""Smart medicine catalog matching, missing-field batch resolution, and idempotent auto-import commits."""

import hashlib
import json
import re
from datetime import date, timedelta
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.billing_models import StockNotification
from app.config import settings
from app.models import Batch, ImportJob, Medicine, StockMovement, Supplier, User
from app.services.document_extractor import extract_document_preview, parse_flexible_date
from app.time_utils import store_today


def _normalize_token(text: str | None) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip().lower())
    cleaned = re.sub(r"(\d)\s+(mg|ml|mcg|gm|g|iu)\b", r"\1\2", cleaned)
    return re.sub(r"[^a-z0-9+]+", " ", cleaned).strip()


def _extract_strength(text: str | None) -> str:
    match = re.search(r"\b\d+(?:\.\d+)?\s*(?:mg|ml|mcg|gm|g|iu)\b", str(text or "").lower())
    return re.sub(r"\s+", "", match.group(0)) if match else ""


class _MedicineMatcher:
    def __init__(self, db: Session):
        self.db = db
        self.catalog = list(db.scalars(select(Medicine)).all())

    def resolve(self, row: dict) -> tuple[Medicine, bool, str]:
        target_name = str(row.get("medicine_name") or "").strip()
        target_brand = str(row.get("brand_name") or "").strip()
        target_company = str(row.get("company") or "").strip()
        target_power = str(row.get("power_or_volume") or "").strip() or _extract_strength(target_name)
        norm_name = _normalize_token(target_name)
        norm_brand = _normalize_token(target_brand)

        # 1. Exact normalized match on primary name, brand name, or combined brand+power.
        for med in self.catalog:
            candidates = {
                _normalize_token(med.name),
                _normalize_token(med.brand_name),
                _normalize_token(f"{med.brand_name or ''} {med.power_or_volume or ''}"),
                _normalize_token(f"{med.generic_salt or ''} {med.power_or_volume or ''}"),
            } - {""}
            if norm_name in candidates:
                return med, False, "exact_catalog"

        # 2. Brand + strength or brand + generic salt match (e.g. 'Paracetamol 500 mg' + brand 'Crocin').
        if norm_brand:
            for med in self.catalog:
                med_brand_blob = " ".join(filter(None, [_normalize_token(med.brand_name), _normalize_token(med.name), _normalize_token(med.company)]))
                if norm_brand in med_brand_blob:
                    med_strength = _extract_strength(med.power_or_volume or med.name)
                    if not target_power or not med_strength or target_power == med_strength:
                        return med, False, "brand_match"

        # 3. High-confidence fuzzy match for minor spelling/OCR typos.
        best_med, best_score = None, 0.0
        for med in self.catalog:
            score = max(
                SequenceMatcher(None, norm_name, _normalize_token(med.name)).ratio(),
                SequenceMatcher(None, norm_name, _normalize_token(med.brand_name)).ratio() if med.brand_name else 0.0,
            )
            if score > best_score:
                best_med, best_score = med, score
        if best_med is not None and best_score >= 0.88:
            return best_med, False, "fuzzy_match"

        display_name = target_name
        medicine = Medicine(
            name=display_name[:180],
            brand_name=(target_brand or None),
            company=(target_company or target_brand or None),
            power_or_volume=(target_power or None),
            price=row.get("price", 0) or 0,
            threshold_qty=row.get("threshold_qty", 10),
        )
        self.db.add(medicine)
        self.db.flush()
        self.catalog.append(medicine)
        return medicine, True, "created_new"


def _next_auto_batch_no(db: Session, medicine_id: int, today: date, reserved: set[tuple[int, str]]) -> str:
    prefix = f"AUTO-{today:%Y%m%d}-"
    existing = set(
        db.scalars(select(Batch.batch_no).where(Batch.medicine_id == medicine_id, Batch.batch_no.like(f"{prefix}%"))).all()
    )
    seq = 1
    while True:
        candidate = f"{prefix}{seq:02d}"
        if candidate not in existing and (medicine_id, candidate) not in reserved:
            reserved.add((medicine_id, candidate))
            return candidate
        seq += 1


def commit_import_rows(
    rows: list[dict],
    user: User | None,
    db: Session,
    *,
    supplier_id: int | None = None,
    duplicate_mode: str = "fail",
    auto_fill_missing: bool = False,
    source_label: str = "document import",
) -> dict:
    if supplier_id is not None and db.get(Supplier, supplier_id) is None:
        raise HTTPException(404, "Selected supplier not found")

    today = store_today()
    matcher = _MedicineMatcher(db)
    reserved_batches: set[tuple[int, str]] = set()
    created_medicines = created_batches = updated_batches = auto_batches = 0
    warnings: list[str] = []
    item_results: list[dict] = []
    user_id = user.id if user is not None else None

    try:
        for idx, row in enumerate(rows, start=1):
            medicine, med_created, match_type = matcher.resolve(row)
            if med_created:
                created_medicines += 1

            raw_batch_no = str(row.get("batch_no") or "").strip()
            expiry_val = row.get("expiry_date")
            expiry = expiry_val if isinstance(expiry_val, date) else parse_flexible_date(expiry_val, end_of_month=True)
            mfg_val = row.get("manufacturing_date")
            mfg = mfg_val if isinstance(mfg_val, date) else parse_flexible_date(mfg_val)
            qty = int(row["quantity"])

            # Case 1: Handwritten / partial slip without batch_no -> add to latest active batch if present.
            if auto_fill_missing and not raw_batch_no:
                active_batch = db.scalar(
                    select(Batch)
                    .where(Batch.medicine_id == medicine.id, Batch.expiry_date >= today)
                    .order_by(Batch.received_at.desc(), Batch.id.desc())
                    .with_for_update()
                )
                if active_batch is not None and duplicate_mode == "add_qty":
                    active_batch.quantity += qty
                    if supplier_id is not None:
                        active_batch.supplier_id = supplier_id
                    db.add(StockMovement(
                        batch_id=active_batch.id,
                        movement_type="received",
                        quantity_delta=qty,
                        reason=f"Auto-import ({source_label}; added to active batch)",
                        reference=active_batch.batch_no,
                        user_id=user_id,
                    ))
                    updated_batches += 1
                    item_results.append({
                        "medicine_name": medicine.name,
                        "medicine_id": medicine.id,
                        "match_type": match_type,
                        "batch_no": active_batch.batch_no,
                        "expiry_date": active_batch.expiry_date.isoformat(),
                        "quantity_added": qty,
                        "action": "updated_active_batch",
                        "auto_generated": False,
                    })
                    continue

            batch_no = raw_batch_no
            auto_generated = False
            if auto_fill_missing and (not batch_no or expiry is None):
                auto_generated = True
                if not batch_no:
                    batch_no = _next_auto_batch_no(db, medicine.id, today, reserved_batches)
                if expiry is None:
                    expiry = today + timedelta(days=max(1, settings.auto_import_default_expiry_days))
                auto_batches += 1

            if not batch_no or expiry is None:
                raise ValueError(f"Line {row.get('line', idx)}: batch number and expiry date are required")

            existing_batch = db.scalar(
                select(Batch).where(Batch.medicine_id == medicine.id, Batch.batch_no == batch_no).with_for_update()
            )
            if existing_batch is not None:
                if duplicate_mode == "skip":
                    item_results.append({
                        "medicine_name": medicine.name,
                        "medicine_id": medicine.id,
                        "match_type": match_type,
                        "batch_no": existing_batch.batch_no,
                        "expiry_date": existing_batch.expiry_date.isoformat(),
                        "quantity_added": 0,
                        "action": "skipped_duplicate",
                        "auto_generated": False,
                    })
                    continue
                if duplicate_mode == "add_qty":
                    existing_batch.quantity += qty
                    if supplier_id is not None:
                        existing_batch.supplier_id = supplier_id
                    db.add(StockMovement(
                        batch_id=existing_batch.id,
                        movement_type="received",
                        quantity_delta=qty,
                        reason=f"Stock import (added to batch via {source_label})",
                        reference=existing_batch.batch_no,
                        user_id=user_id,
                    ))
                    created_batches += 1
                    updated_batches += 1
                    item_results.append({
                        "medicine_name": medicine.name,
                        "medicine_id": medicine.id,
                        "match_type": match_type,
                        "batch_no": existing_batch.batch_no,
                        "expiry_date": existing_batch.expiry_date.isoformat(),
                        "quantity_added": qty,
                        "action": "updated_existing_batch",
                        "auto_generated": False,
                    })
                    continue
                raise ValueError(f"Line {row.get('line', idx)}: batch {batch_no} already exists for {medicine.name}")

            batch = Batch(
                medicine_id=medicine.id,
                supplier_id=supplier_id,
                batch_no=batch_no,
                manufacturing_date=mfg,
                expiry_date=expiry,
                quantity=qty,
                hsn=(row.get("hsn") or None),
                o_mrp=row.get("o_mrp"),
                mrp=row.get("mrp"),
                purchase_rate=row.get("purchase_rate"),
                rate=row.get("rate"),
                sgst_percent=row.get("sgst_percent", 0),
                cgst_percent=row.get("cgst_percent", 0),
                shelf_section=(row.get("shelf_section") or None),
            )
            db.add(batch)
            db.flush()
            db.add(StockMovement(
                batch_id=batch.id,
                movement_type="received",
                quantity_delta=batch.quantity,
                reason=("Auto-import (auto batch/expiry — verify details)" if auto_generated else "Stock import"),
                reference=batch.batch_no,
                user_id=user_id,
            ))
            if auto_generated:
                msg = (
                    f"Auto-imported {qty} units of {medicine.name} ({source_label}) with "
                    f"placeholder batch {batch.batch_no} & expiry {batch.expiry_date.isoformat()} — verify batch/expiry."
                )
                warnings.append(msg)
                db.add(StockNotification(
                    batch_id=batch.id,
                    product_name=medicine.name,
                    batch_no=batch.batch_no,
                    remaining_qty=batch.quantity,
                    threshold_qty=medicine.threshold_qty,
                    message=msg[:255],
                ))
            created_batches += 1
            item_results.append({
                "medicine_name": medicine.name,
                "medicine_id": medicine.id,
                "match_type": match_type,
                "batch_no": batch.batch_no,
                "expiry_date": batch.expiry_date.isoformat(),
                "quantity_added": qty,
                "action": "created_auto_batch" if auto_generated else "created_batch",
                "auto_generated": auto_generated,
            })
        db.commit()
    except (IntegrityError, ValueError) as exc:
        db.rollback()
        raise HTTPException(409, f"Import cancelled; no rows saved: {exc}") from exc

    return {
        "medicines_created": created_medicines,
        "batches_created": created_batches,
        "batches_updated": updated_batches,
        "auto_batches_created": auto_batches,
        "warnings": warnings,
        "items": item_results,
    }


def execute_auto_import(
    raw: bytes,
    filename: str,
    content_type: str | None,
    db: Session,
    *,
    user: User | None = None,
    supplier_id: int | None = None,
    duplicate_mode: str = "add_qty",
    force_reimport: bool = False,
    source_channel: str = "browser",
) -> dict:
    """Run end-to-end unattended extraction, deduplication, and atomic stock update."""
    file_sha256 = hashlib.sha256(raw).hexdigest()
    existing_job = db.scalar(select(ImportJob).where(ImportJob.file_sha256 == file_sha256))
    if existing_job is not None and existing_job.status == "completed" and not force_reimport:
        raise HTTPException(
            409,
            f"This file ({existing_job.filename}) was already imported on {existing_job.created_at:%Y-%m-%d %H:%M}. "
            "Enable 'Allow re-import of identical file' if you intend to add this stock again.",
        )

    extracted = extract_document_preview(raw, filename, content_type, strict_spreadsheet=False)
    rows = extracted.get("rows") or []
    extractor_used = extracted.get("extractor_used", "none")
    if not rows:
        raise HTTPException(422, extracted.get("message") or "No medicine rows could be extracted automatically.")

    result = commit_import_rows(
        rows,
        user,
        db,
        supplier_id=supplier_id,
        duplicate_mode=duplicate_mode,
        auto_fill_missing=True,
        source_label=f"{source_channel}:{filename}",
    )

    if existing_job is not None:
        existing_job.filename = filename[:255]
        existing_job.content_type = content_type
        existing_job.source_channel = source_channel
        existing_job.extractor_used = extractor_used
        existing_job.status = "completed"
        existing_job.medicines_created = result["medicines_created"]
        existing_job.batches_created = result["batches_created"]
        existing_job.batches_updated = result["batches_updated"]
        existing_job.warnings_json = json.dumps(result["warnings"])
        existing_job.result_json = json.dumps(result["items"])
        existing_job.error_message = None
        existing_job.created_by_user_id = user.id if user is not None else None
        job = existing_job
    else:
        job = ImportJob(
            file_sha256=file_sha256,
            filename=filename[:255],
            content_type=content_type,
            source_channel=source_channel,
            extractor_used=extractor_used,
            status="completed",
            medicines_created=result["medicines_created"],
            batches_created=result["batches_created"],
            batches_updated=result["batches_updated"],
            warnings_json=json.dumps(result["warnings"]),
            result_json=json.dumps(result["items"]),
            created_by_user_id=user.id if user is not None else None,
        )
        db.add(job)

    db.commit()
    db.refresh(job)

    return {
        "job_id": job.id,
        "filename": job.filename,
        "source_channel": job.source_channel,
        "extractor_used": job.extractor_used,
        "vision_model": extracted.get("vision_model", ""),
        "vision_configured": extracted.get("vision_configured", False),
        "medicines_created": result["medicines_created"],
        "batches_created": result["batches_created"],
        "batches_updated": result["batches_updated"],
        "auto_batches_created": result["auto_batches_created"],
        "warnings": result["warnings"],
        "items": result["items"],
    }
