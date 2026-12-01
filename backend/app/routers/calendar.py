from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_auth
from app.db import get_db
from app.models import Batch, Medicine, StoreReminder, User

router = APIRouter(tags=["calendar"])


class ReminderIn(BaseModel):
    reminder_date: date
    title: str = Field(min_length=1, max_length=180)
    category: Literal["license", "payment", "reorder", "other"] = "other"
    notes: str | None = None


class ReminderUpdate(BaseModel):
    is_completed: bool | None = None
    title: str | None = Field(default=None, min_length=1, max_length=180)


@router.get("/calendar/events")
def expiry_events(month: str = Query(pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db)):
    try:
        start = date.fromisoformat(f"{month}-01")
    except ValueError as exc:
        raise HTTPException(422, "month must be a valid YYYY-MM value") from exc
    end = date(start.year + (1 if start.month == 12 else 0), start.month % 12 + 1, 1)
    batches = db.execute(
        select(Batch.id, Medicine.name, Batch.batch_no, Batch.expiry_date, Batch.quantity)
        .join(Medicine, Medicine.id == Batch.medicine_id)
        .where(Batch.quantity > 0, Batch.expiry_date >= start, Batch.expiry_date < end)
        .order_by(Batch.expiry_date, Medicine.name)
    ).all()
    events = [
        {
            "id": r.id,
            "batch_id": r.id,
            "type": "expiry",
            "medicine": r.name,
            "batch_no": r.batch_no,
            "date": r.expiry_date.isoformat(),
            "quantity": r.quantity,
        }
        for r in batches
    ]
    reminders = db.scalars(
        select(StoreReminder)
        .where(StoreReminder.reminder_date >= start, StoreReminder.reminder_date < end)
        .order_by(StoreReminder.reminder_date, StoreReminder.id)
    ).all()
    for rem in reminders:
        events.append({
            "id": f"rem-{rem.id}",
            "reminder_id": rem.id,
            "type": "reminder",
            "title": rem.title,
            "category": rem.category,
            "notes": rem.notes,
            "is_completed": rem.is_completed,
            "date": rem.reminder_date.isoformat(),
        })
    return events


@router.post("/calendar/reminders", status_code=201)
def create_reminder(payload: ReminderIn, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    title = payload.title.strip()
    if not title:
        raise HTTPException(422, "Reminder title cannot be blank")
    rem = StoreReminder(
        reminder_date=payload.reminder_date,
        title=title,
        category=payload.category,
        notes=(payload.notes or "").strip() or None,
        created_by_user_id=user.id,
    )
    db.add(rem)
    db.commit()
    db.refresh(rem)
    return {"id": rem.id, "reminder_date": rem.reminder_date.isoformat(), "title": rem.title, "category": rem.category, "is_completed": rem.is_completed}


@router.patch("/calendar/reminders/{reminder_id}")
def update_reminder(reminder_id: int, payload: ReminderUpdate, db: Session = Depends(get_db)):
    rem = db.get(StoreReminder, reminder_id)
    if not rem:
        raise HTTPException(404, "Reminder not found")
    if payload.is_completed is not None:
        rem.is_completed = payload.is_completed
    if payload.title is not None:
        cleaned = payload.title.strip()
        if not cleaned:
            raise HTTPException(422, "Reminder title cannot be blank")
        rem.title = cleaned
    db.commit()
    return {"id": rem.id, "is_completed": rem.is_completed, "title": rem.title}


@router.delete("/calendar/reminders/{reminder_id}", status_code=204)
def delete_reminder(reminder_id: int, db: Session = Depends(get_db)):
    rem = db.get(StoreReminder, reminder_id)
    if not rem:
        raise HTTPException(404, "Reminder not found")
    db.delete(rem)
    db.commit()
    return Response(status_code=204)
