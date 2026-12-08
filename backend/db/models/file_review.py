"""A review of one uploaded file: what is weak or missing in it, and whether new content should be written.

Insert-only: reviewing a file again adds a row; the newest row per file is the one shown. The full result
(issues, covered objectives, model-review outcome) is kept as JSON, so the review can be shown again without
re-running it and the lecturer can see what an earlier review said.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base
from db.types import JSONB


class FileReview(Base):
    __tablename__ = "file_reviews"
    __table_args__ = (Index("ix_file_reviews_artifact_created", "artifact_id", "created_at"),)

    id:          Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    course_id:   Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    artifact_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("course_artifacts.id", ondelete="CASCADE"), nullable=False)
    created_by:  Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at:  Mapped[datetime]  = mapped_column(DateTime(timezone=True), server_default=func.now())
    mode:        Mapped[str]       = mapped_column(String(20), nullable=False)          # live | local_test
    model:       Mapped[Optional[str]] = mapped_column(String(200))                     # model that wrote the model review, if any
    tokens:      Mapped[int]       = mapped_column(Integer, default=0)
    issue_count: Mapped[int]       = mapped_column(Integer, default=0)
    result:      Mapped[dict]      = mapped_column(JSONB, nullable=False, default=dict)
