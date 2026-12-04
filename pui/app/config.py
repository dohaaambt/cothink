import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'pui.db'}")
SECRET_KEY = os.getenv("SECRET_KEY", "pui-hackathon-cle-de-demo")
TOKEN_MINUTES = 480
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", BASE_DIR / "uploads"))
MAX_UPLOAD_MB = 20
DEMO_PASSWORD = "demo1234"
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")