"""부동산 계산기 입력 폼 정의(집주인 지시 LEADER-1031, 화면 UX-297 · 결정 LEADER-1032).

계산기마다 칸 목록 하나 — 칸이 바뀌면 이 데이터만 고친다. 화면은 ui/screens/calc.py가 이 데이터로 그리고,
값은 realcalc.calculate(slug, params)로 보낸다(칸 이름·필수·배열 꼴의 기준은 realcalc_spec.SPEC — 시험이 맞대 본다).

- 칸 종류: money(만원 글 칸) · num(숫자 + 단위) · date(YYYYMMDD) · pick(고르기 — 3개까지 분할 버튼, 6개까지 칩, 7개 이상 시트)
  · yn(스위치 — realcalc가 Y/N으로) · text(글).
- base=True는 기본 칸(늘 보임), 아니면 '세부 조건' 접힌 줄 안.
- when=(칸 이름, (값…)): 그 칸이 그 값일 때만 그리고 보낸다(yn은 True/False). 반복 입력 안 칸은 같은 항목의 칸을 먼저 본다.
- Items: 반복 입력(물건·대출·납부…). kind "items"는 이름[n][칸], "lists"는 칸마다 값 목록(간주임대료), floors는 건물마다
  층 면적 목록(건폐율). flag가 있으면 항목이 하나라도 있을 때 그 칸을 Y로 보낸다(대출이자 adjustYn).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str  # money | num | date | pick | yn | text
    unit: str | None = None  # num: "%", "개월" … · money: 기본 "만원"("만원/㎡")
    opts: tuple[tuple[str, str], ...] = ()
    default: str | None = None  # pick: 처음 고른 값 · money·num: API 기본값("비우면 …")
    example: str | None = None  # 글 칸 안내 "예: …"
    help: str | None = None  # 칸 아래 한 줄
    base: bool = False
    when: tuple[str, tuple] | None = None


@dataclass(frozen=True)
class Items:
    name: str
    noun: str  # "물건" → "물건 1", "＋ 물건 더하기"
    fields: tuple[Field, ...]
    min: int = 1  # 0이면 카드 없이 더하기 버튼만으로 시작
    kind: str = "items"  # items | lists | floors
    flag: str | None = None
    when: tuple[str, tuple] | None = None
    floor: Field | None = None  # floors: 층 면적 칸


@dataclass(frozen=True)
class Calc:
    slug: str
    title: str
    fields: tuple[Field | Items, ...]
    summary: tuple[str, ...] = ()  # 결과 맨 위 요약 줄에 쓸 칸(없으면 기본 칸 앞 4개)


def money(name, label, base=False, **kw) -> Field:
    return Field(name, label, "money", unit=kw.pop("unit", "만원"), base=base, **kw)


def num(name, label, unit=None, base=False, **kw) -> Field:
    return Field(name, label, "num", unit=unit, base=base, **kw)


def date(name, label, base=False, **kw) -> Field:
    return Field(name, label, "date", base=base, **kw)


def pick(name, label, opts, default=None, base=False, **kw) -> Field:
    return Field(name, label, "pick", opts=tuple(opts), default=default if default is not None else opts[0][0], base=base, **kw)


def yn(name, label, base=False, **kw) -> Field:
    return Field(name, label, "yn", base=base, **kw)


def text(name, label, base=False, **kw) -> Field:
    return Field(name, label, "text", base=base, **kw)


HOUSES = (("one", "1주택"), ("two", "2주택"), ("three", "3주택"), ("more", "4주택 이상"))

FORMS: dict[str, Calc] = {}


def _add(c: Calc) -> None:
    FORMS[c.slug] = c


# ---- 세금 ------------------------------------------------------------------

_add(Calc("acquisition", "취득세", (
    pick("how", "취득 방식", (("buy", "매매"), ("free", "증여"), ("inherit", "상속"), ("new", "원시취득")), base=True),
    money("amount", "취득가액", base=True, example="85000", when=("how", ("buy",))),
    money("standardPrice", "시가표준액", base=True, example="62000", help="매매는 모르면 비워 두세요", when=("how", ("buy",))),
    money("standardPrice", "시가표준액", base=True, example="62000", when=("how", ("free", "inherit", "new"))),
    pick("own", "주택 수 (이번 집 포함)", HOUSES, base=True),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("officetel", "오피스텔"), ("farmLand", "농지"), ("building", "건물")), base=True),
    yn("conArea", "조정대상지역", base=True),
    yn("firstOfLife", "생애최초 구입"),
    pick("areaType", "전용면적", (("big", "85㎡ 초과"), ("85", "85㎡ 이하"), ("60", "60㎡ 이하"), ("40", "40㎡ 이하")), default="85"),
    yn("corporation", "법인 취득"),
    yn("metro", "수도권"),
    yn("spouseChildGive", "1주택자 배우자·직계 증여 (중과 제외)", when=("how", ("free",))),
    yn("firstDistribution", "임대사업자 최초분양 감면"),
    yn("gyeongiChild", "경기도 유자녀 생애최초 감면"),
    yn("populationDeclineArea", "인구감소지역 감면"),
    num("populationDeclineRate", "인구감소지역 감면율", "%", default="25", when=("populationDeclineArea", (True,))),
    yn("heavyTaxExcludeYn", "유상거래 중과 제외 직접 적용"),
    yn("extravagance", "별장·고급주택 중과"),
    yn("temp1221", "2022-12-21 중과 완화안 가정"),
    yn("cultivation", "자경 농지"),
), summary=("how", "amount", "standardPrice", "own", "conArea")))

# ---- 대출 ------------------------------------------------------------------

REPAY = (("iSame", "원리금균등"), ("pSame", "원금균등"), ("endAll", "만기일시"), ("increase", "체증식"))

_add(Calc("loan", "대출이자", (
    money("amount", "대출금액", base=True, example="30000"),
    num("rate", "연 이자율", "%", base=True, example="4.2"),
    num("period", "대출 기간", "개월", base=True, example="360", help="최대 600개월"),
    pick("repayType", "상환 방식", REPAY, base=True),
    num("delay", "거치기간", "개월", default="0", when=("repayType", ("iSame", "pSame", "increase"))),
    Items("adjust", "중도상환·금리 변경", (
        num("serial", "적용 회차", "회", base=True, example="24"),
        pick("prerepayType", "중도상환", (("part", "일부 상환"), ("all", "전액 상환")), base=True),
        money("repayAmt", "일부 상환 금액", base=True, example="1000", when=("prerepayType", ("part",))),
        num("newRate", "변경 후 연 이자율", "%", base=True, example="4.7"),
    ), min=0, flag="adjustYn"),
), summary=("amount", "rate", "repayType", "period")))

# ---- 임대·거래 --------------------------------------------------------------

_add(Calc("commission", "중개보수", (
    pick("dealType", "계약 종류", (("sale", "매매"), ("lease", "전세"), ("rent", "월세")), base=True),
    money("amount", "거래금액", base=True, example="85000", help="매매가 · 전세금 · 월세 보증금"),
    money("rent", "월세", base=True, example="100", when=("dealType", ("rent",))),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("officetel", "오피스텔"), ("distribution", "분양권"), ("etc", "그 밖")), base=True),
    money("premium", "분양권 프리미엄", base=True, when=("realEstateType", ("distribution",))),
    num("customRate", "지정 요율", "%", help="적으면 법정 상한요율 대신 써요"),
    num("customVatRate", "부가세율", "%", default="10"),
    yn("prevRate", "2021년 개정 전 요율"),
), summary=("dealType", "amount", "rent", "realEstateType")))


# ---- 목록(UX-297 2절) ---------------------------------------------------------
# (섹션 제목, [(slug, 이름)]) — 목록 화면은 FORMS에 있는 것만 그린다.
SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("세금", (("acquisition", "취득세"), ("transfer", "양도소득세"), ("co-transfer", "법인양도세"), ("holding", "보유세"),
             ("property", "재산세"), ("landHolding", "토지 보유세"), ("buildingProperty", "건물 재산세"), ("inherit", "상속세"),
             ("inheritShare", "상속지분"), ("give", "증여세"), ("stamp", "인지세"), ("aggregate", "종합소득세"),
             ("houserent", "주택임대소득세"), ("deemedrent", "간주임대료"))),
    ("대출", (("loan", "대출이자"), ("newdti", "DSR/신DTI"), ("dti", "DTI"), ("ltv", "LTV"), ("loanable", "대출가능액"),
             ("income", "추정소득"), ("futureIncome", "장래소득"), ("rti", "RTI"), ("prerepay", "중도상환수수료"),
             ("overdue", "연체이자"))),
    ("임대·거래", (("commission", "중개보수"), ("profit", "임대수익률"), ("rentIncrease", "전월세 전환"),
                ("leaseRentCompare", "전세 vs 월세"), ("leaseInsure", "전세보증보험"), ("register", "등기비용"),
                ("legal", "법무사보수"), ("bond", "국민주택채권"), ("valuation", "감정평가수수료"))),
    ("경매", (("auctionLoan", "경락대출한도"), ("auctionCost", "경매비용"), ("buyPrice", "적정 매수·입찰가"))),
    ("건물·청약·기타", (("buildingPrice", "건물기준시가"), ("capacity", "건폐율·용적률"), ("reconstruction", "재건축 분담금"),
                    ("subscriptionScore", "청약 가점"), ("saving", "예적금이자"))),
)
