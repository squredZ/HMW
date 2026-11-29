"""Bounded metadata for replaying a DIY task's execution attempts."""
from sqlalchemy import JSON, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from workbench.db import Base


class TaskEvent(Base):
    __tablename__ = 'task_events'
    __table_args__ = (Index('task_events_task_id_id', 'task_id', 'id'),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(ForeignKey('jobs.id'), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False)


class TaskSubmissionKey(Base):
    """Bind a visitor's retry key to one immutable task submission."""
    __tablename__ = 'task_submission_keys'

    visitor_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    key_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey('jobs.id'), nullable=False)
