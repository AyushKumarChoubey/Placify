"""Create demo accounts for local demos. Safe to re-run (idempotent).

Usage (from project root, with DATABASE_URL set to your LOCAL database):
    python -m backend.scripts.seed_demo

Public registration only creates seekers, so this is how a recruiter
account is created for local demonstrations. Synthetic data only.
"""
from sqlalchemy import select

from backend.database import SessionLocal
from backend.models import RecruiterProfile, SeekerProfile, User
from backend.services.security import hash_password

DEMO_PASSWORD = "Demo@12345"

ACCOUNTS = [
    ("recruiter@placify.demo", "recruiter"),
    ("seeker@placify.demo", "seeker"),
]


def main() -> None:
    db = SessionLocal()
    try:
        for email, role in ACCOUNTS:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(
                    email=email,
                    password_hash=hash_password(DEMO_PASSWORD),
                    role=role,
                )
                db.add(user)
                db.flush()
                if role == "recruiter":
                    db.add(
                        RecruiterProfile(
                            user_id=user.id,
                            company="Demo Corp",
                            contact="Demo Recruiter",
                            website="https://example.com",
                        )
                    )
                else:
                    db.add(
                        SeekerProfile(
                            user_id=user.id,
                            name="Demo Seeker",
                            headline="Python Developer",
                            skills="Python, FastAPI, SQL, React",
                            location="Kolkata",
                        )
                    )
                print(f"created  {role:9s} {email}")
            else:
                print(f"exists   {role:9s} {email}")
        db.commit()
    finally:
        db.close()
    print(f"\nPassword for both demo accounts: {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
