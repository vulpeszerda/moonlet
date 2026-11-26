"""주식 메뉴의 서버 쪽(집주인 지시 LEADER-1081, 설계 AR-56) — 사람마다 자기 토스증권 키를 암호화해 두고 자기 것만 조회한다.

- 모든 함수는 user_id를 첫 인자로 받고, 부르는 쪽은 로그인한 사람의 id만 넘긴다. 남의 것을 여는 길은 없다.
- 키가 없으면 "등록하세요"로 끝난다. 다른 곳(실행 환경·맥의 키 파일)에서 대신 가져오지 않는다.
  예외는 한 번짜리 집주인 등록 명령 import_owner.py 하나다.
- 키·토큰·계좌는 예외 글·로그·화면에 넣지 않는다. 예외 글과 ERROR 로그는 Sentry로 나간다(crash_report.py).
- 노바(LEADER-1141, UX-334)는 집주인 주식 대화에서 조회(이 서비스의 같은 함수)와 주문 초안만 한다: 엔진 MCP `moonlet_stock` →
  엔진 훅 → rc_local `/stock/*` → ui/screens/stock_nova.py. 초안은 Orders.draft(made_on="nova")이고 확인·발송으로 가는 길은 없다.
- 주문은 orders.py의 confirm() 하나로만 나간다. 본인 확인 검사기를 넘기지 않으면 늘 거절한다(approval.py).
- 본인 확인은 등록한 Android 휴대폰의 지문 서명이다(approvers.py·attest.py, AR-57). 검사를 끄는 설정은 없다.
"""

from .approval import ApprovalError, Origin
from .approvers import KeyApprover, Phone, Phones
from .errors import StockError
from .orders import Order, Orders
from .service import Registered, StockService

__all__ = ["ApprovalError", "KeyApprover", "Order", "Orders", "Origin", "Phone", "Phones", "Registered", "StockError", "StockService"]
