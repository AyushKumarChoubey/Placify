from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import backend.models  # noqa: F401  (registers all tables)
from backend.config import settings
from backend.routers import (
    analysis,
    applications,
    auth,
    candidates,
    jobs,
    profiles,
    recruiter,
    resumes,
)


app = FastAPI(title="Placify API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error_without_inputs(request, exc: RequestValidationError):
    """Avoid reflecting credentials or resume content in validation responses."""
    safe_errors = [
        {key: value for key, value in error.items() if key not in {"input", "ctx"}}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": safe_errors})

app.include_router(auth.router)
app.include_router(profiles.router)
app.include_router(jobs.router)
app.include_router(applications.router)
app.include_router(candidates.router)
app.include_router(analysis.router)
app.include_router(recruiter.router)
app.include_router(resumes.router)


@app.get("/health", tags=["system"])
def health_check():
    return {"status": "ok"}
