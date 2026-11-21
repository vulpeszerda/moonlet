"""브리핑 구성(설계 4절 "구성 칸"). 저장 `<data>/news/config.json` — 운영 `~/srv/moonlet/data/news/config.json`.

파일이 없으면 기본 구성을 써 둔다. 회차 작업은 시작마다 다시 읽어, 노바가 고친 구성(PR-6)이 다음 회차부터 반영된다.
파일에 없는 칸은 기본값으로 채운다(새 칸이 생겨도 옛 파일이 깨지지 않게). 출처 목록은 실측(설계 6절, 2026-11-21)과
집주인이 바꾼 기본값(UP-283: 한경 → 머니투데이, Reuters·한경은 구글 뉴스 경유 제목만, Guardian·BBC 추가, FT·Bloomberg 요약만,
Anthropic은 뉴스 목록 페이지)을 따른다.
"""

import copy
import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

PERSPECTIVES = ("kr_econ", "world_econ", "ai", "android")


def _gnews(query: str, lang: str) -> str:
    if lang == "ko":
        return f"https://news.google.com/rss/search?q={query}+when:1d&hl=ko&gl=KR&ceid=KR:ko"
    return f"https://news.google.com/rss/search?q={query}+when:1d&hl=en-US&gl=US&ceid=US:en"


def _src(id, name, perspective, url, trust=0.0, kind="rss", **extra) -> dict:
    return {"id": id, "name": name, "perspective": perspective, "url": url, "kind": kind, "trust": trust,
            "enabled": True, **extra}


DEFAULT_CONFIG: dict = {
    # 회차 기준 시각(한국 시간). 10분 전에 시작하고, 서버가 꺼져 놓쳤으면 60분 안일 때 한 번 따라잡는다(설계 3절).
    "slots": [7, 11, 15, 19, 23],
    "lead_minutes": 10,
    "catchup_minutes": 60,
    "perspectives": {
        "kr_econ": {
            "label": "국내경제", "weight": 1.0,
            "anchor": "10: 기준금리 결정, 금융위기·대형 부도, 국가 신용등급·환율 급변 / 8: 정부 핵심 경제정책·세제 개편, "
                      "삼성·SK 등 대기업 대형 실적·투자·M&A, 부동산 대책 / 6: 주요 업종 동향, 수출입 통계, 증시 큰 움직임 / "
                      "4: 개별 기업 소식, 일반 지표 / 2: 홍보성·단신·인사 / 0: 국내 경제와 무관",
        },
        "world_econ": {
            "label": "해외경제", "weight": 1.0,
            "anchor": "10: 미 연준 금리 결정, 세계 금융위기, 주요국 관세·무역전쟁 급변 / 8: 미·중·EU 핵심 경제정책, 빅테크·대형 기업 "
                      "실적 충격·대형 M&A, 유가 급변 / 6: 주요국 지표 발표, 업종 흐름 / 4: 개별 기업 소식 / 2: 단신 / 0: 해외 경제와 무관",
        },
        "ai": {
            "label": "AI", "weight": 1.0,
            "anchor": "10: 판도를 바꾸는 새 최전선 모델·대형 사고·핵심 규제 확정 / 8: OpenAI·Anthropic·Google 등 주요 모델·제품 출시, "
                      "대형 투자·인수 / 6: 쓸모 있는 새 도구·연구, 주요 기업 전략 변화 / 4: 작은 업데이트·의견 글 / 2: 홍보성 / 0: AI와 무관",
        },
        "android": {
            "label": "안드로이드", "weight": 1.0,
            "anchor": "10: 안드로이드 큰 버전 출시·플랫폼 정책 대변화(스토어·사이드로딩) / 8: 픽셀·갤럭시 주력기 공개, 개발자에게 "
                      "중요한 API·도구 변화(Compose·Kotlin) / 6: 주요 앱·기능 업데이트, 보안 이슈 / 4: 루머·작은 기능 / 2: 할인·소소한 소식 / "
                      "0: 안드로이드와 무관",
        },
    },
    "sources": [
        # 국내 경제
        _src("yna_econ", "연합뉴스 경제", "kr_econ", "https://www.yna.co.kr/rss/economy.xml", 0.5),
        _src("yna_industry", "연합뉴스 산업·IT", "kr_econ", "https://www.yna.co.kr/rss/industry.xml", 0.5),
        _src("mt", "머니투데이", "kr_econ", "https://rss.mt.co.kr/mt_news.xml", 0.2),
        _src("mk", "매일경제", "kr_econ", "https://www.mk.co.kr/rss/30100041/", 0.3),
        _src("chosunbiz", "조선비즈", "kr_econ", "https://biz.chosun.com/arc/outboundfeeds/rss/?outputType=xml", 0.2),
        _src("gn_hankyung", "한국경제(구글 뉴스)", "kr_econ", _gnews("site:hankyung.com", "ko"), 0.3, signal_only=True),
        # 해외 경제
        _src("cnbc", "CNBC", "world_econ",
             "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10001147", 0.3),
        _src("guardian_biz", "Guardian 비즈니스", "world_econ", "https://www.theguardian.com/uk/business/rss", 0.4),
        _src("bbc_biz", "BBC 비즈니스", "world_econ", "https://feeds.bbci.co.uk/news/business/rss.xml", 0.5),
        _src("ft", "Financial Times", "world_econ", "https://www.ft.com/rss/home", 0.5, summary_only=True),
        _src("bloomberg", "Bloomberg", "world_econ", "https://feeds.bloomberg.com/markets/news.rss", 0.5, summary_only=True),
        _src("gn_reuters", "Reuters(구글 뉴스)", "world_econ", _gnews("site:reuters.com+business", "en"), 0.5,
             signal_only=True),
        # AI
        _src("geeknews", "GeekNews", "ai", "https://news.hada.io/rss/news", 0.0),
        _src("hn", "Hacker News", "ai", "https://news.ycombinator.com/rss", 0.0, filter="ai"),
        _src("verge_ai", "The Verge AI", "ai", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", 0.2),
        _src("techcrunch_ai", "TechCrunch AI", "ai", "https://techcrunch.com/category/artificial-intelligence/feed/", 0.2),
        _src("openai", "OpenAI", "ai", "https://openai.com/news/rss.xml", 0.5),
        _src("google_ai", "Google AI 블로그", "ai", "https://blog.google/technology/ai/rss/", 0.4),
        _src("deepmind", "Google DeepMind", "ai", "https://deepmind.google/blog/rss.xml", 0.5),
        _src("anthropic", "Anthropic", "ai", "https://www.anthropic.com/news", 0.5, kind="anthropic"),
        # 안드로이드
        _src("android_dev", "Android Developers Blog", "android",
             "https://android-developers.googleblog.com/feeds/posts/default", 0.5),
        _src("android_authority", "Android Authority", "android", "https://www.androidauthority.com/feed/", 0.2),
        _src("9to5google", "9to5Google", "android", "https://9to5google.com/feed/", 0.2),
        _src("android_police", "Android Police", "android", "https://www.androidpolice.com/feed/", 0.1),
    ],
    "excluded_topics": [],
    "min_score": 5.0,  # 보정 뒤 이 점수 미만은 탈락
    "per_perspective": 12,  # 관점당 상위
    "total": 60,  # 5단계에 넣는 후보 상한
    "open_hours": 36,  # 이 시간 안에 기사가 붙은 이슈를 '열린 이슈'로 본다
    "per_source_max": 30,  # 출처 하나에서 한 회차에 받는 새 기사 상한
    "models": {"cluster": "haiku", "rank": "sonnet", "write": "sonnet"},
}


def config_path(settings) -> Path:
    return Path(settings.releases_dir).parent / "news" / "config.json"


def load_config(path: Path) -> dict:
    """구성을 읽는다. 없으면 기본 구성을 써 두고 돌려준다. 파일이 깨졌으면 기본 구성으로 돌고 경고만 남긴다(회차를 멈추지 않는다)."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not path.exists():
        save_config(path, cfg)
        return cfg
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        log.warning("브리핑 구성 파일을 읽지 못해 기본 구성으로 돕니다: %s", path)
        return cfg
    if isinstance(saved, dict):
        cfg.update({k: v for k, v in saved.items() if k in cfg})
    return cfg


def save_config(path: Path, cfg: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1))
    os.replace(tmp, path)
