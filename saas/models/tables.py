from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime,
    Text, ForeignKey, Float,
)
from sqlalchemy.orm import relationship
from saas.core.database import Base


class User(Base):
    __tablename__ = "users"

    id            = Column(Integer, primary_key=True, index=True)
    email         = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    first_name    = Column(String, default="")
    last_name     = Column(String, default="")
    phone         = Column(String, default="")
    linkedin      = Column(String, default="")
    github        = Column(String, default="")
    portfolio     = Column(String, default="")
    location      = Column(String, default="Bangalore, India")
    notice_period = Column(String, default="Immediate")

    # Personal details
    date_of_birth     = Column(String, default="")
    gender            = Column(String, default="")
    profile_photo_url = Column(String, default="")
    address           = Column(String, default="")
    pincode           = Column(String, default="")
    nationality       = Column(String, default="Indian")

    # Professional details
    current_title     = Column(String, default="")
    years_experience  = Column(String, default="0-1")
    current_ctc       = Column(String, default="")
    expected_ctc      = Column(String, default="")
    current_company   = Column(String, default="")
    whatsapp          = Column(String, default="")
    bio               = Column(Text, default="")

    # Education
    degree            = Column(String, default="")
    major             = Column(String, default="")
    college           = Column(String, default="")
    graduation_year   = Column(String, default="")

    # Skills
    skills_primary    = Column(Text, default="[]")   # JSON list
    skills_secondary  = Column(Text, default="[]")   # JSON list
    certifications    = Column(Text, default="[]")   # JSON list

    # Job preferences
    openai_key_enc    = Column(String, default="")
    llm_provider      = Column(String, default="")   # "claude" | "ollama" | ""
    llm_key_enc       = Column(String, default="")   # encrypted API key (Claude)
    ollama_url        = Column(String, default="http://localhost:11434")
    ollama_model      = Column(String, default="llama3")
    min_score         = Column(Integer, default=50)
    daily_limit       = Column(Integer, default=100)
    target_roles      = Column(Text, default="[]")
    target_locations  = Column(Text, default="[]")
    exclude_keywords  = Column(Text, default="[]")
    blacklist_companies = Column(Text, default="[]")
    work_type_pref    = Column(Text, default="[]")   # remote/hybrid/onsite
    experience_level  = Column(String, default="fresher")
    salary_min        = Column(Integer, default=0)
    salary_max        = Column(Integer, default=0)
    company_type_pref = Column(String, default="any")  # startup/mnc/any
    industry_pref     = Column(Text, default="[]")

    api_key    = Column(String, unique=True, index=True, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    is_active  = Column(Boolean, default=True)

    resumes     = relationship("Resume",            back_populates="user", cascade="all, delete-orphan")
    credentials = relationship("PortalCredential",  back_populates="user", cascade="all, delete-orphan")
    runs        = relationship("AgentRun",          back_populates="user", cascade="all, delete-orphan")
    applications = relationship("Application",      back_populates="user", cascade="all, delete-orphan")


class Resume(Base):
    __tablename__ = "resumes"

    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id"), nullable=False)
    label       = Column(String, default="Default")      # "AI-focused", "Backend", etc.
    filename    = Column(String, nullable=False)
    file_path   = Column(String, nullable=False)
    parsed_text = Column(Text, default="")               # extracted text for AI tailoring
    is_default  = Column(Boolean, default=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="resumes")


class PortalCredential(Base):
    __tablename__ = "portal_credentials"

    id           = Column(Integer, primary_key=True, index=True)
    user_id      = Column(Integer, ForeignKey("users.id"), nullable=False)
    portal       = Column(String, nullable=False)   # naukri, linkedin, wellfound…
    email        = Column(String, default="")
    password_enc = Column(String, default="")       # Fernet-encrypted

    user = relationship("User", back_populates="credentials")


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id            = Column(Integer, primary_key=True, index=True)
    user_id       = Column(Integer, ForeignKey("users.id"), nullable=False)
    started_at    = Column(DateTime, default=datetime.utcnow)
    finished_at   = Column(DateTime, nullable=True)
    status        = Column(String, default="running")  # running | done | failed
    applied_count = Column(Integer, default=0)
    skipped_count = Column(Integer, default=0)
    failed_count  = Column(Integer, default=0)
    error_count   = Column(Integer, default=0)
    log_text      = Column(Text, default="")

    user = relationship("User", back_populates="runs")


class Application(Base):
    __tablename__ = "applications"

    id          = Column(Integer, primary_key=True, index=True)
    user_id     = Column(Integer, ForeignKey("users.id"), nullable=False)
    run_id      = Column(Integer, ForeignKey("agent_runs.id"), nullable=True)
    company     = Column(String, default="")
    role        = Column(String, default="")
    location    = Column(String, default="")
    work_type   = Column(String, default="")
    salary      = Column(String, default="")
    match_score = Column(Float, default=0)
    status      = Column(String, default="")    # applied | failed | skipped | error
    source      = Column(String, default="")    # GREENHOUSE | LEVER | ASHBY | LINKEDIN…
    source_url  = Column(String, default="")
    detail      = Column(Text, default="")      # reason for skip/fail/error
    applied_at  = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="applications")
