"""Shared test environment. Set before any test module imports the app (config reads the environment at import)."""
import os
import tempfile

os.environ.setdefault("KEEN_DATA", tempfile.mkdtemp())
os.environ.setdefault("KEEN_AUTH", "access")
os.environ.setdefault("KEEN_ACCESS_TEAM", "example")
os.environ.setdefault("KEEN_ACCESS_AUD", "test-aud")
os.environ.setdefault("KEEN_PUBLIC_HOST", "keen.example.test")
os.environ.setdefault("TZ", "UTC")
