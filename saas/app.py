from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from saas.core.database import init_db
from saas.routers import auth, profile, resumes, credentials, agent, applications

app = FastAPI(title="JobBR — Autonomous Job Agent SaaS", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(resumes.router)
app.include_router(credentials.router)
app.include_router(agent.router)
app.include_router(applications.router)

STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

TEMPLATE = Path(__file__).parent / "templates" / "app.html"


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse(
        content=TEMPLATE.read_text(),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache"}
    )


@app.on_event("startup")
def startup():
    init_db()
