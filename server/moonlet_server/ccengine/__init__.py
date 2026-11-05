"""Claude Code 세션 엔진(설계 AR-30). 운영 서버와 따로 도는 launchd 프로세스.

이 맥에서 턴마다 `claude -p` 자식 프로세스를 띄우고, Moonlet 서버는 127.0.0.1:8793에서 이 엔진을 부른다.
**Moonlet 서버 모듈(db·config·models …)을 import하지 않는다** — "엔진 코드가 바뀌었나"를 이 폴더 하나로 판단한다.
표준 라이브러리 + fastapi·uvicorn만 쓴다.
"""

VERSION = "1"
