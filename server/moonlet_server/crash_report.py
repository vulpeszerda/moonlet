"""서버 예외를 Sentry(조직 stellaforge, 프로젝트 moonlet-server)로 보낸다(LEADER-900, DV-1157).

DSN은 레포에 두지 않는다 — 실행 env `MOONLET_SENTRY_DSN`(또는 비밀 토큰 저장소의 같은 이름)으로만 받는다.
없으면 켜지 않는다(시험·개발 서버는 평소대로).
- 개인정보는 보내지 않는다(send_default_pii 끔).
- 성능 추적(traces)은 켜지 않는다 — 무료 플랜 에러 월 5,000건을 에러에만 쓴다.
- release: SDK 기본값(`SENTRY_RELEASE`, 없으면 이 클론의 `git rev-parse HEAD`) — 운영은 배포 클론의 커밋이 된다.
- environment: `MOONLET_SENTRY_ENVIRONMENT`(기본 production).
FastAPI·logging 연동은 SDK가 알아서 켠다: 처리 안 된 요청 예외와 ERROR 로그가 이벤트가 된다.
"""

import logging

import sentry_sdk

from .config import Settings

log = logging.getLogger(__name__)


def init_sentry(settings: Settings) -> bool:
    if not settings.sentry_dsn:
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        send_default_pii=False,
        traces_sample_rate=None,
    )
    log.info("Sentry 켬: environment=%s", settings.sentry_environment)
    return True
