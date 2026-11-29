"""
routes/admin.py - admin overview, chatbot questions, knowledge base and export.

    GET  /api/admin/stats                 numbers for the overview page
    GET  /api/admin/unanswered            questions the chatbot handed to a person (grouped)
    POST /api/admin/unanswered/handled    mark a question as dealt with
    GET  /api/admin/knowledge             the knowledge topics (and files not yet imported)
    POST /api/admin/knowledge             add a topic
    PUT  /api/admin/knowledge/{id}        edit a topic's title, source and text
    PATCH /api/admin/knowledge/{id}       turn a topic off or on
    POST /api/admin/knowledge/import      copy new files from the knowledge folder
    POST /api/admin/knowledge/rebuild     rebuild the search index from the topics
    POST /api/admin/knowledge/test        "Try a question": see which chunks match
    GET  /api/admin/tickets.csv           download all tickets as a spreadsheet file
    GET  /api/admin/audit                 the security log (newest first)
"""

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app import config
from app.audit import audit
from app.database import get_connection, now
from app.rag.answer import needs_person
from app.rag.knowledge import clean_questions, files_not_imported, import_files, update_from_files, make_slug, rebuild_index, search
from app.security import current_user, require_admin, same_site_only

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(same_site_only), Depends(require_admin)],
)


class QuestionText(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class TopicText(BaseModel):
    """What the admin types in the Add / Edit topic pop-up."""
    title: str = Field(min_length=1, max_length=150)
    source: str = Field(default="", max_length=300)
    questions: str = Field(default="", max_length=10000)   # one per line
    text: str = Field(min_length=1, max_length=20000)


class TopicSwitch(BaseModel):
    is_active: bool


# The same question typed slightly differently ("Fees?" / "fees") counts as one.
# lower(trim(...)) does that in SQL.
NORMALISED_QUESTION = "lower(trim(question))"


@router.get("/stats")
def stats():
    """The 4 ticket numbers on the Overview page."""
    with get_connection() as connection:
        def count(sql: str) -> int:
            return connection.execute(sql).fetchone()[0]

        return {
            "tickets_open": count("SELECT COUNT(*) FROM tickets WHERE status = 'Open'"),
            "tickets_in_progress": count("SELECT COUNT(*) FROM tickets WHERE status = 'In progress'"),
            "tickets_resolved": count("SELECT COUNT(*) FROM tickets WHERE status = 'Resolved'"),
            "tickets_unassigned": count("SELECT COUNT(*) FROM tickets WHERE assigned_to IS NULL AND status <> 'Resolved'"),
        }


@router.get("/unanswered")
def unanswered(limit: int = 100):
    """Unanswered questions not yet dealt with, most-asked first."""
    limit = max(1, min(limit, 500))
    with get_connection() as connection:
        rows = connection.execute(
            f"SELECT MAX(question) AS question, COUNT(*) AS times_asked, MAX(created_at) AS last_asked "
            f"FROM chat_logs WHERE answered = 0 AND handled = 0 "
            f"GROUP BY {NORMALISED_QUESTION} ORDER BY times_asked DESC, last_asked DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


@router.post("/unanswered/handled")
def mark_handled(body: QuestionText):
    """Hide a question from the list (e.g. after adding knowledge for it)."""
    with get_connection() as connection:
        result = connection.execute(
            f"UPDATE chat_logs SET handled = 1 WHERE answered = 0 AND {NORMALISED_QUESTION} = lower(trim(?))",
            (body.question,),
        )
    return {"marked": result.rowcount}


@router.get("/knowledge")
def knowledge():
    with get_connection() as connection:
        topics = connection.execute(
            "SELECT k.id, k.title, k.source, k.questions, k.body AS text, k.is_active, k.chunks, k.updated_at, "
            "u.name AS updated_by FROM knowledge_topics k LEFT JOIN users u ON u.id = k.updated_by "
            "ORDER BY k.is_active DESC, k.title COLLATE NOCASE"
        ).fetchall()
    return {
        "topics": [dict(row) for row in topics],
        "not_imported": files_not_imported(),   # .md files in the folder that are not topics yet
        "min_relevance": config.MIN_RELEVANCE,
    }


def _rebuild_or_fail() -> dict:
    """Rebuild the search index so the chatbot uses the change straight away."""
    try:
        return rebuild_index()
    except Exception as error:
        print(f"[knowledge] rebuild failed: {type(error).__name__}: {error}")
        raise HTTPException(status_code=500, detail="Saved, but the search index could not be rebuilt. "
                                                    "See the server window, then press Rebuild knowledge.")


def _clean(body: TopicText) -> tuple[str, str, str, str]:
    title, source, text = body.title.strip(), body.source.strip(), body.text.strip()
    if not title or not text:
        raise HTTPException(status_code=400, detail="Title and answer are required.")
    return title, source, clean_questions(body.questions), text


@router.post("/knowledge", status_code=201)
def add_topic(body: TopicText, request: Request, admin: dict = Depends(current_user)):
    title, source, questions, text = _clean(body)
    with get_connection() as connection:
        cursor = connection.execute(
            "INSERT INTO knowledge_topics (slug, title, source, questions, body, created_at, updated_at, updated_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (make_slug(title, connection), title, source, questions, text, now(), now(), admin["id"]),
        )
        topic_id = cursor.lastrowid
    audit("knowledge.added", request, user_id=admin["id"], details=f"#{topic_id} {title}")
    return {"id": topic_id, **_rebuild_or_fail()}


@router.put("/knowledge/{topic_id}")
def edit_topic(topic_id: int, body: TopicText, request: Request, admin: dict = Depends(current_user)):
    title, source, questions, text = _clean(body)
    with get_connection() as connection:
        result = connection.execute(
            "UPDATE knowledge_topics SET title = ?, source = ?, questions = ?, body = ?, updated_at = ?, "
            "updated_by = ? WHERE id = ?",
            (title, source, questions, text, now(), admin["id"], topic_id),
        )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Topic not found.")
    audit("knowledge.edited", request, user_id=admin["id"], details=f"#{topic_id} {title}")
    return _rebuild_or_fail()


@router.patch("/knowledge/{topic_id}")
def switch_topic(topic_id: int, body: TopicSwitch, request: Request, admin: dict = Depends(current_user)):
    """Topics are turned off, not deleted, so they can be turned on again later."""
    with get_connection() as connection:
        result = connection.execute(
            "UPDATE knowledge_topics SET is_active = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (1 if body.is_active else 0, now(), admin["id"], topic_id),
        )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Topic not found.")
    audit("knowledge.turned_on" if body.is_active else "knowledge.turned_off", request,
          user_id=admin["id"], details=f"#{topic_id}")
    return _rebuild_or_fail()


@router.post("/knowledge/import")
def import_knowledge_files(request: Request, admin: dict = Depends(current_user)):
    added = import_files()
    changed = update_from_files()
    audit("knowledge.imported", request, user_id=admin["id"], details=f"{len(added)} new, {changed} updated")
    return {"imported": len(added), **(_rebuild_or_fail() if added or changed else {})}


@router.post("/knowledge/rebuild")
def rebuild(request: Request, admin: dict = Depends(current_user)):
    audit("knowledge.rebuilt", request, user_id=admin["id"])
    return _rebuild_or_fail()


@router.post("/knowledge/test")
def test_question(body: QuestionText):
    """Show which chunks match a question and how strongly (does not call the AI)."""
    matches = search(body.question, how_many=5, min_relevance=0.0)
    return {
        "min_relevance": config.MIN_RELEVANCE,
        "goes_to_person": needs_person(body.question),   # personal questions always go to staff
        "matches": [
            {**match, "used": match["score"] >= config.MIN_RELEVANCE} for match in matches
        ],
    }


@router.get("/audit")
def audit_log(limit: int = 200):
    """The newest security log lines (admins only). Newest first."""
    limit = max(1, min(limit, 1000))
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT a.created_at, a.action, a.outcome, a.details, u.name AS user_name, a.ip_hash "
            "FROM audit_log a LEFT JOIN users u ON u.id = a.user_id ORDER BY a.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def _safe_cell(value) -> str:
    """Stop "CSV injection": a cell starting with = + - @ could run as a formula in Excel.
    Visitors type some of this text, so we put an apostrophe in front of such cells."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/tickets.csv")
def export_tickets(request: Request, admin: dict = Depends(current_user)):
    audit("tickets.exported", request, user_id=admin["id"], details="CSV download")
    with get_connection() as connection:
        rows = connection.execute(
            "SELECT t.reference, t.created_at, t.status, t.priority, u.name AS assigned_to, "
            "t.customer_name, t.customer_email, t.customer_phone, t.message, t.updated_at "
            "FROM tickets t LEFT JOIN users u ON u.id = t.assigned_to ORDER BY t.id"
        ).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Reference", "Created (UTC)", "Status", "Priority", "Assigned to",
                     "Customer name", "Customer email", "Customer phone", "Request", "Last updated (UTC)"])
    for row in rows:
        writer.writerow([_safe_cell(value) for value in row])

    filename = f"iim-tickets-{datetime.now(timezone.utc):%Y-%m-%d}.csv"
    # "﻿" at the start helps Excel open the file with the right characters (UTF-8).
    return Response(
        content="﻿" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
