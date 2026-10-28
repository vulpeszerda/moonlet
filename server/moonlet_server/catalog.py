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


FEATURES: tuple[Feature, ...] = (
    Feature("home", "Home", "main", 0),
    Feature("messages", "Messages", "main", 5),
    Feature("checklist", "Checklist", "main", 6),
    Feature("vpn", "VPN", "main", 8),
    Feature("alpha", "Dummy Alpha", "main", 10),
    Feature("beta", "Dummy Beta", "main", 20),
    Feature("gamma", "Dummy Gamma", "main", 30),
    Feature("admin.members", "Members", "admin", 100),
    Feature("admin.roles", "Roles", "admin", 110),
)

# 집주인 계정에만 붙는 메뉴. 역할 권한이 아니므로 Captain으로 올리거나 Roles에서 켜도 다른 사람에게는 생기지 않는다.
OWNER_FEATURES: tuple[Feature, ...] = (
    Feature("admin.claude", "Claude", "admin", 120),
)

# tf 인스턴스 보기·처리. 역할이 아니라 사람마다 집주인이 인스턴스를 골라 준다(tf.py) — 받은 인스턴스가 있을 때만 메뉴가 생긴다.
TF_FEATURE = Feature("tf", "TF", "admin", 105)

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
    SystemRole(CREW, "Crew", frozenset({"home", "messages", "checklist", "alpha", "beta"})),
    SystemRole(VISITOR, "Visitor", frozenset({"home"})),
)
