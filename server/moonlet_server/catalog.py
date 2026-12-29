"""권한 카탈로그.

권한 키 하나가 메뉴 하나에 대응한다. 클라이언트는 서버가 내려준 메뉴 목록만 그리며,
모르는 키는 범용 화면으로 처리하므로 여기에 기능을 추가해도 클라이언트 배포 없이 노출된다.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    key: str
    title: str
    group: str  # GROUPS의 키
    order: int  # 전체 메뉴 순서(작은 것부터). 묶음 순서대로 이어지게 매긴다 — 메뉴 목록(/me)·'전체' 화면·데스크톱 사이드바가 이 순서를 그대로 쓴다
    icon: str  # ui/icons.py의 이름. 폰 하단 막대와 '전체' 화면에 그린다.
    pin: int | None = None  # 폰 하단 막대 순서(작은 것부터, 권한 있는 것 최대 3개 — 앱 막대가 홈·전체 포함 5칸). None이면 '전체' 화면에서만 연다.


# 메뉴 묶음과 제목(집주인 지시 LEADER-650 — 사용 빈도·비슷한 것끼리, DV-659). 폰 '전체' 화면과 데스크톱 사이드바가 같은 묶음을 쓴다.
# 묶음 사이·묶음 안은 대체로 집주인의 최근 30일 방문 수 순. 'home'은 제목 없이 맨 위(사이드바 첫 줄, '전체'에는 안 싣는다).
GROUPS: tuple[tuple[str, str], ...] = (
    ("home", ""),
    ("work", "작업"),
    ("media", "미디어"),
    ("life", "생활"),  # 부동산 계산기(집주인 결정 UP-297 A — '미디어'와 '기기·연결' 사이 새 묶음)
    ("device", "기기·연결"),
    ("admin", "관리"),
    # '실험실'(lab, UP-231)은 그리핀 알파가 기본 그리핀으로 올라가며 비어 뺐다(LEADER-743). 다음 실험 메뉴가 생기면 다시 넣는다.
)
GROUP_TITLES = dict(GROUPS)

# 폰 하단 막대는 [홈 · 그리핀 · TF · 미디어 · 전체](집주인 결정 UP-101에 그리핀을 더하고(LEADER-455) 순서를 바꿈 — 집주인 지시 LEADER-463). '할 일'·'알림'은 막대에서 빠지고 홈·'전체' 화면에서 연다.
FEATURES: tuple[Feature, ...] = (
    Feature("home", "홈", "home", 0, "home"),  # 폰에서는 하단 막대 맨 왼쪽 칸이 이 이름·아이콘으로 연다
    # 앱 안 알림센터(UP-90). 키는 역할 데이터가 기대므로 옛 이름 messages 그대로 둔다.
    Feature("messages", "알림", "work", 12, "notifications"),
    Feature("checklist", "할 일", "work", 13, "task_alt"),
    # 그리핀이 맥미니에서 띄운 개발 서버를 앱·브라우저로 여는 미리보기(집주인 지시 LEADER-1472, 설계 AR-69, 화면 UX 명세 DV-22131).
    # 화면 ui/screens/preview.py, 관문·등록은 엔진(ccengine/preview.py). 보는 사람 = 역할에서 이 권한을 켠 사람(UP-444 C·UP-448 가) —
    # 그래서 OWNER_FEATURES가 아니라 여기(역할 화면 칩이 생긴다). Captain만 자동, Crew·Visitor 기본값·DEFAULT_ADDITIONS에는 넣지 않는다(UP-298 A와 같은 방식).
    Feature("preview", "미리보기", "work", 14, "language"),
    Feature("vpn", "VPN", "device", 32, "open_in_new"),
    # AI 이미지(2단계부터 영상·쇼츠) 만들기 — 가족용 sfw 기록(tools.py, 설계 AR-19). 화면 ui/screens/studio.py.
    # 막대 pin=4 — 브리핑(pin=3) 뒤라, 브리핑 권한이 있는 집주인에게는 '전체'로 밀리고 브리핑이 없는 Crew는 지금처럼 막대에(LEADER-1033, UX-298).
    Feature("studio", "미디어 스튜디오", "media", 20, "image", pin=4),
    # 하루 5회 임팩트 뉴스 피드(집주인 지시 LEADER-987, 설계 AR-52, 화면 UP-285 안 A). 화면 ui/screens/news.py.
    # 폰 하단 막대 pin=3 — 미디어 스튜디오 자리(집주인 지시 LEADER-1033, UX-298).
    Feature("news", "브리핑", "media", 22, "newspaper", pin=3),
    # 부동산계산기.com API 41종(집주인 지시 LEADER-1031, 화면 UX-297 · 결정 LEADER-1032). 화면 ui/screens/calc.py. 막대 고정 없음.
    # 역할 권한 메뉴라 Captain만 자동으로 갖는다(UP-298 A) — Crew·Visitor 기본값·DEFAULT_ADDITIONS에는 넣지 않는다.
    # 가족에게는 집주인이 '역할' 화면 스위치로 연다(OWNER_FEATURES에 두면 그 스위치가 없다).
    Feature("calc", "부동산 계산기", "life", 25, "calculate"),
    # 자기 토스증권 키로 보고 주문하는 주식(집주인 지시 LEADER-1081, 화면 UX-314). 화면 ui/screens/stock.py. 막대 고정 없음.
    # 역할 권한 그대로(UP-315) — Captain만 자동으로 갖고 Crew·Visitor 기본값·DEFAULT_ADDITIONS에는 넣지 않는다.
    Feature("stock", "주식", "life", 26, "trending_up"),
    # 가족·지인 생일(음력 포함)·기념일 — 노바로 넣고 2주·3일 전 선물·초안 알림(집주인 지시 LEADER-1344, 결정 UP-397, 화면 UX-424 안 A).
    # 화면 ui/screens/people.py. 역할 권한 메뉴(UP-397 ②) — Captain만 자동, Crew·Visitor 기본값·DEFAULT_ADDITIONS에는 넣지 않는다.
    # 가족에게 켜면 각자 자기 목록만 본다(people/store.py가 owner_user_id로 거른다).
    Feature("people", "생일·기념일", "life", 27, "cake"),
    # 레시피 AI 정리·양 바꾸기·장보기·냉장고 추천(집주인 지시 LEADER-1343, 화면 UX-422 · 결정 LEADER-1345 — 안 A). 화면 ui/screens/cooking.py.
    # 부동산 계산기와 같이 역할 권한 메뉴 — Captain만 자동으로 갖고, 가족은 '역할' 화면 스위치로 연다(UP-395 3).
    # 주식·생일 다음(생일·기념일 PR이 먼저 27을 가져감).
    Feature("cooking", "요리", "life", 28, "restaurant"),
    # 우리 집 부동산 — 자산 대장 + 올해 낼 세금(1단계), 뒤에 바뀐 정책·관심 단지·기사 해설(집주인 지시 LEADER-1434·1435, 화면 UX-462,
    # 메뉴 자리 LEADER-1436 B안 — '생활' 요리 다음). 화면 ui/screens/home_re.py. 막대 고정 없음. 부동산 계산기와 같이 역할 권한 메뉴 —
    # Captain만 자동, Crew·Visitor 기본값·DEFAULT_ADDITIONS에는 넣지 않는다(UP-298 A). 가족에게 켜면 각자 자기 대장(owner_user_id).
    # 순번 29를 쓰려고 '기기·연결' 셋(파일·원격 조종·VPN)을 1씩 뒤로 밀었다(묶음 순서 assert).
    Feature("home_re", "우리 집 부동산", "life", 29, "apartment"),
    Feature("admin.members", "구성원", "admin", 42, "person"),
    Feature("admin.roles", "역할", "admin", 43, "star"),
)

# 집주인 계정에만 붙는 메뉴. 역할 권한이 아니므로 Captain으로 올리거나 Roles에서 켜도 다른 사람에게는 생기지 않는다.
OWNER_FEATURES: tuple[Feature, ...] = (
    # 미디어 스튜디오의 비공개(nsfw) 기록 — 집주인만. 같은 화면 함수를 studio와 함께 쓰고 트랙만 다르다.
    Feature("studio.private", "미디어 스튜디오 (비공개)", "media", 21, "image"),
    # 에이전트마다 남은 한도·CLI 버전·업데이트(지시 LEADER-895·897). 화면 ui/screens/usage.py. 'Claude'를 대신한다(UP-262) —
    # 'Claude'(맥 Claude Code 다시 로그인)는 렌더러 28 앱에서 이 메뉴 안 화면이 되고, 메뉴 목록에는 옛 앱에만 남는다(views.shown_keys).
    Feature("admin.usage", "AI 사용량", "admin", 40, "info"),
    Feature("admin.claude", "Claude", "admin", 40, "info"),
    # 텍스트·만화 뷰어의 '서재'(집주인 지시 LEADER-1054, 화면 UX-304 안 B — 결정 UP-303 "둘 다"). 네이티브 화면(앱)이고
    # 파일은 '파일'과 같은 /api/files로 읽는다. 그 화면을 아는 앱(렌더러 LIBRARY_RENDERER)에만 메뉴에 보인다(views.shown_keys).
    Feature("library", "서재", "media", 23, "menu_book"),
    # 집주인이 grok과 이야기를 이어 쓰는 롤플레이(집주인 지시 LEADER-1210 정정 — "그리핀에 넣으면 어카냐", 설계 AR-64, 화면 UX 명세 DV-5532).
    # 집주인만(UP-367 "가. 집주인만"). 엔진 안에서는 롤플레이 레포(ikran.nova = rp)의 그리핀 세션이고, 그리핀 목록에서는 빠진다. 화면 roleplay.py.
    Feature("roleplay", "롤플레이", "media", 24, "theater_comedy"),
    # 이 맥의 소설 폴더를 작품별로 묶어 이어 읽는다(집주인 지시 LEADER-1507, 첫 화면 안 A). 목록은 ui/screens/novel.py, 본문·자리는
    # routers/novel.py. 읽기 화면은 앱 화면이라 그 화면을 아는 앱(렌더러 NOVEL_RENDERER)에만 메뉴에 보인다(views.shown_keys).
    # 순번 19 = 미디어 묶음 첫 줄: 폰 '전체'에서 밀지 않고 보이게(집주인 결정 UP-466, #1208). 데스크톱 사이드바도 같은 순서.
    Feature("novel", "소설", "media", 19, "auto_stories"),
    # 파일 탐색기(집주인 지시 LEADER-965, 설계 AR-51, 화면 UP-281 안 B): 맥미니·데스크톱 기기의 파일 보기·올리기·받기.
    # 네이티브 화면(앱)이고 API는 routers/files.py. 그 화면을 아는 앱(렌더러 FILES_RENDERER)에만 메뉴에 보인다(views.shown_keys).
    Feature("files", "파일", "device", 30, "folder"),
    # 맥미니의 AI가 Windows PC를 조종하는 것(rc.py)의 상태·기록·[모두 끊기]. 서버 정의 화면(ui/screens/remote.py).
    Feature("admin.remote", "원격 조종", "device", 31, "computer"),
    # 이 맥의 Claude Code 세션을 앱에서 연다(설계 AR-30). 화면 ui/screens/cc.py, 엔진은 따로 도는 ccengine(cc.py가 부른다).
    # 메뉴 이름은 집주인 결정 UP-189("그리핀"). 키 admin.cc와 코드 이름은 그대로.
    Feature("admin.cc", "그리핀", "work", 11, "terminal", pin=1),
    # 이 맥 계정 전체의 비밀 토큰 저장소(secret_store.py, 설계 AR-38·집주인 답 UP-214)를 앱에서 넣고 바꾼다. 화면 ui/screens/secrets.py.
    Feature("admin.secrets", "비밀 토큰", "admin", 41, "key"),
)
OWNER_FEATURES_BY_KEY = {f.key: f for f in OWNER_FEATURES}

# tf 인스턴스 보기·처리. 역할이 아니라 사람마다 집주인이 인스턴스를 골라 준다(tf.py) — 받은 인스턴스가 있을 때만 메뉴가 생긴다.
TF_FEATURE = Feature("tf", "TF", "work", 10, "account_tree", pin=2)

ALL_FEATURES: tuple[Feature, ...] = tuple(sorted(FEATURES + OWNER_FEATURES + (TF_FEATURE,), key=lambda f: f.order))
# order만으로 정렬해도 묶음이 섞이지 않게 한다(아래 GROUPS 순서 = order 순서).
assert [g for g, _ in GROUPS] == list(dict.fromkeys(f.group for f in ALL_FEATURES)), "order를 묶음 순서대로 매긴다"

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
    SystemRole(CREW, "Crew", frozenset({"home", "messages", "checklist", "studio"})),
    SystemRole(VISITOR, "Visitor", frozenset({"home"})),
)

# 이미 있는 역할에도 한 번만 붙일 기본 권한(역할, 권한). 서버가 켤 때 bootstrap.seed가 붙이고 붙였다고 남긴다 —
# 집주인이 나중에 '역할' 화면에서 끄면 다시 켜지 않는다(집주인 답 UP-85).
# 일반 장치로 키우지 않았다(설계 AR-19 3.1): crew·visitor 기본값에 새 키를 더하는 PR이 한 번 더 생기면 그때 다시 판정한다.
DEFAULT_ADDITIONS: tuple[tuple[str, str], ...] = ((CREW, "studio"),)
