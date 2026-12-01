import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.billing_models import SnsDispatch, StockNotification
from app.config import settings
from app.db import SessionLocal
from app.models import Batch, Medicine
from app.time_utils import STORE_TIMEZONE

logger = logging.getLogger(__name__)


def _publish_once(db: Session, event_key: str, event_type: str, message: str) -> bool:
    if not settings.aws_sns_topic_arn:
        return False
    if db.scalar(select(SnsDispatch.id).where(SnsDispatch.event_key == event_key)):
        return False
    try:
        import boto3

        db.add(SnsDispatch(event_key=event_key, event_type=event_type))
        db.flush()
        client = boto3.client("sns", region_name=settings.aws_region)
        client.publish(TopicArn=settings.aws_sns_topic_arn, Subject="Shayam Medical Store alert", Message=message)
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False
    except Exception:
        db.rollback()
        logger.exception("SNS publish failed for %s", event_type)
        return False


def send_low_stock_alert(db: Session, alert: StockNotification) -> bool:
    message = (
        f"Low stock: {alert.product_name}, batch {alert.batch_no}. "
        f"Remaining usable stock: {alert.remaining_qty}; reorder threshold: {alert.threshold_qty}."
    )
    return _publish_once(db, f"low-stock:{alert.id}", "low_stock", message)


def retry_pending_low_stock_alerts() -> None:
    if not settings.aws_sns_topic_arn:
        return
    with SessionLocal() as db:
        pending = db.scalars(select(StockNotification).where(StockNotification.is_read.is_(False))
                             .order_by(StockNotification.created_at)).all()
        for alert in pending:
            send_low_stock_alert(db, alert)


def send_near_expiry_summary() -> None:
    if not settings.aws_sns_topic_arn:
        return
    today = datetime.now(STORE_TIMEZONE).date()
    cutoff = today + timedelta(days=max(1, settings.sns_expiry_window_days))
    with SessionLocal() as db:
        rows = db.execute(
            select(Batch, Medicine)
            .join(Medicine, Medicine.id == Batch.medicine_id)
            .where(Batch.quantity > 0, Batch.expiry_date >= today, Batch.expiry_date <= cutoff)
            .order_by(Batch.expiry_date, Medicine.name)
        ).all()
        if not rows:
            return
        entries = [
            f"{medicine.name} | batch {batch.batch_no} | expires {batch.expiry_date:%d-%b-%Y} | qty {batch.quantity}"
            for batch, medicine in rows[:8]
        ]
        more = f"\nAnd {len(rows) - 8} more batch(es)." if len(rows) > 8 else ""
        message = (
            f"Near-expiry stock (next {settings.sns_expiry_window_days} days): {len(rows)} batch(es).\n"
            + "\n".join(entries) + more
        )
        event_key = f"near-expiry:{today.isoformat()}"
        _publish_once(db, event_key, "near_expiry", message)


def seconds_until_next_expiry_check() -> float:
    now = datetime.now(STORE_TIMEZONE)
    target = now.replace(hour=9, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()
