import jwt
from app.config import SECRET_KEY
from app.routers.m2_presences import QR_SECONDES, creer_token_qr


def test_qr_dure_20_secondes():
    assert QR_SECONDES == 20
    data = jwt.decode(creer_token_qr(1), SECRET_KEY, algorithms=["HS256"])
    assert data["exp"] > 0
