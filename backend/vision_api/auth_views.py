"""Authentication API views (register, login, profile, logout) for SAKSHI."""

from __future__ import annotations

import re
from typing import Optional

from django.contrib.auth.models import User
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

TOKEN_MAX_AGE_SECONDS = 7 * 24 * 60 * 60  # 7 days
_signer = TimestampSigner(salt="sakshi-auth-v1")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def create_auth_token(user: User) -> str:
    """Issue a signed timestamped token containing the user's primary key."""
    return _signer.sign(str(user.pk))


def get_user_from_request(request) -> Optional[User]:
    """Extract and verify Bearer token from Authorization header."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header[7:].strip()
    if not token:
        return None
    try:
        user_id = _signer.unsign(token, max_age=TOKEN_MAX_AGE_SECONDS)
        return User.objects.filter(pk=int(user_id), is_active=True).first()
    except (BadSignature, SignatureExpired, ValueError):
        return None


def serialize_user(user: User) -> dict:
    """Return safe public user profile fields."""
    return {
        "id": user.pk,
        "name": user.first_name or user.username,
        "email": user.email,
    }


@api_view(["POST"])
@parser_classes([JSONParser])
def register_user(request) -> Response:
    data = request.data or {}
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if len(name) < 2:
        return Response(
            {"error": "Please enter your full name (at least 2 characters)."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not _EMAIL_RE.match(email):
        return Response(
            {"error": "Please enter a valid email address."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if len(password) < 6:
        return Response(
            {"error": "Password must be at least 6 characters long."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if User.objects.filter(email=email).exists() or User.objects.filter(username=email).exists():
        return Response(
            {"error": "An account with this email already exists."},
            status=status.HTTP_409_CONFLICT,
        )

    user = User.objects.create_user(
        username=email,
        email=email,
        password=password,
        first_name=name,
    )
    token = create_auth_token(user)
    return Response(
        {"user": serialize_user(user), "token": token},
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@parser_classes([JSONParser])
def login_user(request) -> Response:
    data = request.data or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not email or not password:
        return Response(
            {"error": "Email and password are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = User.objects.filter(email=email, is_active=True).first()
    if user is None or not user.check_password(password):
        return Response(
            {"error": "Invalid email or password."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    token = create_auth_token(user)
    return Response({"user": serialize_user(user), "token": token})


@api_view(["GET"])
def current_user(request) -> Response:
    user = get_user_from_request(request)
    if user is None:
        return Response(
            {"error": "Authentication required."},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    return Response({"user": serialize_user(user)})


@api_view(["POST"])
def logout_user(request) -> Response:
    return Response({"status": "logged_out"})
