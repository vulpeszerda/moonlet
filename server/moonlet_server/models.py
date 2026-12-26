from datetime import UTC, datetime
from enum import StrEnum

from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint, event, func, insert, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class UserStatus(StrEnum):
    INVITED = "invited"  # 초대됐지만 아직 로그인한 적 없음
    ACTIVE = "active"
    DISABLED = "disabled"


class Role(Base):
    __tablename__ = "roles"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    is_system: Mapped[bool] = mapped_column(default=False)

    permissions: Mapped[list["RolePermission"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def permission_keys(self) -> set[str]:
        return {p.permission_key for p in self.permissions}


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_key: Mapped[str] = mapped_column(
        ForeignKey("roles.key", ondelete="CASCADE"), primary_key=True
    )
    permission_key: Mapped[str] = mapped_column(String(64), primary_key=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(128))
    picture_url: Mapped[str | None] = mapped_column(String(1024))
    role_key: Mapped[str] = mapped_column(ForeignKey("roles.key"))
    status: Mapped[UserStatus] = mapped_column(String(16), default=UserStatus.INVITED)
    is_owner: Mapped[bool] = mapped_column(default=False)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_login_at: Mapped[datetime | None]

    role: Mapped[Role] = relationship(lazy="joined")


class RetiredUserId(Base):
    """지운 구성원의 id. 새 구성원에게 다시 주지 않으려고 남긴다(issue #817).

    users 표는 AUTOINCREMENT 없이 만들어져, SQLite가 가장 큰 id를 지우면 그 id를 다음 사람에게 다시 준다.
    그러면 지운 사람의 옛 토큰·서명 링크·Record 속 user id가 새 사람 것이 된다.
    기존 users 표를 다시 만들지 않으려고(운영 DB 기존 표 변경) 새 표에 둔다(UP-76).
    """

    __tablename__ = "retired_user_ids"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    retired_at: Mapped[datetime] = mapped_column(default=utcnow)


class SessionCut(Base):
    """'모든 기기 로그아웃'(issue #822): 이 사람의 토큰 중 not_before(epoch 초)보다 먼저 나온 것은 받지 않는다.

    issue가 말한 token_version과 같은 일을 한다 — 버전 대신 끊은 시각을 두고 토큰에 처음부터 있는 iat와 비교한다.
    그래서 새 claim이 필요 없고 행이 없는 사람(=지금 모두)의 토큰은 그대로 통한다.
    기존 users 표에 열을 더하지 않으려고(운영 DB 기존 표 변경) 새 표에 둔다(UP-76).
    """

    __tablename__ = "session_cuts"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    not_before: Mapped[int]


class RevokedSession(Base):
    """로그아웃한 기기 하나의 토큰(issue #822). 토큰은 (사람, iat)로 가린다 — 지금 나간 토큰에도 처음부터 있는 값이다.

    expires_at이 지나면 토큰이 어차피 안 통하므로 행을 지운다(새로 넣을 때 함께 치운다).
    """

    __tablename__ = "revoked_sessions"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    issued_at: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    expires_at: Mapped[int] = mapped_column(index=True)


@event.listens_for(User, "before_insert")
def _fresh_user_id(_mapper, connection, target: User) -> None:
    """새 구성원 id = 지금 있는 id와 지운 id를 통틀어 가장 큰 것 + 1."""
    if target.id is None:
        top = max(
            connection.scalar(select(func.max(User.id))) or 0,
            connection.scalar(select(func.max(RetiredUserId.id))) or 0,
        )
        target.id = top + 1


@event.listens_for(User, "after_delete")
def _retire_user_id(_mapper, connection, target: User) -> None:
    connection.execute(insert(RetiredUserId).values(id=target.id, retired_at=utcnow()))


class Device(Base):
    """앱 설치 하나. id는 클라이언트가 처음 실행할 때 만들어 디스크에 보관하는 UUID다."""

    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(16))  # android | ios | desktop | web
    push_token: Mapped[str | None] = mapped_column(String(512), index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)


class FileDeviceName(Base):
    """파일 탐색기 대상(맥미니 `server`·데스크톱 기기)의 별칭과 마지막으로 알린 이름·OS(LEADER-1361 1번).

    기기 이름(host)·OS는 연결 중 rc_state로만 알아서, 꺼지거나 서버를 다시 켜면 "기기 280458f4"로 보였다.
    여기 남겨 꺼진 뒤에도 이름으로 보인다. 기존 devices 표에 열을 더하지 않으려고 새 표에 둔다(UP-76).
    """

    __tablename__ = "file_device_names"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    alias: Mapped[str | None] = mapped_column(String(40))
    host: Mapped[str | None] = mapped_column(String(255))
    os: Mapped[str | None] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class FileDirCache(Base):
    """꺼진 기기의 "마지막으로 본 목록"(LEADER-1361 2번, UX-434). 기기 폴더를 읽을 때마다 기기마다 최근 50개까지 남긴다.

    path ""는 시작 정보(roots). entries는 그때 받은 응답 그대로(JSON). 새 빈 표(UP-76)."""

    __tablename__ = "file_dir_cache"
    __table_args__ = (UniqueConstraint("device_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(String(4096))
    entries: Mapped[dict[str, Any]] = mapped_column(JSON)
    seen_at: Mapped[datetime] = mapped_column(default=utcnow)


class FileDeviceWake(Base):
    """데스크톱 기기가 켜져 있을 때 알린 MAC 주소(유선 우선)와 사설 IP — 꺼진 뒤 Wake-on-LAN으로 깨울 때 쓴다(LEADER-1361 2번). 새 빈 표(UP-76)."""

    __tablename__ = "file_device_wake"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mac: Mapped[str] = mapped_column(String(17))
    ip: Mapped[str | None] = mapped_column(String(45))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class ComputeJob(Base):
    """데스크톱 PC에 빌려 맡기는 계산 작업 하나(범용 작업 프로토콜, 집주인 지시 LEADER-1480 — compute.py, docs/compute-jobs.md).

    시각은 epoch 초(float). 상태: queued → offered → running → done|failed · queued → expired · 끝나지 않은 것 → cancelled.
    새 빈 표라 기존 표는 바꾸지 않는다(UP-76).
    """

    __tablename__ = "compute_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    sfw: Mapped[bool] = mapped_column(default=True)
    origin: Mapped[str] = mapped_column(String(64), default="")
    state: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    created_at: Mapped[float]
    updated_at: Mapped[float]
    wait_until: Mapped[float]  # 이때까지 맡을 기기가 없으면 expired — 부른 쪽이 대비책(맥미니·RunPod)으로
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    device_id: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[float | None]
    started_at: Mapped[float | None]  # 이번 시도를 기기가 받은(claim) 때 — kind마다 정한 최대 시간을 여기서 잰다
    progress: Mapped[int] = mapped_column(default=0)
    input_name: Mapped[str] = mapped_column(String(255), default="")
    input_size: Mapped[int] = mapped_column(default=0)
    input_sha256: Mapped[str] = mapped_column(String(64), default="")
    output_size: Mapped[int | None]
    output_sha256: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(32))
    error_message: Mapped[str | None] = mapped_column(String(300))


class FilesTidy(Base):
    """파일 노바 주간 정리안 하나(LEADER-1362 3번, 명세 UX-435 — files_tidy.py).

    items = [{device, target, path, action: move|trash|mkdir|rename, to?, reason}] (100건까지), notes = 못 본 기기 한 줄들.
    state: open(집주인이 아직 안 봄·안 끝냄) → done(실행함) · dismissed(이번 주는 됐어 · 새 정리안이 나옴). 새 표라 기존 표는 바꾸지 않는다(UP-76).
    """

    __tablename__ = "files_tidy"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    items_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # {"items": [...], "notes": [...], "more": N}
    summary: Mapped[str] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(16), default="open", index=True)


class FilesReadAllow(Base):
    """파일 노바가 스스로 읽어도 되는 폴더(LEADER-1362 1번 2단계, 명세 UX-435 · 집주인 결정 UP-417 D — files_scope.py).

    기본 세 폴더(문서·다운로드·데스크톱)는 표 없이 읽는다. 그 밖은 집주인이 허락한 줄(allowed 참)만,
    기본 폴더를 빼 달라고 하면 allowed 거짓 줄. device는 도구의 target(맥미니 server · 연결된 PC id · local). 새 표(UP-76).
    """

    __tablename__ = "files_read_allow"
    __table_args__ = (UniqueConstraint("device", "folder"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    device: Mapped[str] = mapped_column(String(128))
    folder: Mapped[str] = mapped_column(String(4096))
    allowed: Mapped[bool] = mapped_column(default=True)
    added_at: Mapped[datetime] = mapped_column(default=utcnow)


class FileFavorite(Base):
    """'파일' 첫 화면 즐겨찾기 폴더(LEADER-1361 5번). 집주인 계정 하나 기준이라 사용자 열이 없다. 새 표(UP-76)."""

    __tablename__ = "file_favorites"

    target: Mapped[str] = mapped_column(String(64), primary_key=True)
    path: Mapped[str] = mapped_column(String(4096), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(default=utcnow)


class FileRecent(Base):
    """'파일' 첫 화면 최근 연 파일(LEADER-1361 5번) — 파일 메뉴에서 미리보기·뷰어로 열거나 받을 때 앱이 쌓는다. 서재는 쌓지 않는다. 새 표(UP-76)."""

    __tablename__ = "file_recent"

    target: Mapped[str] = mapped_column(String(64), primary_key=True)
    path: Mapped[str] = mapped_column(String(4096), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    opened_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class FileTrash(Base):
    """Moonlet에서 휴지통으로 보낸 것(LEADER-1361 9번, UX-434) — 원래 자리와 휴지통 안 자리. 되살리면 줄을 지운다.
    trash_path가 없으면(옛 데스크톱 앱) 되살릴 수 없다. 30일 지난 줄은 목록에서만 뺀다(파일은 지우지 않는다). 새 표(UP-76)."""

    __tablename__ = "file_trash"

    id: Mapped[int] = mapped_column(primary_key=True)
    target: Mapped[str] = mapped_column(String(64), index=True)
    orig_path: Mapped[str] = mapped_column(String(4096))
    trash_path: Mapped[str | None] = mapped_column(String(4096), nullable=True)
    by: Mapped[str] = mapped_column(String(16), default="owner")
    log_id: Mapped[int | None] = mapped_column(nullable=True, index=True)  # 휴지통으로 보낸 files_log 줄(되돌리기가 찾는다)
    trashed_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(4000))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)

    sender: Mapped[User | None] = relationship(foreign_keys=[sender_id])
    link: Mapped["MessageLink | None"] = relationship(lazy="joined")


class MessageLink(Base):
    """알림을 누르면 열 화면(메뉴 [menu] 안의 서버 정의 화면 [route]·[params] — 푸시의 menu·route·params와 같다).

    messages 표에 열을 더하면 운영 DB를 고쳐야 하므로 새 표에 둔다(issue #158, UP-76). 없으면 그 메뉴 첫 화면.
    """

    __tablename__ = "message_links"

    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    menu: Mapped[str] = mapped_column(String(64))
    route: Mapped[str] = mapped_column(String(128))
    params: Mapped[str] = mapped_column(String(1000))  # JSON 문자열(푸시 params와 같은 모양)


class DeliveryStatus(StrEnum):
    PENDING = "pending"  # 아직 기기가 받았다고 확인하지 않음 (웹소켓 재연결 시 다시 보냄)
    ACKED = "acked"


class Delivery(Base):
    """메시지 × 기기 전달 상태."""

    __tablename__ = "deliveries"

    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[DeliveryStatus] = mapped_column(String(16), default=DeliveryStatus.PENDING)
    # 마지막으로 시도한 채널: ws | fcm | none(연결도 토큰도 없어 대기)
    channel: Mapped[str] = mapped_column(String(8), default="none")
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)

    message: Mapped[Message] = relationship(lazy="joined")


class VpnNode(Base):
    """해외 VPN 출구 서버(WireGuard) 하나. 노드의 에이전트가 토큰으로 인증해 peer 목록을 가져간다."""

    __tablename__ = "vpn_nodes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # 예: tokyo-1
    name: Mapped[str] = mapped_column(String(64))  # 화면 표시용 위치 이름
    country: Mapped[str] = mapped_column(String(2))  # ISO 3166-1 alpha-2
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # 아래 값은 에이전트가 처음 붙을 때(hello) 알려 준다. 노드의 개인키는 노드 밖으로 나오지 않는다.
    public_key: Mapped[str | None] = mapped_column(String(44))
    endpoint_host: Mapped[str | None] = mapped_column(String(255))
    endpoint_port: Mapped[int] = mapped_column(default=51820)
    enabled: Mapped[bool] = mapped_column(default=True)
    last_seen_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class VpnPeer(Base):
    """기기 하나의 WireGuard 공개키와 터널 주소. 개인키는 기기에서 만들어 기기 밖으로 나가지 않는다."""

    __tablename__ = "vpn_peers"

    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True)
    public_key: Mapped[str] = mapped_column(String(44), unique=True)
    # 터널 주소 번호. 모든 노드에서 같은 주소를 쓰므로 위치를 바꿔도 다시 등록할 필요가 없다.
    address_index: Mapped[int] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)

    device: Mapped[Device] = relationship(lazy="joined")


class Record(Base):
    """서버 정의 화면(SDUI) 기능이 쓰는 범용 저장소.

    기능마다 테이블을 만들면 마이그레이션이 필요하므로, 서버 코드만으로 기능을 붙일 수 있게 collection + JSON으로 둔다.
    data를 고칠 때는 새 dict를 대입해야 변경이 감지된다.
    """

    __tablename__ = "records"

    id: Mapped[int] = mapped_column(primary_key=True)
    collection: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)

    created_by: Mapped[User | None] = relationship(lazy="joined")


class StudioSet(Base):
    """미디어 스튜디오 기록(세트) 하나의 소유·공유 상태(tools.py, 설계 AR-19 3.2).

    그림의 사실(프롬프트·seed·파일·숨김)은 도구 CLI가 정본이고, 여기에는 누가 볼 수 있나와 목록에 쓸 요약만 둔다.
    세트는 계속 쌓이고 소유자·트랙·레시피·모델로 걸러 읽으므로 범용 Record 표와 섞지 않는다.
    """

    __tablename__ = "studio_sets"
    __table_args__ = (UniqueConstraint("tool", "set_key"), Index("ix_studio_sets_track_created", "track", "created_at"))

    id: Mapped[int] = mapped_column(primary_key=True)
    tool: Mapped[str] = mapped_column(String(32))  # capabilities.tool
    set_key: Mapped[str] = mapped_column(String(128))  # 도구의 결과 폴더 이름 — 화면 주제·링크에는 쓰지 않는다
    track: Mapped[str] = mapped_column(String(8))  # sfw | nsfw (메뉴 키가 정함)
    kind: Mapped[str] = mapped_column(String(16), default="image")
    # 없으면(사람을 지움) 집주인만 본다
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    shared: Mapped[bool] = mapped_column(default=False)
    shared_at: Mapped[datetime | None]
    title: Mapped[str] = mapped_column(String(200), default="")
    recipe: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(64))
    count: Mapped[int] = mapped_column(default=0)  # 지우지 않은 장 수
    cover: Mapped[str | None] = mapped_column(String(64))  # 숨기지 않은 첫 장
    status: Mapped[str] = mapped_column(String(16), default="ready")  # ready | queued | running | done | failed | canceled | deleted
    source: Mapped[str] = mapped_column(String(8), default="app")  # app | outside(Claude 세션·옛 기록)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class StudioFavorite(Base):
    __tablename__ = "studio_favorites"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("studio_sets.id", ondelete="CASCADE"), primary_key=True)
    image: Mapped[str] = mapped_column(String(64), primary_key=True)


class UsageEvent(Base):
    """이용 기록 한 줄(usage.py, 설계 AR-17). 30일 뒤 지운다. 사람 ID·경로 틀·이름만 두고 입력한 글·메시지는 남기지 않는다.

    날마다 수천 줄이 쌓이고 날짜로 지우고 세므로 범용 Record 표와 섞지 않는다. 사람을 지워도 30일 동안 남게 FK는 걸지 않는다.
    """

    __tablename__ = "usage_events"
    __table_args__ = (Index("ix_usage_events_name_at", "name", "at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(index=True)  # UTC(시간대 없이 저장)
    source: Mapped[str] = mapped_column(String(8))  # server | app
    name: Mapped[str] = mapped_column(String(24))  # request·screen·action·app_start·screen_time·client_error
    user_id: Mapped[int | None]
    device_id: Mapped[str | None] = mapped_column(String(64))
    platform: Mapped[str | None] = mapped_column(String(16))
    app_version: Mapped[int | None]
    target: Mapped[str | None] = mapped_column(String(128))  # 경로 틀 · SDUI route · 메뉴 키
    detail: Mapped[str | None] = mapped_column(String(64))  # 메서드 · 동작 이름 · 오류 종류/클래스
    status: Mapped[int | None]
    ms: Mapped[int | None]


class NoticeState(Base):
    """기기에 뜨는 작업 알림(type=notice·tf_ask) 하나 × 받는 사람의 상태(notices.py, issue #589).

    revision이 클수록 새 소식이다 — 푸시와 HTTP 조회가 같은 (kind, tag, revision)을 실어, 앱이 늦게 온 옛 만들기·지우기를 버린다.
    시각은 시간대 문제를 피하려 밀리초 정수로 둔다. 새 표라 운영 DB의 기존 표를 바꾸지 않는다(UP-76).
    """

    __tablename__ = "notice_states"
    __table_args__ = (UniqueConstraint("user_id", "kind", "tag"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # notice | tf_ask
    tag: Mapped[str] = mapped_column(String(200))  # notice는 payload tag, tf_ask는 티켓 번호
    revision: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))  # active | read(그 사람이 화면을 엶) | resolved(일이 해결됨)
    route: Mapped[str] = mapped_column(String(128), default="")  # 열면 읽음으로 칠 화면(tf_ask는 비움)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    expires_ms: Mapped[int]  # 이 뒤에 도착한 만들기 푸시는 새 알림으로 띄우지 않는다
    updated_ms: Mapped[int] = mapped_column(index=True)


class NoticeLink(Base):
    """tf 티켓 소식을 실은 알림 tag — 티켓이 답해지면 그 알림을 해결로 친다(LEADER-512). 알림보다 먼저 맺어질 수 있다."""

    __tablename__ = "notice_links"

    ticket: Mapped[str] = mapped_column(String(64), primary_key=True)
    tag: Mapped[str] = mapped_column(String(200), primary_key=True)
    created_ms: Mapped[int]
