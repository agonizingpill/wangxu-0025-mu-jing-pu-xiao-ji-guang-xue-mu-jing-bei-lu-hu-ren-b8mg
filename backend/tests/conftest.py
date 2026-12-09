import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Route modules import core.config at import time; give deterministic test
# defaults. The PostgreSQL integration suite overrides DATABASE_URL below.
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("PROJECT_ID", "spectrum-test")
os.environ.setdefault("JWT_SECRET", "0123456789abcdef0123456789abcdef")
