from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

from app.database import get_db
from app.timeutils import utcnow
from app.models import User, Comment, Screen, Canvas
from app.routes_auth import get_current_user, require_commenter

from app.authz import authorize_screen, authorize_project

router = APIRouter(prefix="/api/comments", tags=["comments"])


async def _validate_screen_ownership(screen_id: str, current_user: User, db: AsyncSession, action: str = "read") -> Screen:
    return await authorize_screen(screen_id, current_user, action, db)


class CommentCreate(BaseModel):
    screen_id: str
    element_mb_id: str
    element_snippet: Optional[str] = ""
    pin_x: float
    pin_y: float
    body: str


class CommentReplyPayload(BaseModel):
    text: str


class CommentBatchDeletePayload(BaseModel):
    ids: List[str]


class CommentOut(BaseModel):
    id: str
    screen_id: str
    screen_name: Optional[str] = None
    author_name: str
    element_mb_id: str
    element_snippet: str
    pin_x: float
    pin_y: float
    body: str
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


@router.get("/screen/{screen_id}", response_model=List[CommentOut])
async def list_comments_by_screen(
    screen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    screen = await _validate_screen_ownership(screen_id, current_user, db)
    query = await db.execute(
        select(Comment).where(Comment.screen_id == screen_id).order_by(Comment.created_at.asc())
    )
    items = query.scalars().all()
    for it in items:
        setattr(it, "screen_name", screen.name)
    return items


@router.get("/project/{project_id}", response_model=List[CommentOut])
async def list_comments_by_project(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    await authorize_project(project_id, current_user, "read", db)
    query = await db.execute(
        select(Comment, Screen.name)
        .join(Screen, Screen.id == Comment.screen_id)
        .join(Canvas, Canvas.id == Screen.canvas_id)
        .where(Canvas.project_id == project_id)
        .order_by(Comment.created_at.asc())
    )
    out: List[Comment] = []
    for comment_obj, screen_name in query.all():
        setattr(comment_obj, "screen_name", screen_name)
        out.append(comment_obj)
    return out


@router.post("", response_model=CommentOut)
async def create_comment(
    payload: CommentCreate,
    current_user: User = Depends(require_commenter),
    db: AsyncSession = Depends(get_db)
):
    screen = await _validate_screen_ownership(payload.screen_id, current_user, db, action="comment")
    comment = Comment(
        screen_id=payload.screen_id,
        author_id=current_user.id,
        author_name=current_user.name,
        element_mb_id=payload.element_mb_id,
        element_snippet=payload.element_snippet or "",
        pin_x=payload.pin_x,
        pin_y=payload.pin_y,
        body=payload.body,
        status="open",
    )
    db.add(comment)
    await db.commit()
    await db.refresh(comment)
    setattr(comment, "screen_name", screen.name)
    return comment


@router.patch("/{comment_id}/resolve", response_model=CommentOut)
async def resolve_comment(
    comment_id: str,
    current_user: User = Depends(require_commenter),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    screen = await _validate_screen_ownership(comment.screen_id, current_user, db, action="comment")
    if comment.author_id != current_user.id and current_user.role not in ["editor", "admin", "owner"]:
        raise HTTPException(status_code=403, detail="Apenas o autor ou editores podem resolver este comentário")
    comment.status = "resolved"
    comment.resolved_at = utcnow()
    await db.commit()
    await db.refresh(comment)
    setattr(comment, "screen_name", screen.name)
    return comment


@router.patch("/{comment_id}/reopen", response_model=CommentOut)
async def reopen_comment(
    comment_id: str,
    current_user: User = Depends(require_commenter),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    screen = await _validate_screen_ownership(comment.screen_id, current_user, db, action="comment")
    comment.status = "open"
    comment.resolved_at = None
    await db.commit()
    await db.refresh(comment)
    setattr(comment, "screen_name", screen.name)
    return comment


@router.post("/{comment_id}/reply", response_model=CommentOut)
async def reply_comment(
    comment_id: str,
    payload: CommentReplyPayload,
    current_user: User = Depends(require_commenter),
    db: AsyncSession = Depends(get_db)
):
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Texto da resposta não pode ser vazio")
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    screen = await _validate_screen_ownership(comment.screen_id, current_user, db, action="comment")
    stamp = datetime.now().strftime("%d/%m %H:%M")
    comment.body = f"{comment.body}\n↳ [{current_user.name} · {stamp}]: {text}"
    await db.commit()
    await db.refresh(comment)
    setattr(comment, "screen_name", screen.name)
    return comment


@router.delete("/{comment_id}")
async def delete_comment(
    comment_id: str,
    current_user: User = Depends(require_commenter),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = result.scalars().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    await _validate_screen_ownership(comment.screen_id, current_user, db, action="comment")
    if comment.author_id != current_user.id and current_user.role not in ["editor", "admin", "owner"]:
        raise HTTPException(status_code=403, detail="Apenas o autor ou editores podem excluir este comentário")
    await db.delete(comment)
    await db.commit()
    return {"status": "deleted", "id": comment_id}


@router.post("/batch-delete")
async def batch_delete_comments(
    payload: CommentBatchDeletePayload,
    current_user: User = Depends(require_commenter),
    db: AsyncSession = Depends(get_db)
):
    if not payload.ids:
        return {"status": "deleted", "deleted_count": 0}
    result = await db.execute(select(Comment).where(Comment.id.in_(payload.ids)))
    comments = result.scalars().all()
    deleted_count = 0
    for c in comments:
        await _validate_screen_ownership(c.screen_id, current_user, db, action="comment")
        await db.delete(c)
        deleted_count += 1
    await db.commit()
    return {"status": "deleted", "deleted_count": deleted_count}

