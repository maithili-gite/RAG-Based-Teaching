import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.database import get_db_connection
from app.services.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_user(payload: RegisterRequest):
    clean_name = payload.full_name.strip()
    clean_email = payload.email.strip().lower()

    if not clean_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name is required.",
        )
    if not _EMAIL_RE.match(clean_email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid email address.",
        )

    user_id = str(uuid.uuid4())
    pw_hash = hash_password(payload.password)

    with get_db_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = %s",
            (clean_email,),
        ).fetchone()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists. Please sign in.",
            )

        row = conn.execute(
            """
            INSERT INTO users (id, full_name, email, password_hash)
            VALUES (%s, %s, %s, %s)
            RETURNING id, full_name, email, created_at
            """,
            (user_id, clean_name, clean_email, pw_hash),
        ).fetchone()
        conn.commit()

    token = create_access_token(row["id"], row["email"], row["full_name"])
    return {
        "status": "success",
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": row["id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "created_at": row["created_at"].isoformat()
            if hasattr(row["created_at"], "isoformat")
            else str(row["created_at"]),
        },
    }


@router.post("/login")
def login_user(payload: LoginRequest):
    clean_email = payload.email.strip().lower()

    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT id, full_name, email, password_hash, created_at FROM users WHERE email = %s",
            (clean_email,),
        ).fetchone()

    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(row["id"], row["email"], row["full_name"])
    return {
        "status": "success",
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": row["id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "created_at": row["created_at"].isoformat()
            if hasattr(row["created_at"], "isoformat")
            else str(row["created_at"]),
        },
    }


@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user)):
    return {
        "status": "success",
        "user": current_user,
    }
