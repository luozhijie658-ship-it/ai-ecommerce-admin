from uuid import UUID

from sqlmodel import Session, col, select

from app.models import AuditLog


def events(db: Session, key: str) -> list[AuditLog]:
    return list(
        db.exec(
            select(AuditLog)
            .where(AuditLog.resource_id == UUID(key))
            .order_by(col(AuditLog.created_at), col(AuditLog.id))
        )
    )
