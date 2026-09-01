from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from saas.core.database import get_db
from saas.models.tables import Application, User
from saas.routers.auth import get_current_user

router = APIRouter(prefix="/api/applications", tags=["applications"])


@router.get("")
def get_applications(
    status: str = Query(""),
    company: str = Query(""),
    limit: int = Query(200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Application).filter(Application.user_id == user.id)
    if status:
        q = q.filter(Application.status == status)
    if company:
        q = q.filter(Application.company.ilike(f"%{company}%"))
    apps = q.order_by(Application.applied_at.desc()).limit(limit).all()
    return [
        {
            "id": a.id,
            "company": a.company,
            "role": a.role,
            "location": a.location,
            "score": a.match_score,
            "status": a.status,
            "source": a.source,
            "url": a.source_url,
            "detail": getattr(a, "detail", "") or "",
            "applied_at": a.applied_at.isoformat() if a.applied_at else "",
        }
        for a in apps
    ]


@router.get("/stats")
def get_stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    apps = db.query(Application).filter(Application.user_id == user.id).all()
    applied = [a for a in apps if a.status == "applied"]
    return {
        "total_applications": len(applied),
        "failed": sum(1 for a in apps if a.status == "failed"),
        "errors": sum(1 for a in apps if a.status == "error"),
        "skipped": sum(1 for a in apps if "skipped" in (a.status or "")),
        "unique_companies": len({a.company for a in applied}),
        "total_logged": len(apps),
    }
