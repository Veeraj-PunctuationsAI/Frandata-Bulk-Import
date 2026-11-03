"""
app/schemas/auth.py
────────────────────
Auth-related Pydantic schemas.
"""
from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    name: str
    email: str


class UpdateProfileRequest(BaseModel):
    Name: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
