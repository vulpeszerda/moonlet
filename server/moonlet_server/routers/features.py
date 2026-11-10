from fastapi import APIRouter, HTTPException, status

from ..catalog import FEATURES_BY_KEY
from ..deps import CurrentUser
from ..schemas import FeatureContentOut

router = APIRouter(prefix="/api/features", tags=["features"])


@router.get("/{key}")
def get_feature(key: str, user: CurrentUser) -> FeatureContentOut:
    """더미 기능 화면의 내용. 실제 기능이 생기면 기능별 라우터로 분리한다."""
    feature = FEATURES_BY_KEY.get(key)
    if feature is None or feature.group == "admin":
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if key not in user.role.permission_keys:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "권한이 없습니다")
    name = user.display_name or user.email
    return FeatureContentOut(
        key=key,
        title=feature.title,
        body=f"{name}님({user.role.name})에게 보이는 {feature.title} 더미 화면입니다.",
    )
