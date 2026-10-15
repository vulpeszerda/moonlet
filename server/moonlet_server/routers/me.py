from fastapi import APIRouter

from ..deps import CurrentUser, SettingsDep
from ..schemas import MeOut
from ..views import me_out

router = APIRouter(prefix="/api", tags=["me"])


@router.get("/me")
def get_me(user: CurrentUser) -> MeOut:
    return me_out(user)


@router.get("/config")
def get_public_config(settings: SettingsDep) -> dict:
    """로그인 전 클라이언트가 어떤 로그인 수단을 보여줄지 결정하는 데 쓴다."""
    return {"dev_auth": settings.dev_auth, "google_auth": bool(settings.google_client_id_list)}
