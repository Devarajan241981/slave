import json
import shutil
from pathlib import Path
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from saas.core.database import get_db
from saas.core.security import decrypt
from saas.core.resume_parser import (
    extract_pdf_text, parse_resume, parse_resume_sections,
    extract_pdf_links, _categorize_links,
)
from saas.models.tables import Resume, User
from saas.routers.auth import get_current_user

UPLOADS_DIR = Path(__file__).parent.parent / "uploads"
router = APIRouter(prefix="/api/resumes", tags=["resumes"])


def _user_dir(user_id: int) -> Path:
    d = UPLOADS_DIR / str(user_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


@router.get("")
def list_resumes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    return [
        {
            "id": r.id,
            "label": r.label,
            "filename": r.filename,
            "is_default": r.is_default,
            "uploaded_at": r.uploaded_at.isoformat(),
        }
        for r in resumes
    ]


@router.get("/structured")
def get_structured(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    default_resume = next((r for r in resumes if r.is_default), resumes[0] if resumes else None)
    if not default_resume or not default_resume.parsed_text:
        return {}
    return parse_resume_sections(default_resume.parsed_text, default_resume.file_path or '')


@router.post("")
async def upload_resume(
    label: str = Form("Default"),
    set_default: bool = Form(False),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    dest = _user_dir(user.id) / file.filename
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    if set_default:
        db.query(Resume).filter(Resume.user_id == user.id).update({"is_default": False})

    existing_count = db.query(Resume).filter(Resume.user_id == user.id).count()
    is_first = existing_count == 0

    # Extract text
    parsed_text = extract_pdf_text(str(dest))

    # Parse profile fields (regex + optional AI)
    openai_key = ""
    if user.openai_key_enc:
        try:
            openai_key = decrypt(user.openai_key_enc)
        except Exception:
            pass
    parsed_fields = parse_resume(str(dest), openai_key)

    # Auto-fill contact links from PDF hyperlinks (only if user hasn't set them)
    try:
        cl = _categorize_links(extract_pdf_links(str(dest)))
        if cl.get('linkedin') and not user.linkedin:
            user.linkedin = cl['linkedin']
            parsed_fields['linkedin'] = cl['linkedin']
        if cl.get('github') and not user.github:
            user.github = cl['github']
            parsed_fields['github'] = cl['github']
        if cl.get('portfolio') and not user.portfolio:
            user.portfolio = cl['portfolio']
            parsed_fields['portfolio'] = cl['portfolio']
    except Exception:
        pass

    resume = Resume(
        user_id=user.id,
        label=label,
        filename=file.filename,
        file_path=str(dest),
        parsed_text=parsed_text,
        is_default=set_default or is_first,
    )
    db.add(resume)

    # Auto-populate user profile from parsed fields — only fill blanks
    _str_map = {
        "first_name": "first_name", "last_name": "last_name",
        "phone": "phone", "location": "location",
        "current_title": "current_title", "years_experience": "years_experience",
        "current_ctc": "current_ctc", "expected_ctc": "expected_ctc",
        "bio": "bio", "degree": "degree", "major": "major",
        "college": "college", "graduation_year": "graduation_year",
        "linkedin": "linkedin", "github": "github", "portfolio": "portfolio",
    }
    for pf_key, db_key in _str_map.items():
        if parsed_fields.get(pf_key) and not getattr(user, db_key, ""):
            setattr(user, db_key, parsed_fields[pf_key])

    # JSON list fields
    import json as _json
    for list_key in ("skills_primary", "skills_secondary", "certifications"):
        parsed_list = parsed_fields.get(list_key, [])
        if parsed_list:
            existing = _json.loads(getattr(user, list_key, "[]") or "[]")
            if not existing:
                setattr(user, list_key, _json.dumps(parsed_list))

    db.commit()
    db.refresh(resume)
    return {
        "id": resume.id,
        "label": resume.label,
        "filename": resume.filename,
        "is_default": resume.is_default,
        "parsed_fields": parsed_fields,
        "profile_auto_filled": True,
    }


@router.delete("/{resume_id}")
def delete_resume(
    resume_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = db.query(Resume).filter(Resume.id == resume_id, Resume.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found")
    Path(r.file_path).unlink(missing_ok=True)
    db.delete(r)
    db.commit()
    return {"status": "deleted"}


@router.get("/download-default")
def download_default_resume(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download the user's default resume PDF (for extension file-upload)."""
    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    default = next((r for r in resumes if r.is_default), resumes[0] if resumes else None)
    if not default or not default.file_path or not Path(default.file_path).exists():
        raise HTTPException(status_code=404, detail="No resume uploaded yet")
    data = Path(default.file_path).read_bytes()
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{default.filename}"'},
    )


class TailoredResumeRequest(BaseModel):
    jd_text: str = ""


@router.post("/generate-tailored")
def generate_tailored_resume(
    req: TailoredResumeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate a one-page tailored resume PDF with JD-matched skills highlighted."""
    try:
        from saas.core.resume_generator import generate_resume_pdf
    except ImportError as e:
        raise HTTPException(500, f"PDF generation requires reportlab: pip install reportlab ({e})")

    profile = {
        "first_name":       user.first_name,
        "last_name":        user.last_name,
        "email":            user.email,
        "phone":            user.phone,
        "location":         user.location,
        "current_title":    getattr(user, "current_title", ""),
        "years_experience": getattr(user, "years_experience", "0-1"),
        "current_ctc":      getattr(user, "current_ctc", ""),
        "expected_ctc":     getattr(user, "expected_ctc", ""),
        "bio":              getattr(user, "bio", ""),
        "degree":           getattr(user, "degree", ""),
        "major":            getattr(user, "major", ""),
        "college":          getattr(user, "college", ""),
        "graduation_year":  getattr(user, "graduation_year", ""),
        "skills_primary":   json.loads(getattr(user, "skills_primary", "[]") or "[]"),
        "skills_secondary": json.loads(getattr(user, "skills_secondary", "[]") or "[]"),
        "certifications":   json.loads(getattr(user, "certifications", "[]") or "[]"),
        "linkedin":         user.linkedin,
        "github":           user.github,
        "portfolio":        user.portfolio,
        "notice_period":    user.notice_period,
        "current_company":  getattr(user, "current_company", ""),
    }

    # Attach the uploaded resume path + raw text so the generator can replicate its format
    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    default_r = next((r for r in resumes if r.is_default), resumes[0] if resumes else None)
    if default_r:
        profile['_resume_path'] = default_r.file_path or ''
        profile['_resume_text'] = default_r.parsed_text or ''

    pdf_bytes = generate_resume_pdf(profile, req.jd_text)
    first = (user.first_name or "resume").lower().replace(" ", "_")
    last  = (user.last_name or "").lower().replace(" ", "_")
    fname = f"{first}_{last}_tailored.pdf".strip("_")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.put("/{resume_id}/default")
def set_default(
    resume_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.query(Resume).filter(Resume.user_id == user.id).update({"is_default": False})
    r = db.query(Resume).filter(Resume.id == resume_id, Resume.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found")
    r.is_default = True
    db.commit()
    return {"status": "updated"}
