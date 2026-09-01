from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DB_PATH = Path(__file__).parent.parent / "saas.db"
engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    from saas.models import tables  # noqa: F401 — imports register all models with Base
    Base.metadata.create_all(bind=engine)
    _migrate()


def _migrate():
    """Safely add new columns to existing tables without losing data."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("users")}

    new_cols = {
        "current_title":      'VARCHAR DEFAULT ""',
        "years_experience":   'VARCHAR DEFAULT "0-1"',
        "current_ctc":        'VARCHAR DEFAULT ""',
        "expected_ctc":       'VARCHAR DEFAULT ""',
        "whatsapp":           'VARCHAR DEFAULT ""',
        "bio":                'TEXT DEFAULT ""',
        "degree":             'VARCHAR DEFAULT ""',
        "major":              'VARCHAR DEFAULT ""',
        "college":            'VARCHAR DEFAULT ""',
        "graduation_year":    'VARCHAR DEFAULT ""',
        "skills_primary":     'TEXT DEFAULT "[]"',
        "skills_secondary":   'TEXT DEFAULT "[]"',
        "certifications":     'TEXT DEFAULT "[]"',
        "daily_limit":        "INTEGER DEFAULT 100",
        "blacklist_companies":'TEXT DEFAULT "[]"',
        "work_type_pref":     'TEXT DEFAULT "[]"',
        "experience_level":   'VARCHAR DEFAULT "fresher"',
        "salary_min":         "INTEGER DEFAULT 0",
        "salary_max":         "INTEGER DEFAULT 0",
        "company_type_pref":  'VARCHAR DEFAULT "any"',
        "industry_pref":      'TEXT DEFAULT "[]"',
        "llm_provider":       'VARCHAR DEFAULT ""',
        "llm_key_enc":        'VARCHAR DEFAULT ""',
        "ollama_url":         'VARCHAR DEFAULT "http://localhost:11434"',
        "ollama_model":       'VARCHAR DEFAULT "llama3"',
    }

    with engine.begin() as conn:
        for col, typedef in new_cols.items():
            if col not in existing:
                try:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {col} {typedef}"))
                except Exception:
                    pass
