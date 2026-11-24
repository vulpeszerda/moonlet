"""기기 주인 바꾸기(issue #821).

같은 설치에서 다른 계정으로 로그인하면 기기(Device) 주인이 바뀐다(/api/devices, /ws 첫 프레임).
그 기능은 그대로 두되, 앞 주인에게 묶여 있던 것은 새 주인에게 넘기지 않는다.
- 앞 주인 앞으로 온 아직 못 받은 전달(PENDING Delivery) — 지우지 않고 분리해 둔다.
  다시 보내기(replay_pending)·ack·푸시는 지금 주인 앞 메시지만 다룬다(issue #588). 앞 주인이 그 기기로 돌아오면 그대로 받는다.
- 그 기기의 VPN peer — 지운다. 새 주인이 VPN을 켜면 앱이 /api/vpn/peer로 다시 등록한다.
- 푸시 토큰 — 비운다. 새 주인 앱이 /api/devices로 다시 올린다.
- 원격 조종의 마지막 rc_state(메모리) — 부르는 쪽이 RemoteControl.forget으로 지운다.
주인이 바뀔 때마다 경고 기록을 남긴다(누가 누구의 기기를 가져갔나).
"""

import logging

from .models import Device, VpnPeer

log = logging.getLogger(__name__)


def change_owner(session, device: Device, user_id: int, via: str) -> int | None:
    """device 주인을 user_id로 바꾸고 앞 주인 것을 정리한다. 바뀌었으면 앞 주인 id, 같으면 None. commit은 부르는 쪽."""
    previous = device.user_id
    if previous == user_id:
        return None
    peer = session.get(VpnPeer, device.id)
    if peer is not None:
        session.delete(peer)
    device.user_id = user_id
    device.push_token = None
    # ERROR라야 Sentry 이벤트가 된다(crash_report: 기본 연동은 ERROR부터) — 일어나면 집주인에게 다시 묻는다(UP-306, issue #850)
    log.error("기기 주인이 바뀜(%s) device=%s user %s → %s, VPN peer %s",
              via, device.id, previous, user_id, "지움" if peer is not None else "없음")
    return previous
