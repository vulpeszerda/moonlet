"""브리핑 새 표 10개(설계 LEADER-987 8절 6개 + PR-2 저장한 기사 news_saved + LEADER-1033 news_user_open·news_translation
+ LEADER-1101 news_translation_pairs).
기존 표는 건드리지 않는다 — 재시작 때 빈 표만 생긴다(UP-76).

시각은 모두 시간대 없는 UTC로 둔다(SQLite가 시간대를 버린다 — usage_events와 같다).
"""

from datetime import datetime

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class NewsIssue(Base):
    """같은 사건 묶음. 판(version)은 새 진전이 붙을 때 오른다 — 사람이 읽은 판보다 높으면 '업데이트'로 다시 보인다."""

    __tablename__ = "news_issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    perspective: Mapped[str] = mapped_column(String(16), index=True)
    anchor_title: Mapped[str] = mapped_column(String(1024))  # 처음 묶인 기사 원제
    title_ko: Mapped[str | None] = mapped_column(String(512))
    summary_ko: Mapped[str | None] = mapped_column(Text)
    why_ko: Mapped[str | None] = mapped_column(Text)
    changed_ko: Mapped[str | None] = mapped_column(Text)  # 마지막 진전에서 바뀐 점
    questions: Mapped[list | None] = mapped_column(JSON)  # 노바 추천 질문 2~3개
    version: Mapped[int] = mapped_column(Integer, default=1)
    text_version: Mapped[int] = mapped_column(Integer, default=0)  # 카드 글을 쓴 판
    score: Mapped[float] = mapped_column(Float, default=0)  # 관점 안 절대 점수 1~10(마지막으로 매긴 값)
    first_seen_at: Mapped[datetime]
    last_progress_at: Mapped[datetime]
    last_article_at: Mapped[datetime]
    outlet_count: Mapped[int] = mapped_column(Integer, default=1)


class NewsArticle(Base):
    __tablename__ = "news_articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(2048), unique=True)
    source: Mapped[str] = mapped_column(String(64), index=True)  # 구성의 출처 id
    perspective: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(1024))  # 원제
    summary: Mapped[str | None] = mapped_column(Text)  # 피드 요약
    published_at: Mapped[datetime | None]
    fetched_at: Mapped[datetime] = mapped_column(index=True)
    image_url: Mapped[str | None] = mapped_column(String(2048))
    body: Mapped[str | None] = mapped_column(Text)  # 최대 2만 자, 14일 뒤 지움
    page_tried: Mapped[bool] = mapped_column(default=False)
    signal_only: Mapped[bool] = mapped_column(default=False)  # 구글 뉴스 경유 등 '다룬 언론 수' 신호용
    scored_at: Mapped[datetime | None]  # 2단계(묶기·점수)를 거친 시각. 비어 있으면 다음 회차가 다시 본다
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("news_issues.id", ondelete="SET NULL"), index=True)


class NewsRun(Base):
    __tablename__ = "news_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    slot_at: Mapped[datetime] = mapped_column(unique=True)  # 회차 기준 시각(예 07:00 KST를 UTC로)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(16))  # running · ok · failed
    error: Mapped[str | None] = mapped_column(Text)
    error_kind: Mapped[str | None] = mapped_column(String(16))  # limit(구독 한도) · ai · fetch · bug · restart(서버 재시작으로 끊김)
    sources: Mapped[dict | None] = mapped_column(JSON)  # 출처 id → {ok, items, new, ms, error, fail_streak}
    stats: Mapped[dict | None] = mapped_column(JSON)  # 관점별 개수·탈락, 한도면 resets_at(풀리는 시각 UTC), 다시 만들었으면 retry, 쓴 AI는 ai·ai_cost_usd, AI 탓 실패는 fail
    ai_calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)  # 캐시 읽기·쓰기 포함
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    usage: Mapped[dict | None] = mapped_column(JSON)  # 단계별 호출·토큰


class NewsRunItem(Base):
    __tablename__ = "news_run_items"
    __table_args__ = (UniqueConstraint("run_id", "issue_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("news_runs.id", ondelete="CASCADE"), index=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("news_issues.id", ondelete="CASCADE"))
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)  # 5단계 임팩트 1~100
    perspective: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(8))  # new(처음 실림) · update(실린 뒤 진전) · same
    questions: Mapped[list | None] = mapped_column(JSON)


class NewsUserIssue(Base):
    __tablename__ = "news_user_issue"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("news_issues.id", ondelete="CASCADE"), primary_key=True)
    read_at: Mapped[datetime | None]
    read_version: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    liked: Mapped[bool] = mapped_column(default=False)
    hidden: Mapped[bool] = mapped_column(default=False)  # 관심 없음


class NewsSaved(Base):
    """♡로 저장한 기사(PR-2 9절 '저장한 기사'는 저장한 시각 역순). news_user_issue.liked와 같은 때 쓴다 — 새 표라 재시작 때 빈 표만 생긴다(UP-76)."""

    __tablename__ = "news_saved"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("news_issues.id", ondelete="CASCADE"), primary_key=True)
    saved_at: Mapped[datetime]


class NewsUserOpen(Base):
    """사람마다 브리핑(news 화면, 회차 고름 없이)을 마지막으로 열었을 때의 마지막 성공 회차 — 메뉴 "N" 표시를 끄는 기준
    (집주인 지시 LEADER-1033, 결정 UP-299 A). 새 표라 재시작 때 빈 표만 생긴다(UP-76)."""

    __tablename__ = "news_user_open"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer)  # 마지막으로 본 회차(외래 키로 묶지 않는다)
    opened_at: Mapped[datetime]


class NewsTranslation(Base):
    """해외 기사(대표 기사) 한국어 번역 읽기 화면 HTML(집주인 지시 LEADER-1033, 결정 UP-300 가 — 집주인이 고른 AI, 기본 Claude 구독).
    기사마다 한 번만 번역한다. ok=False는 번역을 해 봤으나 못 쓴 것(다시 하지 않는다). 새 표라 재시작 때 빈 표만 생긴다(UP-76)."""

    __tablename__ = "news_translation"

    article_id: Mapped[int] = mapped_column(ForeignKey("news_articles.id", ondelete="CASCADE"), primary_key=True)
    html: Mapped[str | None] = mapped_column(Text)  # 본문 조각(제목·문단·사진…), 화면 틀은 읽을 때 씌운다
    ok: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime]


class NewsTranslationPairs(Base):
    """번역 조각의 짝 — 앱이 원문 페이지 글 자리에 번역을 끼운다(집주인 지시 LEADER-1101, 결정 UP-337). 원문 글은 남기지 않고 해시만
    (news/segments.py). 이 표가 생기기 전에 번역한 기사는 줄이 없어 읽기 화면으로 나온다. 새 표라 재시작 때 빈 표만 생긴다(UP-76)."""

    __tablename__ = "news_translation_pairs"

    article_id: Mapped[int] = mapped_column(ForeignKey("news_articles.id", ondelete="CASCADE"), primary_key=True)
    pairs: Mapped[list] = mapped_column(JSON)  # [{h: 원문 해시, ko: 번역, head?: 제목·소제목만}]
    created_at: Mapped[datetime]


class NewsUserPrefs(Base):
    __tablename__ = "news_user_prefs"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    weights: Mapped[dict | None] = mapped_column(JSON)  # 관점 → 가중치(0.5~1.5)
    muted_sources: Mapped[list | None] = mapped_column(JSON)  # 덜 볼 출처 id
