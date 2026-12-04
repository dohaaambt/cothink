import hashlib, hmac, os
from datetime import datetime, timedelta, timezone
import jwt
from .config import SECRET_KEY, TOKEN_MINUTES


def hash_password(mdp: str) -> str:
    sel = os.urandom(8).hex()
    h = hashlib.pbkdf2_hmac("sha256", mdp.encode(), sel.encode(), 100_000).hex()
    return f"{sel}${h}"


def verify_password(mdp: str, stocke: str) -> bool:
    sel, h = stocke.split("$")
    test = hashlib.pbkdf2_hmac("sha256", mdp.encode(), sel.encode(), 100_000).hex()
    return hmac.compare_digest(h, test)


def create_token(user_id: int, profil: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({"sub": str(user_id), "profil": profil, "exp": exp}, SECRET_KEY, "HS256")


def decode_token(token: str):
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
