import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, JSON, Float, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import validates
from database import Base

STATUS_VALUES = ("needs_help", "in_progress", "rescued")
URGENCY_VALUES = ("low", "medium", "high")
FLAG_REASONS = ("fake", "resolved")


def _iso_utc(dt):
    """Serialize a datetime as ISO 8601 UTC ending in 'Z'. Naive values are treated as UTC."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="milliseconds") + "Z"


class StrayCat(Base):
    __tablename__ = "stray_cats"
    __table_args__ = (
        CheckConstraint(
            "status IN ('needs_help', 'in_progress', 'rescued')", name="ck_stray_cats_status"
        ),
        CheckConstraint(
            "urgency IN ('low', 'medium', 'high')", name="ck_stray_cats_urgency"
        ),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    condition_description = Column(String, nullable=False)
    media_urls = Column(JSON, nullable=False, default=list)
    lat = Column(Float, nullable=False)
    lon = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    status = Column(String, nullable=False, default="needs_help", server_default="needs_help")
    urgency = Column(String, nullable=False, default="medium", server_default="medium")

    @validates("status")
    def _validate_status(self, key, value):
        if value not in STATUS_VALUES:
            raise ValueError(f"status must be one of {STATUS_VALUES}, got {value!r}")
        return value

    @validates("urgency")
    def _validate_urgency(self, key, value):
        if value not in URGENCY_VALUES:
            raise ValueError(f"urgency must be one of {URGENCY_VALUES}, got {value!r}")
        return value

    def to_dict(self):
        return {
            "id": self.id,
            "condition_description": self.condition_description,
            "media_urls": self.media_urls if self.media_urls is not None else [],
            "lat": self.lat,
            "lon": self.lon,
            "created_at": _iso_utc(self.created_at),
            "status": self.status,
            "urgency": self.urgency,
        }


class CatFlag(Base):
    """A community report that a pin is fake/spam or already resolved. One per reporter per cat."""

    __tablename__ = "cat_flags"
    __table_args__ = (
        UniqueConstraint("cat_id", "reporter", name="uq_cat_flags_cat_reporter"),
        CheckConstraint("reason IN ('fake', 'resolved')", name="ck_cat_flags_reason"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    cat_id = Column(String, ForeignKey("stray_cats.id", ondelete="CASCADE"), nullable=False, index=True)
    reason = Column(String, nullable=False)
    # Salted hash of the reporter's IP address, so the raw address is never stored.
    reporter = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    @validates("reason")
    def _validate_reason(self, key, value):
        if value not in FLAG_REASONS:
            raise ValueError(f"reason must be one of {FLAG_REASONS}, got {value!r}")
        return value
