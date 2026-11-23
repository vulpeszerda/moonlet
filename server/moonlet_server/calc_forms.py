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

# ---- 2단계: 나머지 38종(같은 틀, 데이터만) ---------------------------------------
# 기본 칸은 [계산하기]가 360dp 첫 화면(780dp) 안에 들도록 골랐다(시험 test_calculate_button_on_first_screen).

YEAR = "년"
PEOPLE = "명"
REPAY3 = (("endAll", "만기일시"), ("pSame", "원금균등"), ("iSame", "원리금균등"))
REGION4 = (("seoul", "서울"), ("metro", "수도권"), ("megalo", "광역시"), ("etc", "기타"))
AREA4 = (("big", "85㎡ 초과"), ("85", "85㎡ 이하"), ("60", "60㎡ 이하"), ("40", "40㎡ 이하"))
HOUSE_TYPE3 = (("apt", "공동주택"), ("house", "기타 주택"), ("etc", "상가"))
ROOMS = (
    yn("roomDeduct", "방 공제"),
    num("room", "방 수", "개", when=("roomDeduct", (True,))),
    num("leaseRoom", "임대 방 수", "개", when=("roomDeduct", (True,))),
)

# 세금
_add(Calc("transfer", "양도소득세", (
    money("buyAmt", "취득가액", base=True, example="70000"),
    money("sellAmt", "양도가액", base=True, example="95000"),
    date("buyDate", "취득일자", base=True),
    date("sellDate", "양도일자", base=True),
    pick("own", "주택 수", (("one", "1주택"), ("two", "2주택"), ("more", "3주택 이상")), base=True),
    yn("conArea", "조정대상지역", base=True),
    num("liveYear", "거주기간", YEAR, base=True, example="2", help="2년 이상이면 실거주 요건 충족"),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("right", "분양권"), ("union", "입주권"), ("land", "토지"), ("other", "기타"))),
    date("approveDate", "관리처분인가일", when=("realEstateType", ("union",))),
    money("unionPrice", "조합원권리가액", when=("realEstateType", ("union",))),
    money("unionCost", "입주권 필요경비", when=("realEstateType", ("union",))),
    money("cost", "필요경비"),
    yn("baseDeduct", "기본공제", default="Y"),
    yn("jointOwnership", "공동명의"),
    num("jointRate", "공동명의 지분율", "%", when=("jointOwnership", (True,))),
    yn("aptYn", "아파트"),
    date("oneHouseDate", "최종 1주택일자"),
    yn("rentBusiness", "임대사업자"),
    yn("longRentExemption", "장기임대 조세특례"),
    num("rentYear", "임대기간", YEAR, help="비우면 보유기간으로 판정"),
    pick("adjustUnit", "차익 조정 단위", (("p", "비율"), ("m", "만원"))),
    num("diffAdjust", "양도차익 조정값"),
    yn("noOneHouse", "1주택 비과세 빼기"),
    yn("noHeavyTax", "다주택 중과 빼기"),
    yn("forceLongDeduct", "장기보유특별공제 강제 적용"),
    num("longDeductCustomRate", "장기보유특별공제율 직접", "%"),
    money("usedLongTermDeductThisYear", "올해 이미 쓴 장기보유공제"),
    yn("temp1221", "2022-12-21 완화안 가정"),
    yn("taxReform2026", "2026년 세제개편안 적용"),
), summary=("buyAmt", "sellAmt", "own", "conArea")))

_add(Calc("co-transfer", "법인양도세", (
    money("sellAmt", "양도가액", base=True, example="120000"),
    money("buyAmt", "취득가액", base=True, example="80000"),
    money("etcAmt", "소요경비", base=True),
    date("sellDate", "양도일자", base=True, help="비우면 오늘"),
    yn("nonBusinessHouse", "주택·분양권·입주권", base=True),
    yn("nonBusinessLand", "비사업용 토지", base=True),
    money("existingTaxBase", "올해 기존 과세표준"),
    money("lossDeduction", "이월결손금 등 공제"),
    yn("nonRegister", "미등기"),
)))

PROPERTY_ITEM = (
    money("amount", "공시가격", base=True, example="120000"),
    yn("cityArea", "도시지역", base=True),
    num("share", "지분율", "%", default="100"),
    yn("resident", "거주 중"),
    yn("conArea", "조정대상지역"),
    money("prePropTax", "전년도 재산세"),
    money("preCityTax", "전년도 도시지역분 재산세"),
)
HOLDING_REST = (
    yn("householdShare", "세대원과 공동 소유"),
    yn("jointSpecial", "부부공동 1주택 특례"),
    yn("corporation", "법인"),
    num("residencePeriod", "거주기간", YEAR),
    num("baseYear", "기준연도", example="2026", help="비우면 올해"),
    yn("taxReform2026", "2026년 세제개편안 선반영"),
    num("propTaxFairRate", "재산세 공정시장가액비율", "%"),
    num("synthTaxFairRate", "종부세 공정시장가액비율", "%"),
    money("synthTaxDeduct", "종부세 공제금액"),
    money("preSynthTax", "전년도 종부세"),
)

_add(Calc("holding", "보유세", (
    Items("property", "물건", PROPERTY_ITEM),
    yn("oneHouse", "1세대 1주택", base=True),
    yn("oldone", "만 60세 이상", base=True),
    num("age", "나이", "세", base=True, when=("oldone", (True,))),
    yn("longone", "5년 이상 보유", base=True),
    num("long", "보유기간", YEAR, base=True, when=("longone", (True,))),
    *HOLDING_REST,
), summary=("oneHouse", "oldone", "longone")))

_add(Calc("property", "재산세", (
    Items("property", "물건", PROPERTY_ITEM),
    yn("propertyOnly", "재산세만 (종부세 빼기)", base=True, default="Y"),
    yn("oneHouse", "1세대 1주택", base=True),
    yn("oldone", "만 60세 이상"),
    num("age", "나이", "세", when=("oldone", (True,))),
    yn("longone", "5년 이상 보유"),
    num("long", "보유기간", YEAR, when=("longone", (True,))),
    *HOLDING_REST,
), summary=("oneHouse",)))

_add(Calc("landHolding", "토지 보유세", (
    Items("land", "토지", (
        money("price", "개별공시지가", base=True, unit="만원/㎡", example="100"),
        num("area", "면적", "㎡", base=True, example="1000"),
        num("share", "지분율", "%", default="100"),
        text("region", "시·군·구", example="강남구", help="같은 시·군·구끼리 재산세를 합쳐요"),
        yn("cityArea", "도시지역"),
        money("prePropTax", "전년도 재산세", when=("burdenLimit", (True,))),
    )),
    yn("burdenLimit", "세부담상한 적용", base=True),
    money("preSynthTax", "전년도 토지분 종부세", base=True, when=("burdenLimit", (True,))),
    num("baseYear", "기준연도", example="2026", help="비우면 올해"),
    yn("taxReform2026", "2026년 세제개편안 선반영"),
)))

_add(Calc("buildingProperty", "건물 재산세", (
    money("price", "건물 시가표준액", base=True, example="50000"),
    pick("use", "건물 용도", (("general", "일반"), ("factory", "공장"), ("newFactory", "신설 공장"), ("luxury", "고급오락장")), base=True),
    yn("cityArea", "도시지역", base=True),
    yn("withLand", "부속토지 함께 계산", base=True),
    money("landPrice", "부속토지 공시지가", base=True, unit="만원/㎡", example="1000", when=("withLand", (True,))),
    num("sepArea", "별도합산 면적", "㎡", base=True, when=("withLand", (True,))),
    num("compArea", "종합합산 면적", "㎡", when=("withLand", (True,))),
    pick("fire", "소방분 중과", (("none", "해당 없음"), ("fire", "화재위험 2배"), ("bigFire", "대형 3배"))),
    num("share", "지분율", "%", default="100"),
    yn("burdenLimit", "세부담상한 적용"),
    money("prePropTax", "전년도 건물 재산세", when=("burdenLimit", (True,))),
    money("preSepTax", "전년도 별도합산 재산세", when=("burdenLimit", (True,))),
    money("preCompTax", "전년도 종합합산 재산세", when=("burdenLimit", (True,))),
)))

_add(Calc("inherit", "상속세", (
    money("amount", "상속재산가액", base=True, example="120000"),
    pick("spouse", "배우자", (("Y", "있음"), ("I", "있음·상속받음"), ("N", "없음")), base=True),
    money("spouseInheritAmt", "배우자 상속액", base=True, when=("spouse", ("I",))),
    num("deductChild", "자녀 수", PEOPLE, base=True),
    Items("minorList", "미성년 상속인", (num("age", "나이", "세", base=True),), min=0),
    Items("disabledList", "장애인 상속인", (
        pick("sex", "성별", (("M", "남"), ("F", "여")), base=True),
        num("age", "나이", "세", base=True),
    ), min=0),
    money("cost", "장례비용 등"),
    money("dept", "채무"),
    money("financialInheritAmt", "순금융재산"),
    money("cohabitAmt", "동거주택가액"),
    money("pastAmt", "사전증여재산"),
    money("commission", "감정평가수수료"),
    num("descendant", "직계비속 수", PEOPLE, when=("spouse", ("I",))),
    num("ascendant", "직계존속 수", PEOPLE, when=("spouse", ("I",))),
    num("deductOld", "고령자 수", PEOPLE),
    yn("generationSkip", "세대생략 상속"),
    money("generationSkipAmt", "세대생략 상속액", when=("generationSkip", (True,))),
    yn("minorYn", "세대생략 상속인 미성년", when=("generationSkip", (True,))),
    money("childDeductAmt", "자녀 1인당 공제액(개정안)"),
    money("lumpSumDeductAmt", "일괄공제액(개정안)"),
    money("synthLimitDeduct", "종합한도 차감액"),
), summary=("amount", "spouse", "deductChild")))

_add(Calc("inheritShare", "상속지분", (
    money("amount", "상속재산가액", base=True, example="50000", help="비우면 지분 비율만"),
    pick("spouse", "배우자", (("Y", "있음"), ("N", "없음")), base=True),
    num("children", "직계비속 수", PEOPLE, base=True, help="자녀, 없으면 손자녀"),
    num("parent", "직계존속 수", PEOPLE, base=True, help="직계비속이 없을 때만 반영"),
    num("brother", "형제자매 수", PEOPLE),
    num("relative", "4촌 이내 방계혈족 수", PEOPLE),
)))

_add(Calc("give", "증여세", (
    money("amount", "증여재산가액", base=True, example="80000"),
    pick("giver", "주는 사람", (("spouse", "배우자"), ("parent", "부모·조부모"), ("child", "자녀·손자녀"), ("relative", "친족"),
                              ("etc", "그 밖")), default="parent", base=True),
    yn("minor", "받는 사람 미성년", base=True, when=("giver", ("parent",))),
    yn("jump", "세대생략 증여", base=True, when=("giver", ("parent",))),
    money("dept", "채무 인수액"),
    money("pastAmount", "10년 안 같은 사람 증여액"),
    money("pastTax", "과거 증여세 납부액"),
    money("marrageCost", "결혼·출산 지원액", when=("giver", ("parent",))),
    money("taxFree", "비과세액"),
    money("commission", "감정평가수수료"),
    yn("payBehalf", "증여세 대신 내 줌"),
    yn("customDeductYn", "증여재산공제 직접 입력"),
    money("customDeduct", "증여재산공제액", when=("customDeductYn", (True,))),
)))

_add(Calc("stamp", "인지세", (
    money("amount", "계약서 기재금액", base=True, example="85000"),
    yn("house", "주택 소유권 이전", base=True, help="1억 원 이하 주택은 비과세"),
)))

_add(Calc("aggregate", "종합소득세", (
    money("rentIncome", "임대 소득", base=True, example="3000", help="월세 + 보증금 간주임대료"),
    money("income", "다른 소득", base=True, example="2500"),
    money("cost", "경비", base=True),
    num("family", "부양가족 수 (본인 빼고)", PEOPLE, base=True),
    num("child", "자녀 세액공제 자녀 수", PEOPLE),
    money("incomeDeduct", "기타 소득공제"),
    money("taxDeduct", "기타 세액공제"),
)))

_add(Calc("houserent", "주택임대소득세", (
    money("rent", "월세", base=True, example="150"),
    money("deposit", "보증금", base=True, example="10000"),
    yn("register", "등록 임대주택", base=True),
    num("period", "임대 기간", YEAR, base=True, when=("register", (True,))),
    money("totalAmt", "연 수입금액 직접", help="적으면 월세·보증금 대신 써요"),
)))

_add(Calc("deemedrent", "간주임대료", (
    Items("deposits", "물건", (
        money("deposit", "보증금", base=True, example="50000"),
        date("startDate", "입주일", help="입주·퇴거일은 모든 물건에 적거나 모두 비워 두세요"),
        date("endDate", "퇴거일"),
    ), kind="lists"),
    num("rate", "정기예금이자율", "%", base=True, example="3.1", help="국세청 고시 이자율"),
    pick("realEstateType", "물건 구분", (("house", "주택"), ("etc", "상가 등")), base=True),
    num("baseYear", "기준연도", example="2025", help="비우면 6월부터 올해, 5월까지 작년"),
)))

# 대출
_add(Calc("newdti", "DSR/신DTI", (
    money("yIncome", "연소득", base=True, example="7000"),
    Items("loan", "보유 대출", (
        money("amountTotal", "대출 총액", base=True, example="30000"),
        num("periodTotal", "대출 총기간", "개월", base=True, example="360"),
        num("rate", "금리", "%", base=True, example="4.2"),
        pick("loanType", "대출 종류", (
            ("mortgage", "주택담보대출"), ("middleLoan", "중도금·이주비"), ("leaseLoan", "전세자금대출"),
            ("depositLoan", "전세보증금담보대출"), ("creditLoan", "신용대출"), ("estateLoan", "비주택담보대출"),
            ("collateralLoan", "기타 담보대출"), ("savingLoan", "예·적금담보대출"), ("securityLoan", "유가증권담보대출"),
            ("cardLoan", "카드론"), ("etcLoan", "기타 대출"))),
        pick("repayType", "상환 방식", REPAY3 + (("increase", "체증식"),), default="pSame"),
        money("amountRemain", "대출 잔액", help="분할상환 대출은 꼭 적어요"),
        num("periodRemain", "잔여기간", "개월", help="분할상환 대출은 꼭 적어요"),
        money("amountLast", "만기상환액"),
        num("periodDelay", "거치기간", "개월"),
    )),
    pick("dcd", "계산 구분", (("dsr", "DSR"), ("newdti", "신DTI"))),
    date("baseDate", "기준일자", help="비우면 오늘"),
    yn("firstYearMethod", "초년도 원리금 기준"),
    yn("futureIncomeUse", "장래소득 적용"),
    num("age", "나이", "세", when=("futureIncomeUse", (True,))),
), summary=("yIncome", "dcd")))

_add(Calc("dti", "DTI", (
    money("yIncome", "연소득", base=True, example="6000"),
    money("amount", "대출금액", base=True, example="30000"),
    num("period", "대출기간", "개월", base=True, example="360"),
    num("rate", "금리", "%", base=True, default="5"),
    pick("repayType", "상환 방식", REPAY3, base=True),
    money("dept", "기존 대출금액"),
    num("deptRate", "기존 대출금리", "%", default="5"),
    pick("dcd", "계산 구분", (("dti", "DTI"), ("stress", "스트레스 DTI"))),
    num("stressRate", "스트레스 금리", "%", default="1", when=("dcd", ("stress",))),
    yn("firstYearMethod", "초년도 원리금 기준"),
)))

_add(Calc("ltv", "LTV", (
    money("amount", "대출금액", base=True, example="30000"),
    money("price", "담보가치", base=True, example="50000"),
    pick("realEstateType", "물건 유형", HOUSE_TYPE3, default="house", base=True),
    pick("regionType", "지역", REGION4, base=True),
    money("seniorBond", "선순위채권"),
    money("deposit", "임차보증금"),
    *ROOMS,
    money("priorityDeposit", "소액보증금 직접", help="적으면 지역 기준값 대신 써요"),
    yn("onLiving", "담보 물건에 거주 중"),
)))

_add(Calc("loanable", "대출가능액", (
    money("price", "담보가치", base=True, example="80000"),
    pick("realEstateType", "물건 유형", HOUSE_TYPE3, default="house", base=True),
    pick("regionType", "지역", REGION4, base=True),
    pick("regulationType", "규제", (("no", "비규제"), ("conArea", "조정대상"), ("specArea", "투기과열·투기")), base=True),
    pick("own", "주택 수", (("none", "무주택"), ("one", "1주택"), ("more", "다주택")), default="one", base=True),
    yn("firstOfLife", "생애최초 구입", base=True),
    num("baseDate", "기준일자", example="20260628", help="비우면 오늘"),
    money("seniorBond", "선순위채권"),
    money("deposit", "임차보증금"),
    *ROOMS,
    money("priorityDeposit", "소액보증금 직접", help="적으면 지역 기준값 대신 써요"),
    yn("onLiving", "담보 물건에 거주 중"),
)))

_add(Calc("income", "추정소득", (
    pick("incomeType", "소득 구분", (("admit", "인정소득"), ("report", "신고소득")), base=True),
    pick("admitType", "입증 기준", (("pension", "국민연금"), ("healthInsurance", "건강보험료")), base=True,
         when=("incomeType", ("admit",))),
    money("monthPaymentAmt", "월 납부액", base=True, example="20", help="최근 3개월 평균", when=("incomeType", ("admit",))),
    yn("officeWorker", "직장 소득자", base=True, when=("incomeType", ("admit",))),
    pick("reportType", "신고 대상", (("creditCard", "카드사용액"), ("etc", "기타 연소득")), base=True,
         when=("incomeType", ("report",))),
    money("creditCardAmt", "연 카드사용액", base=True, when=("reportType", ("creditCard",))),
    money("etcIncomeAmt", "기타 연소득", base=True, when=("reportType", ("etc",))),
    num("baseYear", "기준연도", example="2026", help="비우면 올해"),
), summary=("incomeType", "admitType", "reportType")))

_add(Calc("futureIncome", "장래소득", (
    money("income", "연소득", base=True, example="4000"),
    num("age", "나이", "세", base=True, example="28", help="20세 이상 35세 미만만 증가율 적용"),
    num("maturity", "대출 만기", YEAR, base=True, example="30"),
)))

_add(Calc("rti", "RTI", (
    pick("propertyType", "임대물건", (("housing", "주택"), ("nonHousing", "비주택")), base=True),
    money("yIncome", "연간 임대소득", base=True, example="3000"),
    yn("detailYn", "대출 조건으로 이자 계산", base=True),
    money("annualInterest", "연간 이자비용", base=True, when=("detailYn", (False,))),
    money("amount", "신규 대출금액", base=True, when=("detailYn", (True,))),
    pick("repayType", "상환 방식", REPAY3, base=True, when=("detailYn", (True,))),
    num("period", "대출기간", "개월", base=True, when=("repayType", ("pSame", "iSame"))),
    money("depositIncome", "보증금 간주소득"),
    money("existingInterest", "기존 대출 연이자", when=("detailYn", (True,))),
    num("rate", "신규 대출 금리", "%", default="4", when=("detailYn", (True,))),
    pick("rateType", "금리 유형", (("variable", "변동"), ("fixed", "고정")), when=("detailYn", (True,))),
    num("stressRate", "스트레스 가산금리", "%", default="1", when=("rateType", ("variable",))),
)))

_add(Calc("prerepay", "중도상환수수료", (
    money("amount", "중도상환 금액", base=True, example="10000"),
    num("rate", "수수료율", "%", base=True, example="1.2"),
    pick("type", "기간 입력", (("period", "기간으로"), ("date", "날짜로")), base=True),
    num("loanPeriod", "총 대출기간", "개월", base=True, when=("type", ("period",))),
    num("remainPeriod", "잔존기간", "개월", base=True, when=("type", ("period",))),
    date("loanDate", "대출일", base=True, when=("type", ("date",))),
    date("prerepayDate", "중도상환일", base=True, when=("type", ("date",))),
    date("endDate", "만기일", help="대출기간이 3년보다 짧을 때만"),
    money("firstAmount", "최초 대출금액", help="적으면 해마다 면제분을 빼요"),
    money("extraPaid", "올해 이미 추가 상환한 금액"),
    num("exemptRate", "연간 면제율", "%", default="10"),
)))

_add(Calc("overdue", "연체이자", (
    money("rent", "월 차임", base=True, example="80"),
    num("rate", "연체 이율", "%", base=True, example="12"),
    date("startDate", "납부 시작일", base=True),
    date("endDate", "계산 종료일", base=True),
    Items("pay", "납부", (
        date("date", "납부일", base=True),
        money("amount", "납부금액", base=True),
        money("updRent", "이때부터 바뀐 차임", when=("rentChange", (True,))),
    )),
    yn("interestFirst", "이자부터 충당"),
    yn("rentChange", "기간 중 차임 변동"),
)))

# 임대·거래
_add(Calc("profit", "임대수익률", (
    money("price", "매매가", base=True, example="85000"),
    money("deposit", "보증금", base=True, example="10000"),
    money("rent", "월세", base=True, example="350"),
    yn("loanYn", "대출 포함", base=True),
    money("loanAmt", "대출금", base=True, when=("loanYn", (True,))),
    num("rate", "대출 이율", "%", base=True, when=("loanYn", (True,))),
    yn("excludeLoan", "대출을 비용으로", when=("loanYn", (True,))),
    money("mOpex", "월 운영비"),
    money("yOpex", "연 운영비"),
    money("etcCost", "기타 비용"),
    money("etcProfit", "기타 연수익"),
    yn("autoAcquisitionCalc", "취득세 자동 계산"),
    yn("autoCommissionCalc", "중개보수 자동 계산"),
    yn("autoBondCalc", "국민주택채권 자동 계산"),
    pick("realEstateType", "물건 유형", (("etc", "기타"), ("house", "주택"), ("officetel", "오피스텔"), ("land", "토지"))),
    pick("regionType", "지역", (("seoul", "서울"), ("etc", "기타"))),
    pick("areaType", "전용면적", AREA4, default="85"),
    money("standardPrice", "시가표준액"),
    money("landStandardPrice", "토지 시가표준액"),
)))

_add(Calc("rentIncrease", "전월세 전환", (
    money("deposit", "보증금", base=True, example="30000"),
    money("rent", "월차임", base=True, example="100"),
    num("increaseRate", "상승률", "%", base=True, example="5"),
    pick("calcType", "계산 방식", (("transform", "전월세전환"), ("conversion", "환산보증금")), base=True),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("retail", "상가")), base=True, when=("calcType", ("transform",))),
)))

_add(Calc("leaseRentCompare", "전세 vs 월세", (
    money("leaseOwnFund", "전세 내 자금", base=True, example="30000"),
    money("leaseLoan", "전세 대출금", base=True, example="20000"),
    money("rentOwnFund", "월세 보증금 내 자금", base=True, example="5000"),
    money("rentLoan", "월세 보증금 대출금", base=True),
    money("rentMonthlyRent", "월세", base=True, example="120"),
    num("commonOwnReturnRate", "내 자금 기대수익률", "%", base=True, example="3"),
    num("commonLoanRate", "대출 이율", "%", base=True, example="4"),
    yn("advancedYn", "고급 계산"),
    num("compareMonths", "비교기간", "개월", example="24", when=("advancedYn", (True,))),
    num("leaseOwnReturnRate", "전세 내 자금 기대수익률", "%", when=("advancedYn", (True,))),
    num("leaseLoanRate", "전세 대출이율", "%", when=("advancedYn", (True,))),
    money("leaseOneTimeCost", "전세 일회성 비용", when=("advancedYn", (True,))),
    money("leaseMonthlyCost", "전세 추가 월비용", when=("advancedYn", (True,))),
    num("rentOwnReturnRate", "월세 보증금 기대수익률", "%", when=("advancedYn", (True,))),
    num("rentLoanRate", "월세 보증금 대출이율", "%", when=("advancedYn", (True,))),
    money("rentOneTimeCost", "월세 일회성 비용", when=("advancedYn", (True,))),
    money("rentMonthlyCost", "월세 추가 월비용", when=("advancedYn", (True,))),
), summary=("leaseOwnFund", "leaseLoan", "rentOwnFund", "rentMonthlyRent")))

_add(Calc("leaseInsure", "전세보증보험", (
    money("deposit", "전세보증금", base=True, example="30000"),
    money("price", "매매 시세", base=True, example="45000"),
    date("startDate", "계약 시작일", base=True),
    date("endDate", "계약 종료일", base=True),
    pick("realEstateType", "물건 유형", (("apt", "아파트"), ("house", "단독·다가구"), ("etc", "그 밖")), base=True),
    pick("regionType", "지역", (("metro", "수도권"), ("etc", "그 밖")), base=True),
    money("seniorBond", "선순위채권"),
    date("baseDate", "보증 신청일"),
    yn("preferentialYN", "보증료 우대대상"),
)))

_add(Calc("register", "등기비용", (
    money("amount", "거래금액", base=True, example="85000"),
    money("standardPrice", "시가표준액", base=True, example="62000", help="비우면 거래금액으로"),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("officetel", "오피스텔"), ("land", "토지"), ("farmLand", "농지"),
                                       ("etc", "그 밖")), base=True),
    pick("own", "주택 수 (이번 집 포함)", HOUSES, base=True, when=("realEstateType", ("house",))),
    yn("conArea", "조정대상지역", base=True, when=("realEstateType", ("house",))),
    pick("regionType", "지역", REGION4),
    pick("areaType", "전용면적", AREA4, default="85"),
    money("landStandardPrice", "토지 시가표준액"),
    yn("self", "셀프등기"),
    yn("firstOfLife", "생애최초 구입"),
    yn("corporation", "법인 취득"),
    yn("cultivation", "2년 이상 자경 농지", when=("realEstateType", ("farmLand",))),
    yn("firstDistribution", "임대사업자 최초분양 감면"),
    pick("dealType", "거래 유형", (("sale", "매매"), ("lease", "임대차"))),
), summary=("amount", "realEstateType", "own", "conArea")))

_add(Calc("legal", "법무사보수", (
    money("amount", "과세표준", base=True, example="50000"),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("building", "그 밖 건물")), base=True),
    yn("publicCost", "인지·증지 포함", base=True),
    money("stampAmount", "계약서 기재금액", base=True, when=("publicCost", (True,))),
)))

_add(Calc("bond", "국민주택채권", (
    money("standardPrice", "시가표준액", base=True, example="62000"),
    pick("registerType", "등기 원인", (("saleExchange", "매매·교환"), ("giveInherit", "증여·상속")), base=True),
    pick("realEstateType", "물건 유형", (("house", "주택"), ("land", "토지"), ("etc", "그 밖")), base=True,
         when=("registerType", ("saleExchange",))),
    pick("regionType", "지역", (("seoul", "서울·광역시"), ("etc", "그 밖")), base=True),
    money("landStandardPrice", "토지 시가표준액", help="토지·그 밖 부동산"),
)))

_add(Calc("valuation", "감정평가수수료", (
    money("amount", "예상평가액", base=True, example="80000"),
    pick("expenseType", "실비", (("no", "빼기"), ("basic", "기본 6만5천원"), ("actual", "직접 입력")), default="basic", base=True),
    money("expense", "실비", base=True, when=("expenseType", ("actual",))),
    pick("commissionType", "보일 기준", (("all", "전체"), ("low", "하한액"), ("standard", "기준액"), ("high", "상한액"))),
)))

# 경매
_add(Calc("auctionLoan", "경락대출한도", (
    money("appraisalAmt", "감정가", base=True, example="50000"),
    money("bidAmt", "낙찰가", base=True, example="40000"),
    money("marketPrice", "현재 시세", base=True, example="45000"),
    yn("bidBaseCheck", "낙찰가 기준", default="Y", help="처음 값은 1금융권 기준(2금융권은 90·80·80%, 비율 기준 끔)"),
    num("bidBase", "낙찰가 기준 비율", "%", default="80", when=("bidBaseCheck", (True,))),
    yn("appraisalBaseCheck", "감정가 기준", default="Y"),
    num("appraisalBase", "감정가 기준 비율", "%", default="70", when=("appraisalBaseCheck", (True,))),
    yn("marketPriceBaseCheck", "시세 기준", default="Y"),
    num("marketPriceBase", "시세 기준 비율", "%", default="70", when=("marketPriceBaseCheck", (True,))),
    yn("rateBaseCheck", "낙찰가율 기준", default="Y"),
)))

_add(Calc("auctionCost", "경매비용", (
    money("amount", "기준금액", base=True, example="50000", help="감정평가·매각수수료 기준"),
    money("security", "채권금액", base=True, example="30000"),
    pick("type", "물건 유형", (("etc", "일반 부동산"), ("apt", "아파트")), base=True),
    num("stakeholder", "이해관계인 수", PEOPLE, default="0"),
    num("targetCnt", "목적물 수", "개", default="2"),
)))

_add(Calc("buyPrice", "적정 매수·입찰가", (
    num("targetProfitRate", "목표 수익률", "%", base=True, example="5"),
    money("rent", "예상 월차임", base=True, example="150"),
    money("deposit", "예상 보증금", base=True, example="5000"),
    yn("loanYn", "대출 포함", base=True),
    money("loanAmt", "대출금", base=True, when=("loanYn", (True,))),
    num("rate", "대출 이율", "%", base=True, when=("loanYn", (True,))),
    yn("excludeLoan", "대출을 비용으로", when=("loanYn", (True,))),
    money("mOpex", "월 운영비"),
    money("yOpex", "연 운영비"),
)))

# 건물·청약·기타
STRUCTURES = ("철근콘크리트조", "철골(철골철근)콘크리트조", "철골조", "경량철골조", "연와조", "시멘트벽돌조", "시멘트블록조",
              "보강콘크리트조", "보강블록조", "프리캐스트 콘크리트조", "라멘조", "석조", "통나무조", "목구조", "목조", "ALC조",
              "철골조 중 조립식패널(EPS)", "스틸하우스조", "와이어패널조", "조립식패널조", "석회 및 흙벽돌조", "돌담 및 토담조",
              "황토조", "기계식주차전용빌딩", "철파이프조", "컨테이너건물")


def _index(name, label, values) -> Field:
    return num(name, label, help=f"고를 수 있는 값: {values}")


_add(Calc("buildingPrice", "건물기준시가", (
    num("totalFloorArea", "연면적", "㎡", base=True, example="84.9"),
    num("buildYear", "준공연도", base=True, example="2015"),
    pick("structure", "구조", tuple((s, s) for s in STRUCTURES), base=True),
    pick("usage", "용도", (("living", "주거용"), ("business", "상업용"), ("industry", "공업용")), base=True),
    pick("houseType", "주택 구분", (("apt", "아파트"), ("etcHouse", "기타 주거용")), base=True, when=("usage", ("living",))),
    num("topFloor", "최고층수", "층", base=True, help="지하층·옥탑 빼고"),
    num("usageScore", "용도지수", help="아파트 110 · 기타 주거용 100"),
    money("buildStandardAmount", "신축가격기준액", unit="만원/㎡", help="비우면 고시 기준액"),
    yn("customBaseYear", "기준연도 직접"),
    num("baseYear", "기준연도", when=("customBaseYear", (True,))),
    num("remodelYear", "개축연도"),
    num("parkingCount", "주차대수", "대"),
    yn("giveInherit", "상속·증여 평가"),
    money("landOfficialPrice", "토지 공시지가", when=("giveInherit", (True,))),
    _index("detail_roofMaterial", "지붕재료 지수", "100 슬래브·기와 · 80 패널·유리·슬레이트 · 60 함석·천막"),
    _index("detail_intelligentSystem", "인텔리전트빌딩 지수", "110 인증 3·4등급 · 120 인증 1·2등급"),
    _index("detail_singleHouse", "단독주택 지수", "120 · 140"),
    _index("detail_apartment", "공동주택 지수", "120 전용 149~215㎡ · 140 215㎡ 이상"),
    _index("detail_facilitiesFloor", "상가 층수 지수", "120 · 105"),
    _index("detail_underground", "지하 지수", "80 · 70"),
    _index("detail_annex", "부속건물 지수", "60"),
    _index("detail_remodeled", "일부 개축 지수", "110 1회 · 120 2회 이상"),
    _index("detail_noWall", "무벽건물 지수", "80 · 70 · 60"),
    _index("detail_diagnosis", "구조안전진단 지수", "90 · 80 · 60 · 30"),
    _index("detail_demolition", "철거대상 지수", "30 사용 중 · 0 사용 안 함"),
    num("detail_normalPortion", "정상 사용 면적 비율", "%"),
), summary=("totalFloorArea", "buildYear", "structure", "usage")))

_add(Calc("capacity", "건폐율·용적률", (
    num("ground", "대지면적", "㎡", base=True, example="500"),
    Items("buildings", "건물", (), kind="floors", floor=num("floor", "면적", "㎡", example="250")),
)))

_add(Calc("reconstruction", "재건축 분담금", (
    money("myAppraisal", "내 종전자산 감정평가액", base=True, example="80000"),
    money("myUnitPrice", "조합원 분양가", base=True, example="120000"),
    pick("mode", "비례율", (("rate", "직접 입력"), ("project", "사업 규모로 추정")), base=True),
    num("ratio", "비례율", "%", base=True, example="100", when=("mode", ("rate",))),
    num("memberCnt", "조합원 수", PEOPLE, base=True, when=("mode", ("project",))),
    num("floorArea", "공사 연면적", "평", base=True, when=("mode", ("project",))),
    money("costPyeong", "평당 공사비", base=True, when=("mode", ("project",))),
    money("avgAppraisal", "조합원 평균 감정평가액", when=("mode", ("project",))),
    money("avgMemberPrice", "평균 조합원 분양가", when=("mode", ("project",))),
    num("generalCnt", "일반분양 세대수", "세대", when=("mode", ("project",))),
    money("generalPrice", "일반분양 평균 분양가", when=("mode", ("project",))),
    money("etcIncome", "기타 수입", when=("mode", ("project",))),
    num("etcCostRate", "기타 사업비 비율", "%", when=("mode", ("project",))),
    money("buyPrice", "매수가(현재 시세)"),
    money("newPrice", "입주 후 예상 시세", help="적으면 매수가도 적어요"),
    money("moveLoan", "본인 부담 이주비 대출"),
    num("moveRate", "이주비 금리", "%", help="이주비 대출이 있으면 적어요"),
    num("moveMonths", "이주~입주 기간", "개월", help="이주비 대출이 있으면 적어요"),
), summary=("myAppraisal", "myUnitPrice", "mode", "ratio")))

_add(Calc("subscriptionScore", "청약 가점", (
    date("noticeDate", "입주자모집공고일", base=True),
    date("birthDate", "생년월일", base=True),
    date("selfJoinDate", "청약통장 가입일", base=True),
    pick("maritalStatus", "혼인", (("single", "미혼"), ("married", "기혼"), ("divorced", "이혼·사별")), base=True),
    date("marriageDate", "혼인신고일", base=True, when=("maritalStatus", ("married", "divorced"))),
    pick("houseStatus", "세대 주택", (("none", "무주택"), ("small", "소형·저가 1호"), ("own", "유주택")), base=True),
    num("childUnder30Count", "30세 미만 미혼 자녀", PEOPLE, base=True),
    num("parentCount", "부양 직계존속", PEOPLE, base=True, help="3년 이상 같은 주민등록표"),
    num("childOver30Count", "30세 이상 미혼 자녀", PEOPLE),
    num("grandChildCount", "부모 잃은 미혼 손자녀", PEOPLE),
    date("selfHomelessDate", "본인 무주택 된 날", help="주택을 판 적이 있을 때만"),
    date("spouseHomelessDate", "배우자 무주택 된 날", when=("maritalStatus", ("married",))),
    date("spouseJoinDate", "배우자 청약통장 가입일", when=("maritalStatus", ("married",))),
), summary=("maritalStatus", "houseStatus", "childUnder30Count", "parentCount")))

_add(Calc("saving", "예적금이자", (
    money("deposit", "예금액", base=True, example="1000"),
    money("saving", "월 적금액", base=True, example="50"),
    num("period", "기간", "개월", base=True, example="12"),
    num("rate", "연 이자율", "%", base=True, example="3.5"),
    pick("interestType", "이자 방식", (("simple", "단리"), ("compound", "월복리")), base=True),
    pick("taxType", "과세", (("none", "비과세"), ("basic", "일반 15.4%"), ("custom", "기타")), default="basic"),
    num("taxRate", "세율", "%", example="9.5", when=("taxType", ("custom",))),
)))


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
