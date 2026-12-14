"""서버 예외를 Sentry(조직 stellaforge, 프로젝트 moonlet-server)로 보낸다(LEADER-900, DV-1157).

DSN은 레포에 두지 않는다 — 실행 env `MOONLET_SENTRY_DSN`(또는 비밀 토큰 저장소의 같은 이름)으로만 받는다.
없으면 켜지 않는다(시험·개발 서버는 평소대로).
- 개인정보는 보내지 않는다(send_default_pii 끔).
- 앱에서 넣은 값(SDUI form)과 함수 안 값은 보내지 않는다(LEADER-1081, DV-1788): 요청 본문·쿼리·지역 변수·명령 인자를 뺀다.
  DB 오류 문구의 값은 db.make_engine의 hide_parameters가 뺀다. 예외·ERROR 로그의 글은 그대로 나가니 비밀을 넣지 않는다.
- 성능 추적(traces)은 켜지 않는다 — 무료 플랜 에러 월 5,000건을 에러에만 쓴다.
- release: SDK 기본값(`SENTRY_RELEASE`, 없으면 이 클론의 `git rev-parse HEAD`) — 운영은 배포 클론의 커밋이 된다.
- environment: `MOONLET_SENTRY_ENVIRONMENT`(기본 production).
FastAPI·logging 연동은 SDK가 알아서 켠다: 처리 안 된 요청 예외와 ERROR 로그가 이벤트가 된다.
"""

import logging

import sentry_sdk

from .config import Settings

log = logging.getLogger(__name__)


def _before_send(event, hint):
    # 요청 주소의 쿼리에는 파일 경로·첨부 서명(sig)이 있다 — 접근 로그(main._HideQuery, issue #832)와 같은 기준으로 뺀다.
    event.get("request", {}).pop("query_string", None)
    return event


def _before_breadcrumb(crumb, hint):
    if "tossinvest.com" in str(crumb):  # 어떤 종목을 봤는지도 남기지 않는다
        return None
    data = crumb.get("data") or {}
    data.pop("http.query", None)
    data.pop("http.fragment", None)
    if crumb.get("category") == "subprocess":  # 명령 이름만 — 인자에는 앱에서 쓴 글·이메일이 있다(tf.TfCli.ticket)
        crumb["message"] = (crumb.get("message") or "").split(" ", 1)[0]
    return crumb


def init_sentry(settings: Settings) -> bool:
    if not settings.sentry_dsn:
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        send_default_pii=False,
        traces_sample_rate=None,
        # 바깥 요청에 추적 헤더(sentry-trace·baggage)를 붙이지 않는다 — 공공데이터포털 게이트웨이가 이 헤더가 붙은 요청을
        # 400 INVALID_REQUEST_PARAMETER_ERROR로 거절한다(출근 알림 날씨·공휴일, DV-13622). 받는 쪽에 Sentry가 있는 서비스는 없다.
        trace_propagation_targets=[],
        include_local_variables=False,
        max_request_body_size="never",
        before_send=_before_send,
        before_breadcrumb=_before_breadcrumb,
    )
    log.info("Sentry 켬: environment=%s", settings.sentry_environment)
    return True
