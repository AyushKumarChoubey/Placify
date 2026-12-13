"""Current-policy consent checks and atomic candidate consent transitions."""

import time

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.models import Resume, ResumeConsentEvent


CURRENT_RESUME_SEARCH_PURPOSE = "recruiter_search"
CURRENT_RESUME_SEARCH_POLICY_VERSION = "resume-search-v2"
RESUME_SEARCH_CONSENT_NOTICE = (
    "Granting consent lets recruiters find and view this active resume. "
    "Revoking consent blocks new recruiter searches and detail requests, but "
    "requests authorized before revocation may finish. Information previously "
    "viewed or copied cannot be recalled."
)


class ResumeNotAvailable(Exception):
    """Raised when a resume is absent, inactive, or owned by another user."""


def _latest_event_id():
    return (
        select(ResumeConsentEvent.id)
        .where(
            ResumeConsentEvent.resume_id == Resume.id,
            ResumeConsentEvent.candidate_id == Resume.user_id,
        )
        .order_by(ResumeConsentEvent.id.desc())
        .limit(1)
        .correlate(Resume)
        .scalar_subquery()
    )


def _latest_event_is(event_type: str, policy_version: str | None = None):
    clauses = [
        ResumeConsentEvent.id == _latest_event_id(),
        ResumeConsentEvent.event_type == event_type,
    ]
    if policy_version is not None:
        clauses.append(ResumeConsentEvent.policy_version == policy_version)
    return exists(select(ResumeConsentEvent.id).where(*clauses))


def current_search_consent_clause():
    """SQL predicate for consent that is enabled under the current policy."""
    return and_(
        Resume.search_enabled.is_(True),
        Resume.deleted_at.is_(None),
        _latest_event_is(
            "granted", policy_version=CURRENT_RESUME_SEARCH_POLICY_VERSION
        ),
    )


def latest_event_is_grant_clause():
    return _latest_event_is("granted")


def current_policy_granted_resume_ids(
    db: Session, candidate_id: int, resume_ids: list[int]
) -> set[int]:
    """Return resume IDs whose latest append-only event grants current policy."""
    if not resume_ids:
        return set()

    latest_events = (
        select(
            ResumeConsentEvent.resume_id.label("resume_id"),
            func.max(ResumeConsentEvent.id).label("event_id"),
        )
        .where(
            ResumeConsentEvent.candidate_id == candidate_id,
            ResumeConsentEvent.resume_id.in_(resume_ids),
        )
        .group_by(ResumeConsentEvent.resume_id)
        .subquery()
    )
    return set(
        db.scalars(
            select(ResumeConsentEvent.resume_id)
            .join(latest_events, ResumeConsentEvent.id == latest_events.c.event_id)
            .where(
                ResumeConsentEvent.event_type == "granted",
                ResumeConsentEvent.policy_version
                == CURRENT_RESUME_SEARCH_POLICY_VERSION,
            )
        ).all()
    )


def _sqlite_locked(error: OperationalError) -> bool:
    message = str(error).lower()
    return "database is locked" in message or "database is busy" in message


def _retry_delay(attempt: int) -> None:
    time.sleep(0.02 * (attempt + 1))


def transition_search_consent(
    db: Session,
    *,
    resume_id: int,
    candidate_id: int,
    grant: bool,
) -> bool:
    """Apply an idempotent consent transition and append its event atomically.

    Returns True when the transition changed consent, False for a repeated
    request already in the requested state.
    """
    dialect_name = db.get_bind().dialect.name
    desired_state = bool(grant)

    for attempt in range(4):
        try:
            # Serialize consent changes for this resume on databases that
            # support row locks. SQLite ignores FOR UPDATE and uses the
            # conditional UPDATE plus bounded busy retry below.
            owned_active_id = db.scalar(
                select(Resume.id)
                .where(
                    Resume.id == resume_id,
                    Resume.user_id == candidate_id,
                    Resume.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if owned_active_id is None:
                raise ResumeNotAvailable

            transition_condition = (
                ~current_search_consent_clause()
                if grant
                else or_(
                    Resume.search_enabled.is_(True),
                    latest_event_is_grant_clause(),
                )
            )
            result = db.execute(
                update(Resume)
                .where(
                    Resume.id == resume_id,
                    Resume.user_id == candidate_id,
                    Resume.deleted_at.is_(None),
                    transition_condition,
                )
                .values(search_enabled=desired_state)
                .execution_options(synchronize_session=False)
            )

            if result.rowcount:
                db.add(
                    ResumeConsentEvent(
                        candidate_id=candidate_id,
                        resume_id=resume_id,
                        event_type="granted" if grant else "revoked",
                        purpose=CURRENT_RESUME_SEARCH_PURPOSE,
                        policy_version=CURRENT_RESUME_SEARCH_POLICY_VERSION,
                        actor_user_id=candidate_id,
                    )
                )
                db.flush()
                db.commit()
                return True

            db.commit()
            return False
        except OperationalError as error:
            db.rollback()
            if dialect_name == "sqlite" and _sqlite_locked(error) and attempt < 3:
                _retry_delay(attempt)
                continue
            raise
        except Exception:
            db.rollback()
            raise

    raise RuntimeError("Consent transition retries were exhausted.")


def deactivate_owned_resume(
    db: Session, *, resume_id: int, candidate_id: int
) -> bool:
    """Soft-delete an owned resume; append revocation when grant is latest.

    Returns True for a new deactivation and False when already deactivated.
    """
    dialect_name = db.get_bind().dialect.name

    for attempt in range(4):
        try:
            owned_id = db.scalar(
                select(Resume.id)
                .where(Resume.id == resume_id, Resume.user_id == candidate_id)
                .with_for_update()
            )
            if owned_id is None:
                raise ResumeNotAvailable

            result = db.execute(
                update(Resume)
                .where(
                    Resume.id == resume_id,
                    Resume.user_id == candidate_id,
                    Resume.deleted_at.is_(None),
                )
                .values(deleted_at=func.now(), search_enabled=False)
                .execution_options(synchronize_session=False)
            )

            if not result.rowcount:
                db.commit()
                return False

            latest_event_type = db.scalar(
                select(ResumeConsentEvent.event_type)
                .where(
                    ResumeConsentEvent.resume_id == resume_id,
                    ResumeConsentEvent.candidate_id == candidate_id,
                )
                .order_by(ResumeConsentEvent.id.desc())
                .limit(1)
            )
            if latest_event_type == "granted":
                db.add(
                    ResumeConsentEvent(
                        candidate_id=candidate_id,
                        resume_id=resume_id,
                        event_type="revoked",
                        purpose=CURRENT_RESUME_SEARCH_PURPOSE,
                        policy_version=CURRENT_RESUME_SEARCH_POLICY_VERSION,
                        actor_user_id=candidate_id,
                    )
                )

            db.flush()
            db.commit()
            return True
        except OperationalError as error:
            db.rollback()
            if dialect_name == "sqlite" and _sqlite_locked(error) and attempt < 3:
                _retry_delay(attempt)
                continue
            raise
        except Exception:
            db.rollback()
            raise

    raise RuntimeError("Resume deactivation retries were exhausted.")
