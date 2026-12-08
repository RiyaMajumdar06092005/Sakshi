"""URL routes for vision_api."""

from django.urls import path

from . import auth_views, views

urlpatterns = [
    path("health", views.health_check, name="health"),
    path("api/detect-frame", views.detect_frame_upload, name="detect_frame"),
    path("api/detect-base64", views.detect_frame_base64, name="detect_base64"),
    path("api/voice-command", views.voice_command, name="voice_command"),
    path("api/tts", views.text_to_speech, name="tts"),
    path("api/auth/register", auth_views.register_user, name="auth_register"),
    path("api/auth/login", auth_views.login_user, name="auth_login"),
    path("api/auth/me", auth_views.current_user, name="auth_me"),
    path("api/auth/logout", auth_views.logout_user, name="auth_logout"),
]
