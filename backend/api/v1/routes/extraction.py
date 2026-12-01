"""
LECTIO — Structure Extraction Router
POST /api/v1/courses/{course_id}/extract-structure?replace=false
GET  /api/v1/courses/{course_id}/extract-structure/status

Reads the uploaded module handbook / syllabus and creates modules, learning
objectives, topics and assessments for the course (see services/structure_extractor.py).
"""

import logging
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.routes.courses import _assert_course_access
from auth.rbac import CurrentUser, get_current_user, require_role
from db.session import get_db
from services import structure_extractor as extractor

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/{course_id}/extract-structure", status_code=status.HTTP_202_ACCEPTED)
async def start_extraction(
    course_id:        UUID,
    background_tasks: BackgroundTasks,
    replace:          bool         = Query(False, description="Delete existing modules first"),
    start_window:     int          = Query(0, ge=0, description="Skip the first N text windows"),
    max_windows:      int          = Query(0, ge=0, description="Read only N windows (0 = all)"),
    language:         str          = Query("", max_length=20, description="Write objectives/topics in this language, e.g. en"),
    user:             CurrentUser  = Depends(require_role("coordinator")),
    db:               AsyncSession = Depends(get_db),
):
    """Start reading modules, CLOs, topics and assessments out of the handbook."""
    await _assert_course_access(course_id, user, db)
    cid = str(course_id)

    current = extractor.get_status(cid)
    if current and current.get("state") == "running":
        raise HTTPException(status_code=409, detail="Extraction is already running for this course.")

    if await extractor.count_sources(db, cid) == 0:
        raise HTTPException(
            status_code=409,
            detail="No processed module_manual or syllabus found. Upload one and wait until its status is 'done'.",
        )

    existing = await extractor.count_modules(db, cid)
    if existing and not replace:
        raise HTTPException(
            status_code=409,
            detail=f"Course already has {existing} module(s). Use replace=true to delete them and extract again.",
        )

    background_tasks.add_task(extractor.run_extraction, cid, replace, start_window, max_windows, language)
    logger.info(f"Extraction queued for course {cid} by {user.email} (replace={replace})")
    return {"course_id": cid, "state": "queued", "replace": replace}


@router.get("/{course_id}/extract-structure/status")
async def extraction_status(
    course_id: UUID,
    user:      CurrentUser  = Depends(get_current_user),
    db:        AsyncSession = Depends(get_db),
):
    """Progress of the last extraction for this course."""
    await _assert_course_access(course_id, user, db)
    st = extractor.get_status(str(course_id))
    if not st:
        return {"course_id": str(course_id), "state": "not_started"}
    return {"course_id": str(course_id), **st}
