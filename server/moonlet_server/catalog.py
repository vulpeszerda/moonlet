"""권한 카탈로그.

권한 키 하나가 메뉴 하나에 대응한다. 클라이언트는 서버가 내려준 메뉴 목록만 그리며,
모르는 키는 범용 화면으로 처리하므로 여기에 기능을 추가해도 클라이언트 배포 없이 노출된다.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    key: str
    title: str
    group: str  # "main" | "admin"
    order: int
    icon: str  # ui/icons.py의 이름. 폰 하단 막대와 '전체' 화면에 그린다.
    pin: int | None = None  # 폰 하단 막대 순서(작은 것부터, 권한 있는 것 최대 4개). None이면 '전체' 화면에서만 연다.


FEATURES: tuple[Feature, ...] = (
    Feature("home", "홈", "main", 0, "home"),  # 폰에서는 하단 막대 맨 왼쪽 칸이 이 이름·아이콘으로 연다
    # 앱 안 알림센터(UP-90). 키는 역할 데이터가 기대므로 옛 이름 messages 그대로 둔다.
    Feature("messages", "알림", "main", 5, "notifications", pin=1),
    Feature("checklist", "할 일", "main", 6, "task_alt", pin=2),
    Feature("vpn", "VPN", "main", 8, "open_in_new"),
    Feature("admin.members", "구성원", "admin", 100, "person"),
    Feature("admin.roles", "역할", "admin", 110, "star"),
)

# 집주인 계정에만 붙는 메뉴. 역할 권한이 아니므로 Captain으로 올리거나 Roles에서 켜도 다른 사람에게는 생기지 않는다.
OWNER_FEATURES: tuple[Feature, ...] = (
    Feature("admin.claude", "Claude", "admin", 120, "info"),
    # 맥미니의 AI가 Windows PC를 조종하는 것(rc.py)의 상태·기록·[모두 끊기]. 서버 정의 화면(ui/screens/remote.py).
    Feature("admin.remote", "원격 조종", "admin", 125, "computer"),
)
OWNER_FEATURES_BY_KEY = {f.key: f for f in OWNER_FEATURES}

# tf 인스턴스 보기·처리. 역할이 아니라 사람마다 집주인이 인스턴스를 골라 준다(tf.py) — 받은 인스턴스가 있을 때만 메뉴가 생긴다.
TF_FEATURE = Feature("tf", "TF", "admin", 105, "account_tree", pin=3)

ALL_FEATURES: tuple[Feature, ...] = tuple(sorted(FEATURES + OWNER_FEATURES + (TF_FEATURE,), key=lambda f: f.order))

FEATURE_KEYS = frozenset(f.key for f in FEATURES)
FEATURES_BY_KEY = {f.key: f for f in FEATURES}

CAPTAIN = "captain"
CREW = "crew"
VISITOR = "visitor"


@dataclass(frozen=True)
class SystemRole:
    key: str
    name: str
    default_permissions: frozenset[str]


# Captain은 항상 전체 권한을 가지며 편집할 수 없다. 나머지는 초기값일 뿐 앱에서 바꿀 수 있다.
SYSTEM_ROLES: tuple[SystemRole, ...] = (
    SystemRole(CAPTAIN, "Captain", FEATURE_KEYS),
    SystemRole(CREW, "Crew", frozenset({"home", "messages", "checklist"})),
    SystemRole(VISITOR, "Visitor", frozenset({"home"})),
)
