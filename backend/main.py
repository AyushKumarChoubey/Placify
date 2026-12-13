from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import backend.models  # noqa: F401  (registers all tables)
from backend.config import settings
from backend.database import Base, engine
from backend.routers import (
    analysis,
    applications,
    auth,
    candidates,
    jobs,
    profiles,
    recruiter,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Placify API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth.router)
app.include_router(profiles.router)
app.include_router(jobs.router)
app.include_router(applications.router)
app.include_router(candidates.router)
app.include_router(analysis.router)
app.include_router(recruiter.router)


@app.get("/health", tags=["system"])
def health_check():
    return {"status": "ok"}
