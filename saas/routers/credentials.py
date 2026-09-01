import sys
import threading
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from saas.core.database import get_db
from saas.core.security import encrypt
from saas.models.tables import PortalCredential, User
from saas.routers.auth import get_current_user

router = APIRouter(prefix="/api/credentials", tags=["credentials"])

PORTALS = ["linkedin", "naukri", "wellfound", "internshala", "cutshort", "instahyre", "indeed"]

# Track in-progress session setups: portal -> status string
_session_status: dict[str, str] = {}

ENGINE = str(Path(__file__).parent.parent.parent / "engine")


class CredentialSave(BaseModel):
    portal: str
    email: str
    password: str = ""


@router.get("")
def get_credentials(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    creds = db.query(PortalCredential).filter(PortalCredential.user_id == user.id).all()
    cred_map = {c.portal: c for c in creds}
    return [
        {
            "portal": p,
            "email": cred_map[p].email if p in cred_map else "",
            "has_password": bool(cred_map[p].password_enc) if p in cred_map else False,
        }
        for p in PORTALS
    ]


@router.put("")
def save_credential(
    req: CredentialSave,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cred = db.query(PortalCredential).filter(
        PortalCredential.user_id == user.id,
        PortalCredential.portal == req.portal,
    ).first()

    if cred:
        cred.email = req.email
        if req.password:
            cred.password_enc = encrypt(req.password)
    else:
        cred = PortalCredential(
            user_id=user.id,
            portal=req.portal,
            email=req.email,
            password_enc=encrypt(req.password) if req.password else "",
        )
        db.add(cred)

    db.commit()
    return {"status": "saved"}


@router.post("/session/{portal}")
def start_session_setup(
    portal: str,
    user: User = Depends(get_current_user),
):
    """Open a visible browser so user can complete Google login. Saves session cookies."""
    if portal not in PORTALS:
        raise HTTPException(400, f"Unknown portal: {portal}")
    if _session_status.get(portal) == "running":
        return {"status": "running", "message": "Session setup already in progress"}

    def _run():
        _session_status[portal] = "running"
        try:
            sys.path.insert(0, ENGINE)
            from session_setup import setup_portal_session
            ok = setup_portal_session(portal, on_status=lambda msg: None)
            _session_status[portal] = "done" if ok else "failed"
        except Exception as e:
            _session_status[portal] = f"error: {str(e)[:80]}"

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "started", "message": f"Browser opening for {portal} — complete Google login in the popup window"}


@router.get("/session/{portal}")
def get_session_status(portal: str, user: User = Depends(get_current_user)):
    """Check session setup status and whether cookies exist."""
    try:
        sys.path.insert(0, ENGINE)
        from session_setup import get_session_status as _get_status
        sessions = _get_status()
        info = sessions.get(portal, {"has_session": False, "cookie_count": 0})
    except Exception:
        info = {"has_session": False, "cookie_count": 0}
    return {
        "portal": portal,
        "has_session": info.get("has_session", False),
        "cookie_count": info.get("cookie_count", 0),
        "setup_status": _session_status.get(portal, "idle"),
    }


@router.get("/sessions")
def get_all_sessions(user: User = Depends(get_current_user)):
    """Return session cookie status for all portals."""
    try:
        sys.path.insert(0, ENGINE)
        from session_setup import get_session_status as _get_status
        return _get_status()
    except Exception:
        return {}
