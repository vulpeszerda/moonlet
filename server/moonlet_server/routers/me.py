from typing import Annotated

from fastapi import APIRouter, Header

from ..deps import CurrentUser, SettingsDep
from ..schemas import MeOut
from ..views import me_out

router = APIRouter(prefix="/api", tags=["me"])

# 앱 렌더러 버전(SDUI와 같은 헤더). 메뉴 목록이 앱마다 다를 수 있다(views.shown_keys). 옛 앱은 안 보낸다.
UiVersion = Annotated[int, Header(alias="X-Moonlet-UI")]


@router.get("/me")
def get_me(user: CurrentUser, version: UiVersion = 0) -> MeOut:
    return me_out(user, version)


@router.get("/config")
def get_public_config(settings: SettingsDep) -> dict:
    """로그인 전 클라이언트가 어떤 로그인 수단을 보여줄지 결정하는 데 쓴다."""
    return {"dev_auth": settings.dev_auth, "google_auth": bool(settings.google_client_id_list)}
