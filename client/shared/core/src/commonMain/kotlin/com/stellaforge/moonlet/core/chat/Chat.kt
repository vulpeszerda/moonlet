package com.stellaforge.moonlet.core.chat

import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

/*
 * 그리핀 대화 화면 데이터(네이티브 화면, 집주인 지시 LEADER-704). 서버 `cc_view.py`가 준다 — 노드가 아니라 데이터라 앱이 제 컴포넌트로 그린다.
 * 모르는 칸은 무시하고(MoonletJson ignoreUnknownKeys), 모르는 줄 종류(ChatItem.type)는 화면이 건너뛴다 — 서버가 먼저 늘려도 앱이 깨지지 않게.
 */

/** 이 앱이 아는 데이터 판. 서버가 더 큰 판을 주면 화면이 SDUI로 돌아간다(그럴 일이 생기면 서버가 판을 올린다). */
const val CHAT_VIEW_VERSION = 1

/** 다시 물을 때 보낼 지문 수(주소 길이 약 2.6KB까지 — [ChatView.have]). */
internal const val HAVE_MAX = 200

/**
 * 누르면 할 일 — 셋 중 하나: [route]+[params](앱 안 화면 열기) · [op]+[args](동작, [confirm]이면 먼저 묻기) · [copy](클립보드, [message] 알림) · [url](바깥 주소).
 */
@Serializable
data class ChatDo(
    val route: String? = null,
    val params: Map<String, String> = emptyMap(),
    val op: String? = null,
    val args: JsonObject = JsonObject(emptyMap()),
    val confirm: String? = null,
    val copy: String? = null,
    val message: String? = null,
    val url: String? = null,
)

/** 글자 꾸밈 조각(서버 markdown.runs). */
@Serializable
data class TextRun(
    val text: String = "",
    val bold: Boolean = false,
    val italic: Boolean = false,
    val code: Boolean = false,
    val url: String? = null,
)

/**
 * 마크다운 블록(서버 markdown.doc): [t] = p · h(level) · li(marker, level) · sub(indent dp) · code(text, copy) · quote · table(head, rows) · rule ·
 * ui(node — 서버 chat_ui가 검사한 SDUI 노드, runs = 대체 글) · ui_wait(흘러오는 중 아직 안 닫힌 UI 블록, 렌더러 35 — UX-286).
 * [gap]은 블록 위 간격 토큰 이름(none·sm·md·xl) — 규칙은 서버가 정한다. 모르는 블록은 runs로 그린다(옛 앱).
 */
@Serializable
data class DocBlock(
    val t: String = "p",
    val gap: String = "none",
    val runs: List<TextRun> = emptyList(),
    val level: Int = 0,
    val marker: String = "",
    val indent: Int = 0,
    val text: String = "",
    val copy: String? = null,
    val head: List<List<TextRun>> = emptyList(),
    val rows: List<List<List<TextRun>>> = emptyList(),
    val node: JsonObject? = null,
)

@Serializable
data class TextLink(val text: String = "", val url: String = "")

@Serializable
data class ChatFile(
    val name: String = "",
    val kind: String = "",
    val image: Boolean = false,
    val url: String? = null,
    /** 내 말 첨부: 세션에 이미 올린 파일 id — [✎ 수정](LEADER-1228)이 그 파일을 다시 붙여 보낸다. 옛 서버는 null. */
    val id: String? = null,
)

@Serializable
data class ToolLine(val text: String = "", val tone: String = "muted", val url: String? = null)

@Serializable
data class Todo(val text: String = "", val status: String = "pending")

@Serializable
data class StateDot(val label: String = "", val tone: String = "idle")

/**
 * 대화 줄 하나. [type]마다 쓰는 칸이 다르다:
 * time(label) · user(text, links, files) · model(name) · answer(doc) · copy(text = 복사할 답 또는 null, regen) ·
 * tools(title, lines) · error(text) · line(text, tone) · file(name, url) · todos(items) ·
 * tf_ticket(head, title, state, owner, do) · tf_ask(head, ticket, node, title, question, choices, answered, needs, do) · tf_notice(text, do) ·
 * ask(question, text = 고른 답 또는 "답하지 않음" — 닫힌 질문의 기록 카드, issue #621).
 * 바뀐 것만 받을 때([ChatView.delta]) 앱이 가진 줄과 같은 줄은 [key]와 [same]만 온다 — [ChatView.mergedInto]가 앱의 줄로 채운다.
 */
@Serializable
data class ChatItem(
    val key: String,
    val type: String = "",
    val same: Boolean = false,
    val label: String = "",
    val text: String? = null,
    val links: List<TextLink> = emptyList(),
    val files: List<ChatFile> = emptyList(),
    val name: String = "",
    val doc: List<DocBlock> = emptyList(),
    val regen: Boolean = false,
    val title: String = "",
    val lines: List<ToolLine> = emptyList(),
    val tone: String = "muted",
    val url: String? = null,
    val items: List<Todo> = emptyList(),
    val head: String = "",
    val state: StateDot? = null,
    val owner: String? = null,
    val ticket: String = "",
    val node: String = "",
    val question: String? = null,
    val choices: List<String> = emptyList(),
    val answered: String? = null,
    val needs: String? = null,
    /** tf_ask(LEADER-920 안 B): 맨 아래 답하기 입력창의 칩 · 칩 없이 글·첨부만 보낸 답([free], 없으면 ↑ 없음) · 첨부 한도·조각 크기. 옛 서버는 비움. */
    val chips: List<TfChip> = emptyList(),
    val free: String? = null,
    @SerialName("max_files") val maxFiles: Int = 0,
    val chunk: Int? = null,
    @SerialName("do") val action: ChatDo? = null,
    /** 내 말 줄: 앱이 보낼 때 붙인 id(LEADER-775). 띄워 둔 말풍선을 이 줄로 맞춰 걷는다. */
    val cid: String? = null,
    /** 내 말 줄: 롤플레이 OOC 지시(UX-371) — 대사([text])와 따로 보낸 다음 장면 지시. 대사 말풍선 위 점선 블록으로 그린다. 없으면 null. */
    val ooc: String? = null,
    /** 내 말 줄: 링크를 칩으로 빼기 전 원문(다를 때만). [✎ 수정](LEADER-1228)이 입력창에 그대로 채운다. 없으면 [text]. */
    val src: String? = null,
    /** 줄 내용의 지문(SDUI와 같은 방식, AR-41). 다시 물을 때 [ChatView.have]로 보내면 같은 줄은 [same]으로 온다(LEADER-880). 옛 서버는 null. */
    val h: String? = null,
)

/** 결정 답하기 칩 하나: 보이는 글 · 보낼 답(tf 선택지 그대로) · 추천이면 강조(LEADER-920). */
@Serializable
data class TfChip(val label: String, val choice: String, val recommended: Boolean = false)

/**
 * 지금 턴의 상태 줄. [tpl]·[elapsed]가 오면(DV-1706) 앱이 받은 때부터 제 시계로 초를 더해 [tpl]의 `{t}`를 채워 1초마다 다시 그린다
 * ([ticked]). 옛 서버는 둘 다 null — [text]를 그대로(이벤트가 올 때만 바뀐다).
 */
@Serializable
data class LiveStatus(
    val text: String = "",
    val tone: String = "live",
    val working: Boolean = false,
    val tpl: String? = null,
    val elapsed: Int? = null,
)

/** 답 끝 뒤 백그라운드 작업 줄. [tpl]·[elapsed]는 [LiveStatus]와 같다. */
@Serializable
data class LiveJob(val id: String, val label: String = "", val tpl: String? = null, val elapsed: Int? = null)

/** [tpl]의 경과 자리. 서버 ccengine `ELAPSED_SLOT`과 같다. */
const val ELAPSED_SLOT = "{t}"

/** 경과 초를 서버(ccengine `_elapsed`)와 같은 꼴로: 59초 · 1분 0초 · 12분 5초. */
fun elapsedText(sec: Long): String = if (sec >= 60) "${sec / 60}분 ${sec % 60}초" else "${sec}초"

/**
 * 받은 뒤 [plus]초가 지났을 때 보일 글. [tpl]·[elapsed]가 없거나 자리가 없으면(옛 서버) [text] 그대로.
 */
fun ticked(text: String, tpl: String?, elapsed: Int?, plus: Long): String =
    if (tpl == null || elapsed == null || ELAPSED_SLOT !in tpl) text
    else tpl.replaceFirst(ELAPSED_SLOT, elapsedText(elapsed + plus))

/** 지금 도는 턴: 답 글 · 작업 목록 · 상태 · 답 끝이면 백그라운드 작업 줄. */
@Serializable
data class LiveTurn(
    val doc: List<DocBlock> = emptyList(),
    val todos: List<Todo> = emptyList(),
    val status: LiveStatus = LiveStatus(),
    val jobs: List<LiveJob> = emptyList(),
)

/**
 * 답을 기다리는 질문(kind: permission · choice · workspace · 그 밖). choice·permission은 맨 아래 답하기 입력창에서 답한다(issue #621).
 * [question]은 서버가 종류마다 지은 질문 글(옛 서버는 choice만 준다) · [free]면 직접 쓴 답도 받는다.
 */
@Serializable
data class AskCard(
    val id: Int,
    val kind: String = "",
    val tool: String = "",
    val summary: String = "",
    val note: String = "",
    val question: String = "",
    val choices: List<String> = emptyList(),
    val free: Boolean = false,
)

@Serializable
data class WaitingItem(val id: Int, val text: String = "", val files: List<String> = emptyList(), val cid: String? = null, val ooc: String? = null)

@Serializable
data class Waiting(
    val items: List<WaitingItem> = emptyList(),
    val now: Boolean = false,
    /** [지금 보내기] 바로 왼쪽 글(#595, UX-190) — 멈추고 보내는 엔진의 "현재 응답을 멈추고 보내요"·멈추는 중 글. 없으면 "". */
    @SerialName("now_note") val nowNote: String = "",
)

@Serializable
data class BandRow(
    val ask: Boolean = false,
    val tone: String = "idle",
    val id: String = "",
    val title: String = "",
    /** 지금 그 일을 맡은 모듈 이름(LEADER-797) — 행 첫 줄 `번호 · 담당`. 옛 서버는 보내지 않는다. */
    val who: String = "",
    val line: String = "",
    @SerialName("do") val action: ChatDo? = null,
)

/** 입력창 위 tf 진행 띠. [fold]면 [summary] 한 줄로 접고(펼침은 기기에 기억), 아니면 행을 바로 보인다. */
@Serializable
data class Band(
    val rows: List<BandRow> = emptyList(),
    val fold: Boolean = false,
    val count: Int = 0,
    val asks: Int = 0,
    val summary: String = "",
    val all: ChatDo? = null,
)

@Serializable
data class Chip(val label: String = "", val icon: String = "", @SerialName("do") val action: ChatDo? = null)

/** 모델 바텀시트 한 줄. [fixed]면 CLI가 정한 모델이라 고를 수 없다(SDUI model_sheet와 같다). */
@Serializable
data class ModelChoice(
    val id: String = "",
    val name: String = "",
    val note: String? = null,
    val efforts: List<String> = listOf(""),
    val fixed: Boolean = false,
    /** 노력을 안 줬을 때 이 모델이 쓰는 단계 · 이 모델엔 노력이 없음 · "기본" 줄이 풀린 모델 이름(엔진이 실어 준 값, LEADER-705·708). */
    @SerialName("effort_default") val effortDefault: String? = null,
    @SerialName("no_effort") val noEffort: Boolean = false,
    val resolved: String? = null,
)

@Serializable
data class BranchChoice(
    val name: String = "",
    val current: Boolean = false,
    val note: String? = null,
    @SerialName("do") val action: ChatDo? = null,
)

@Serializable
data class SheetItem(
    val icon: String = "",
    val title: String = "",
    val note: String? = null,
    @SerialName("do") val action: ChatDo? = null,
)

@Serializable
data class StrictSwitch(val on: Boolean = false, @SerialName("do") val action: ChatDo? = null)

/**
 * 입력창 아랫줄 칩. type = model(모델·노력 바텀시트 재료 — [choices]가 없으면 [action]으로 고르기 화면) · branch(브랜치 바텀시트 재료).
 */
@Serializable
data class ComposerTool(
    val type: String,
    val label: String = "",
    @SerialName("do") val action: ChatDo? = null,
    val model: String = "",
    val effort: String = "",
    val choices: List<ModelChoice> = emptyList(),
    val efforts: Map<String, String> = emptyMap(),
    /** 모델 시트 [노력] 줄 글(기본이면 풀린 단계 "기본 · 높음") · 노력 시트 "기본" 줄 설명 — 서버가 정한다(LEADER-705). */
    @SerialName("effort_shown") val effortShown: String? = null,
    @SerialName("effort_base") val effortBase: String? = null,
    /** 노력을 고를 수 없을 때 보이기만 하는 글(Kimi Code·grok — "기본 · 최대"·"노력 없음", LEADER-708). */
    @SerialName("effort_locked") val effortLocked: String? = null,
    val note: String? = null,
    /** 모델·노력을 고르면 부를 동작. 없으면 대화의 options, 새 세션은 draft(DV-804). */
    val op: String? = null,
    val now: String = "",
    val worktree: SheetItem? = null,
    val blocked: String? = null,
    val branches: List<BranchChoice> = emptyList(),
    val strict: StrictSwitch? = null,
) {
    /**
     * 새 세션에서 고른 모델·노력으로 바꾼 모델 칩(DV-924) — 서버 model_sheet_data(draft)·model_chip_label(short)와 같은 글.
     * 서버가 준 칩은 기본 모델·기본 노력 상태다. 앱이 고른 값을 들고 있어 서버에 묻지 않고 글을 바꾼다.
     * 기대값은 서버 시험이 만든 고정본(new-model-labels.json)이다 — 서버 규칙이 바뀌면 그 시험이 먼저 걸린다.
     */
    fun picked(model: String, effort: String): ComposerTool {
        if (choices.isEmpty()) return this
        fun name(e: String) = efforts[e] ?: EFFORT_LABELS[e] ?: e
        val cur = choices.firstOrNull { it.id == model }
        val learned = cur?.effortDefault?.takeIf { it.isNotEmpty() }
        val noEff = cur?.noEffort == true
        val shownModel = if (model.isNotEmpty()) cur?.name ?: model else choices.firstOrNull { it.id.isEmpty() }?.resolved ?: "기본 모델"
        val e = effort.ifEmpty { learned.orEmpty() }
        val chip = when {
            e.isNotEmpty() -> "$shownModel · ${name(e)}"
            noEff -> "$shownModel · 노력 없음"
            else -> shownModel
        }
        val shown = if (effort.isNotEmpty() || learned == null) name(effort) else "기본 · ${name(learned)}"
        val locked = if ((cur?.efforts ?: listOf("")).size <= 1 && (learned != null || noEff)) (if (learned != null) shown else "노력 없음") else null
        return copy(label = chip, model = model, effort = effort, effortShown = shown, effortLocked = locked,
            effortBase = learned?.let { "지금 $it · 모델마다 정해진 기본값" } ?: "모델마다 정해진 기본값")
    }
}

/** 노력 단계 글(서버 ui/screens/cc.py EFFORT_LABELS와 같다). 칩의 [ComposerTool.efforts]에 없는 단계(고를 수 없는 기본 — grok)에 쓴다. */
private val EFFORT_LABELS = mapOf("" to "기본", "low" to "낮음", "medium" to "중간", "high" to "높음", "xhigh" to "매우 높음", "max" to "최대",
    "ultracode" to "ultracode")

@Serializable
data class Attach(val max: Int = 20, val chunk: Int? = null)

@Serializable
data class ComposerSpec(
    val placeholder: String = "메시지를 적어요",
    /** 처음 채울 글(새 세션의 [그리핀에서 이어 얘기하기] 링크, LEADER-618). */
    val value: String = "",
    val hint: String? = null,
    val disabled: Boolean = false,
    val attach: Attach? = null,
    val tools: List<ComposerTool>? = null,
    val plus: List<SheetItem> = emptyList(),
    val stop: Boolean = false,
    /** 지금 보내면 대화가 아니라 대기열로 간다(답하는 중, LEADER-730). */
    val queues: Boolean = false,
    /** `!`로 시작하는 글을 셸 명령으로 바로 돌린다(bash 세션 밖의 열린 세션, LEADER-740) — 입력창 아래 안내 줄이 바뀐다. */
    val bang: Boolean = false,
    /** Claude 입력어 추천(LEADER-973·UX-267 A안): 빈 입력창에 흐린 글로 보이고, 이 글로 바로 보낼 수 있다. 보일 조건은 서버가 정한다. */
    val suggestion: String? = null,
)

@Serializable
data class Greeting(val title: String = "", val note: String? = null, val icon: String? = null)

/** 고르는 칩 하나(에이전트·레포). */
@Serializable
data class Choice(val id: String = "", val label: String = "")

/** 레포 없는 새 대화(OpenRouter)의 모델 줄: 이름 · id + [바꾸기](고르기 화면). */
@Serializable
data class ModelLine(val name: String = "", val id: String = "", @SerialName("do") val action: ChatDo? = null)

/** 레포 고르기 시트의 한 줄(이름 · 폴더 경로). [closed]는 그 레포의 보관한 세션 수(`/api/cc/state`만 — 홈 레포 줄 글, DV-928). */
@Serializable
data class RepoChoice(val id: String = "", val name: String = "", val path: String = "", val closed: Int = 0)

/**
 * 새 세션의 레포 줄(LEADER-791, UX-162): 지금 레포([id]·[name]·[path]) + [바꾸기] 시트에 띄울 레포들([items] — 최근에 일한 것이 위).
 * 고르면 앱이 r을 바꿔 화면을 다시 받는다(그 레포 세션 목록의 [+ 새 세션]과 같아진다).
 */
@Serializable
data class RepoLine(val id: String = "", val name: String = "", val path: String = "", val items: List<RepoChoice> = emptyList())

/** 레포가 하나도 없을 때의 안내와 [레포 추가](옛 서버는 [레포 관리]). */
@Serializable
data class NeedRepo(val title: String = "", val label: String = "", @SerialName("do") val action: ChatDo? = null)

/**
 * 새 세션·새 대화 화면(DV-804, 서버 cc_view.new_view — SDUI admin.cc/new와 같은 값). 동작은 SDUI 액션(route admin.cc/new)을 그대로 부른다:
 * 보내기 = start([start] 인자 + form text·files·repo·backend), 칩 = draft·switch_repo·strict, [+] 예약으로 = to_schedule.
 * [agents]가 있으면 에이전트 칩(고른 것 [agent]) — [draft]면 고를 때마다 draft를 불러 아랫줄 칩이 그 에이전트 것으로 바뀐다.
 * [repos]는 r 없는 옛 링크의 레포 칩(고른 것 [repo]) — 이 앱에는 대신 [repoLine]이 온다(레포 줄 → 시트, LEADER-791).
 */
@Serializable
data class ChatNew(
    val v: Int = 1,
    val off: Boolean = false,
    val title: String = "",
    val subtitle: String? = null,
    @SerialName("need_repo") val needRepo: NeedRepo? = null,
    val model: ModelLine? = null,
    val repos: List<Choice>? = null,
    val repo: String? = null,
    @SerialName("repo_line") val repoLine: RepoLine? = null,
    val agents: List<Choice> = emptyList(),
    val agent: String? = null,
    val draft: Boolean = false,
    val greeting: Greeting? = null,
    val composer: ComposerSpec = ComposerSpec(),
    val start: JsonObject = JsonObject(emptyMap()),
    val topics: List<String> = emptyList(),
    /** 앱 바 제목 앞 문양 이름(노바 새 대화 — "nova", LEADER-889). */
    val glyph: String? = null,
    /** 앱 바 [⋮] 바텀시트 줄(노바 새 대화 — '이전 대화' 한 줄, LEADER-952 · UX-253). 비면 [⋮]를 그리지 않는다. */
    val menu: List<SheetItem> = emptyList(),
)

/**
 * 에이전트 하나(DV-924, 서버 cc_view.backend_data): [pick]이 repo면 레포에서 돈다(아니면 레포 없는 대화 — openrouter).
 * [agent]면 새 worktree를 고를 수 있다. [model]은 기본 모델·기본 노력 상태의 모델 칩 재료(OpenCode는 고르기 화면 [ComposerTool.action]).
 */
@Serializable
data class ChatAgent(
    val name: String = "",
    val label: String = "",
    val pick: String = "repo",
    val agent: Boolean = false,
    val model: ComposerTool? = null,
)

/**
 * 새 세션 브랜치 칩 재료(DV-924, `GET /api/cc/repos/{id}/git`). [git]이 아니면 칩이 없다.
 * [tool]은 레포 폴더 지금 브랜치로 그린 칩 — worktree 줄은 앱이 고른 에이전트·worktree로 붙인다([top]·[here]·[newLabel]).
 */
@Serializable
data class RepoGit(
    val git: Boolean = false,
    val top: Boolean = false,
    val here: String = "",
    @SerialName("new_label") val newLabel: String = "새 worktree",
    val tool: ComposerTool? = null,
)

/** 세션 열기 몸통(DV-924, `POST /api/cc/sessions`) — 앱이 고른 값. 같은 [cid]로 다시 보내면 같은 세션. */
@Serializable
data class StartRequest(
    @SerialName("repo_id") val repoId: Int? = null,
    val backend: String? = null,
    val model: String? = null,
    val effort: String? = null,
    val worktree: Boolean = false,
    val text: String = "",
    val files: List<String> = emptyList(),
    val tf: String? = null,
    val title: String? = null,
    val cid: String? = null,
    /** 소속(#571): 그리핀 메뉴 밖에서 연 새 대화가 싣는다(예 tf_module + 모듈 주소). 없으면 그리핀. */
    val scope: String? = null,
    val target: String? = null,
    /** 롤플레이 메뉴의 새 롤플레이면 "roleplay"(UX 명세 DV-5532) — 서버가 롤플레이 레포·grok으로 연다. */
    val list: String? = null,
    /** 파일·서재 노바: 노바를 연 때 보던 화면 글(UX-397) — 서버가 엔진 맥락으로 싣는다(대화 줄에는 안 보임). 옛 서버는 무시한다. */
    val context: String? = null,
    /** 첫 메시지를 앱이 대신 보냈다(파일 노바 주간 정리안 "이번 주 정리안 보여 줘", LEADER-1362 3번) — 엔진이 집주인 확인 말로 치지 않는다. */
    val auto: Boolean = false,
)

@Serializable
data class StartedSession(val id: Int = 0)

@Serializable
data class Started(val session: StartedSession = StartedSession())

@Serializable
data class SwitchRequest(val branch: String)

@Serializable
data class Toasted(val toast: String? = null)

/** 대화가 사는 메뉴(DV-5907, `GET /api/cc/sessions/{sid}/home`) — 노바는 그 노바가 붙은 메뉴, 롤플레이는 롤플레이, tf 모듈 대화는 tf. */
@Serializable
data class SessionHome(val menu: String? = null)

/** 레포 추가 몸통(DV-957, `POST /api/cc/repos`). 이름이 비면 폴더 이름. */
@Serializable
internal data class RepoRequest(val path: String, val name: String = "")

/** 레포 추가 결과: 등록한 레포(`/api/cc/state` 레포 한 줄과 같은 모양 — 저장소에 바로 얹는다)와 알림 글. */
@Serializable
data class AddedRepo(val repo: RepoChoice = RepoChoice(), val toast: String? = null)

/** 제목 바꾸기: 제목 칸(처음 [value]) + [저장] = SDUI 액션 rename(form title). */
@Serializable
data class RenamePage(val value: String = "", val note: String? = null)

/** 보관 화면의 worktree 카드. [warn]이면 변경 줄을 주의 색으로. */
@Serializable
data class WorktreeCard(
    val path: String = "",
    val branch: String = "",
    val changes: String = "",
    val warn: Boolean = false,
    val files: List<String> = emptyList(),
    val ahead: String? = null,
)

/** 세션 보관: [keep] 남기기 · [remove] 지우기(null이면 막힘 — 이유는 [note], [warn]). worktree 없는 세션은 [worktree]가 없다. */
@Serializable
data class ClosePage(
    val intro: String = "",
    val worktree: WorktreeCard? = null,
    val keep: ChatDo? = null,
    val remove: ChatDo? = null,
    val note: String? = null,
    val warn: Boolean = false,
)

@Serializable
data class RepoItem(val id: Int, val name: String = "", val detail: String = "", val delete: ChatDo? = null)

/** 레포 관리: 안내 · 등록한 레포(빼기) · 추가 폼(form path·name → SDUI 액션 add). */
@Serializable
data class ReposPage(val intro: String = "", val items: List<RepoItem> = emptyList(), val empty: String? = null)

/** 모델·effort: 칩을 고르면 SDUI 액션 options(form model·effort). 고른 값 [model]·[effort]("" = 기본). */
@Serializable
data class OptionsPage(
    val note: String? = null,
    val models: List<Choice> = emptyList(),
    val model: String = "",
    val efforts: List<Choice> = emptyList(),
    val effort: String = "",
)

/** OpenRouter 세션의 모델 줄(→ 모델 고르기) + 시스템 프롬프트 칸(처음 [value]) · [저장] = SDUI 액션 prompt(form system_prompt). */
@Serializable
data class PromptPage(val model: ModelLine = ModelLine(), val value: String = "", val placeholder: String = "", val note: String? = null)

/** 모델 한 줄: 이름 · id·컨텍스트·이미지. [current]면 체크. 누르면 SDUI 액션 pick. */
@Serializable
data class ModelRow(val name: String = "", val detail: String = "", val current: Boolean = false, @SerialName("do") val action: ChatDo? = null)

@Serializable
data class ModelGroup(val title: String = "", val items: List<ModelRow> = emptyList())

/** 모델 고르기: 찾기 칸(처음 [q], form q → SDUI 액션 search) · 묶음(기본·최근 쓴·찾은 것) · 빈 글 · 개수 한도 글 · 안내. */
@Serializable
data class ModelsPage(
    val q: String = "",
    val placeholder: String = "",
    val groups: List<ModelGroup> = emptyList(),
    val empty: String? = null,
    val limit: String? = null,
    val note: String? = null,
)

/** 예약 목록 한 줄: 이름 · 주기·다음 실행(둘째 줄에 에이전트·프롬프트 앞부분). [last]는 마지막 실행 세션 열기(오른쪽 버튼). */
@Serializable
data class ScheduleRow(
    val name: String = "",
    val detail: String = "",
    val paused: Boolean = false,
    val last: ChatDo? = null,
    @SerialName("do") val action: ChatDo? = null,
)

/** 레포 하나의 예약 묶음. 레포를 정한 목록이면 [title]이 없다. */
@Serializable
data class ScheduleGroup(val title: String? = null, val items: List<ScheduleRow> = emptyList())

/** 예약 목록: 안내 · 레포별 묶음. 빈 상태·[+]는 [ChatPage.empty]·[ChatPage.actions]. */
@Serializable
data class SchedulesPage(val intro: String = "", val groups: List<ScheduleGroup> = emptyList())

/** 상세의 정보 줄(주기·다음 실행·에이전트): 앞 아이콘 · 작은 머리 · 값 · 아래 글. */
@Serializable
data class InfoRow(val overline: String = "", val title: String = "", val icon: String = "", val detail: String? = null)

/** 실행 기록 한 줄 → 그 세션. */
@Serializable
data class RunRow(val title: String = "", val detail: String = "", @SerialName("do") val action: ChatDo? = null)

/**
 * 예약 하나: [paused]면 일시정지 카드 글 · 프롬프트 · 정보 줄 · [지금 한 번]([run]) · [일시정지/재개]([pause]) · 실행 기록 · [지우기]([delete]).
 * 동작은 SDUI 액션 run·pause·delete.
 */
@Serializable
data class SchedulePage(
    val paused: String? = null,
    val prompt: String = "",
    val rows: List<InfoRow> = emptyList(),
    val run: ChatDo? = null,
    val pause: ListAction? = null,
    @SerialName("runs_title") val runsTitle: String = "",
    val runs: List<RunRow> = emptyList(),
    @SerialName("runs_empty") val runsEmpty: String? = null,
    val delete: ChatDo? = null,
)

/** 예약 폼의 시각 줄(→ 시트): 머리 · 지금 값 · 분 칩 · 시 칩(N시간마다면 없음 — 오전/오후도 없다). */
@Serializable
data class EditTime(val label: String = "", val value: String = "", val minutes: List<Choice> = emptyList(), val h12s: List<Choice>? = null)

@Serializable
data class EditField(val label: String = "", val placeholder: String = "", val note: String? = null)

/** 미리보기 카드: [error](틀린 cron, [outlined]면 테두리) · [hint](cron이 빔) · 아니면 [title]·[detail]·[warn]. */
@Serializable
data class EditPreview(
    val error: String? = null,
    val outlined: Boolean = false,
    val hint: String? = null,
    val title: String? = null,
    val detail: String? = null,
    val warn: String? = null,
)

/** 모델·노력 줄(→ 시트): 모델 칩([models]) 또는 OpenRouter id 칸([field]) · 노력 칩 · 노력 안내. */
@Serializable
data class EditModel(
    val label: String = "",
    val value: String = "",
    val models: List<Choice>? = null,
    val field: EditField? = null,
    val efforts: List<Choice>? = null,
    @SerialName("effort_note") val effortNote: String? = null,
)

/**
 * 예약 만들기·고치기: [form]은 칸 값(SDUI form과 같은 이름, 요일은 [daysValue]). 칩을 고르면 앱이 form을 실어 다시 받는다
 * (POST /api/cc/page — SDUI 액션 preview). [저장]은 SDUI 액션 save. 칸마다 그 프리셋에서만 온다(매주 → [days] 등).
 */
@Serializable
data class ScheduleEditPage(
    val form: Map<String, String> = emptyMap(),
    @SerialName("days_value") val daysValue: List<String> = emptyList(),
    val repos: List<Choice>? = null,
    @SerialName("prompt_placeholder") val promptPlaceholder: String = "",
    @SerialName("name_placeholder") val namePlaceholder: String = "",
    val kinds: List<Choice> = emptyList(),
    val days: List<Choice>? = null,
    @SerialName("dom_note") val domNote: String? = null,
    @SerialName("every_h") val everyH: List<Choice>? = null,
    @SerialName("every_m") val everyM: List<Choice>? = null,
    val time: EditTime? = null,
    val cron: EditField? = null,
    val preview: EditPreview = EditPreview(),
    val agents: List<Choice>? = null,
    val model: EditModel? = null,
    @SerialName("model_none") val modelNone: String? = null,
    val save: String = "저장",
)

/** 답을 기다리는 tf 티켓 줄(보고·결정): 작은 머리(종류 · 번호) · 제목 → tf 티켓 화면. */
@Serializable
data class TicketWaitRow(val overline: String = "", val title: String = "", @SerialName("do") val action: ChatDo? = null)

/** 이 대화의 tf 지시: 답을 기다려요 · 맡긴 지시([taken]은 옛 서버만 채운다 — 이어 받은 티켓도 맡긴 지시에, LEADER-797). 카드는 대화 줄 tf_ticket과 같은 값(key는 없다). */
@Serializable
data class TicketsPage(
    val waiting: List<TicketWaitRow> = emptyList(),
    val sent: List<TicketCard> = emptyList(),
    val taken: List<TicketCard> = emptyList(),
)

/** 티켓 카드(서버 tf_ticket_item): 윗줄 · 제목 · 상태 점과 지금 담당 · 누르면 tf 티켓. */
@Serializable
data class TicketCard(
    val head: String = "",
    val title: String = "",
    val state: StateDot? = null,
    val owner: String? = null,
    @SerialName("do") val action: ChatDo? = null,
)

/**
 * 그리핀 알파의 작은 화면 하나(DV-804, 서버 cc_view.PAGES — GET /api/cc/page). route마다 한 칸만 온다:
 * admin.cc/rename → [rename] · admin.cc/close → [close] · admin.cc/repos → [repos] · admin.cc/menu → [menu] ·
 * admin.cc/options → [options](OpenRouter 세션은 [prompt]) · admin.cc/models → [models] ·
 * admin.cc/schedules → [schedules] · admin.cc/schedule → [schedule](지운 예약이면 [empty]) · admin.cc/schedule/edit → [scheduleEdit] ·
 * admin.cc/session/tickets → [tickets](맡긴 지시가 없으면 [empty]).
 * [actions]는 상단 바 버튼, [subtitle]은 제목 아래 줄. 동작(op)은 그 route의 SDUI 액션을 그대로 부른다.
 */
@Serializable
data class ChatPage(
    val v: Int = 1,
    val off: Boolean = false,
    val title: String = "",
    val subtitle: String? = null,
    val actions: List<ListAction> = emptyList(),
    val empty: ListEmpty? = null,
    val schedules: SchedulesPage? = null,
    val schedule: SchedulePage? = null,
    @SerialName("schedule_edit") val scheduleEdit: ScheduleEditPage? = null,
    val rename: RenamePage? = null,
    val close: ClosePage? = null,
    val repos: ReposPage? = null,
    val menu: List<SheetItem>? = null,
    val options: OptionsPage? = null,
    val prompt: PromptPage? = null,
    val models: ModelsPage? = null,
    val tickets: TicketsPage? = null,
    val topics: List<String> = emptyList(),
)

/** 대화 화면 하나. [off]면 세션 엔진이 꺼져 있고 보여 줄 마지막 대화도 없다. */
@Serializable
data class ChatView(
    val v: Int = 1,
    val id: Int,
    val off: Boolean = false,
    val title: String = "",
    val subtitle: String? = null,
    val status: StateDot = StateDot(),
    val closed: Boolean = false,
    val offline: Boolean = false,
    val reconnecting: String? = null,
    val stoppable: Boolean = false,
    val chips: List<Chip> = emptyList(),
    /** 내 말풍선을 누르면 [✎ 수정](LEADER-1228·UX-374 안 C)이 뜨는 세션(그리핀·되감는 에이전트·열린 세션). 옛 서버는 false. */
    val edit: Boolean = false,
    /** [✎ 수정] 왼쪽에 [⑂ 여기서 갈라 내기](AR-67 단계 ④, DV-14883)도 뜨는 롤플레이 세션. 옛 서버는 false. */
    val branch: Boolean = false,
    val more: Boolean = false,
    val pages: Int = 1,
    /** 받은 마지막 이벤트 번호. 다음에 since로 물으면 서버가 바뀐 줄만 준다(DV-782). 옛 서버는 0. */
    val seq: Int = 0,
    /** since로 물어 바뀐 줄만 받았다 — 나머지 줄은 [ChatItem.same]. */
    val delta: Boolean = false,
    val items: List<ChatItem> = emptyList(),
    val live: LiveTurn? = null,
    val asks: List<AskCard> = emptyList(),
    val waiting: Waiting? = null,
    val band: Band? = null,
    val pin: String? = null,
    /**
     * 다음 내 말 앞에 시간 구분선을 넣을지 서버가 견주는 앞 이벤트 시각(epoch 초, 없으면 null — 첫 말에는 구분선).
     * 보내자마자 띄우는 말풍선 위에 같은 구분선을 미리 그려, 서버 줄이 와도 내 말이 밀리지 않게 한다(LEADER-780).
     */
    @SerialName("last_at") val lastAt: Double? = null,
    val empty: Greeting? = null,
    val composer: ComposerSpec = ComposerSpec(),
    val menu: List<SheetItem> = emptyList(),
    val refresh: Int? = null,
    val topics: List<String> = emptyList(),
    /** 앱 바 제목 앞 문양 이름(소속 플러그인 — 노바면 "nova", LEADER-889). 모르는 이름·없으면 그리지 않는다. */
    val glyph: String? = null,
    /**
     * 이 세션 전용 노바 대상(예: 롤플레이 세션 `"rp:338"`, UX-366). 있으면 앱 바 [⋮] 왼쪽에 노바 버튼을 그리고,
     * 누르면 그 대상의 새 노바 대화를 연다. 서버가 정해 주니 다른 레포에 노바를 붙여도 앱 배포가 필요 없다. 없으면 버튼 없음.
     */
    val nova: String? = null,
) {
    /**
     * 바뀐 것만 받은 데이터를 [old]의 줄로 채운 온전한 데이터(LEADER-724 1). 순서는 받은 것 그대로 — 빠진 줄은 앱에서도 빠진다.
     * 전체를 받았으면 그대로. [old]에 없는 key가 [ChatItem.same]으로 오면 맞출 수 없어 null(전체를 다시 받는다).
     */
    fun mergedInto(old: ChatView?): ChatView? {
        if (!delta) return this
        val mine = old?.items.orEmpty().associateBy { it.key }
        val items = items.map { if (it.same) mine[it.key] ?: return null else it }
        return copy(delta = false, items = items)
    }

    /** 다시 물을 때 since와 함께 보낼, 가진 줄의 지문(뒤에서 [HAVE_MAX]개 — 서버가 다시 보내는 줄은 마지막 턴이라 뒤쪽이면 된다). */
    fun have(): List<String> = items.mapNotNull { it.h }.takeLast(HAVE_MAX)

    /** 동작 응답의 바뀐 상태([ChatHead])로 대화 줄 밖의 칸을 바꾼 것(DV-1080). 대화 줄·띠·seq는 그대로다. */
    fun withHead(h: ChatHead): ChatView = copy(
        title = h.title, subtitle = h.subtitle, status = h.status, closed = h.closed, stoppable = h.stoppable, live = h.live, asks = h.asks,
        waiting = h.waiting, composer = h.composer, menu = h.menu, refresh = h.refresh, glyph = h.glyph ?: glyph, nova = h.nova,
    )
}

/**
 * 동작 뒤 바뀐 상태(서버 cc_view.head, DV-1080 — LEADER-799 4단계): 대화 화면 데이터 중 대화 줄 밖의 칸.
 * 멈추기·질문 답·칩 같은 동작의 응답에 실려 와, 앱이 화면 전체를 다시 받지 않고 이것으로 맞춘다.
 */
@Serializable
data class ChatHead(
    val title: String = "",
    val subtitle: String? = null,
    val status: StateDot = StateDot(),
    val closed: Boolean = false,
    val stoppable: Boolean = false,
    val live: LiveTurn? = null,
    val asks: List<AskCard> = emptyList(),
    val waiting: Waiting? = null,
    val composer: ComposerSpec = ComposerSpec(),
    val menu: List<SheetItem> = emptyList(),
    val refresh: Int? = null,
    val glyph: String? = null,
    /** [ChatView.nova]와 같다 — 보관하면 서버가 빼서 버튼이 사라진다. */
    val nova: String? = null,
)

@Serializable
data class Undo(val label: String = "되돌리기", @SerialName("do") val action: ChatDo? = null)

@Serializable
data class StagedFile(@SerialName("file_id") val fileId: String, val name: String = "")

/**
 * 동작 결과: 알림([toast], [undo]면 되돌리기 버튼) · [back](목록으로) · [open](열 화면 — 보관함 [다시 시작]) · [file](맡긴 파일) · [text](거둔 대기 글) ·
 * [session](바뀐 세션 요약 — 제목 바꾸기, DV-957: 엔진이 다듬은 제목으로 먼저 바꾼 제목을 맞춘다) ·
 * [state](바뀐 상태 — 멈추기·질문 답·칩 등, DV-1080. 없으면 옛 서버거나 동작 뒤 엔진에 못 닿음 — 앱은 데이터를 다시 받는다).
 */
@Serializable
data class OpResult(
    val toast: String? = null,
    val undo: Undo? = null,
    val back: Boolean = false,
    val open: ChatDo? = null,
    val file: StagedFile? = null,
    val text: String? = null,
    val session: GriffinSummary? = null,
    val state: ChatHead? = null,
)

@Serializable
internal data class OpRequest(val args: JsonObject)

/*
 * 그리핀 알파의 목록 데이터(LEADER-724 4 — 넓은 화면 두 칸을 위해 목록도 네이티브로). 서버 `cc_view.home`·`cc_view.sessions`가 준다.
 */

/** 목록 상단 바 입구·빈 목록 버튼·떠 있는 [+ 새 세션] 하나. */
@Serializable
data class ListAction(val icon: String = "", val label: String = "", @SerialName("do") val action: ChatDo? = null)

@Serializable
data class ListEmpty(val title: String = "", val icon: String = "", val button: ListAction? = null)

/** 홈 최근 대화 탭 끝 [더 보기](LEADER-1474): 더 받을 쪽수 [pages](지금 + 1)와 버튼 글. 남은 오래된 열린 세션이 없으면 오지 않는다. */
@Serializable
data class ListMore(val pages: String = "", val label: String = "")

/** 레포 한 줄. [active]면 열린 세션이 있다(아이콘 색). [menu]는 줄 [⋮] 시트(목록에서 빼기 — op는 SDUI 액션 admin.cc/repos, LEADER-791). */
@Serializable
data class RepoRow(
    val id: Int,
    val name: String = "",
    val detail: String = "",
    val active: Boolean = false,
    val running: Int = 0,
    val asking: Int = 0,
    val menu: List<SheetItem> = emptyList(),
    @SerialName("do") val action: ChatDo? = null,
)

/**
 * 세션 한 줄. [state]: running · unread · done · error(SDUI 목록 표시와 같은 넷). [filter]는 거르기 칸이 찾는 글.
 * [swipe]가 있으면 줄을 왼쪽으로 밀어(데스크톱은 우클릭 메뉴) 그 동작을 한다 — 어느 줄이 밀리는지는 서버가 정한다(DV-877).
 * [asks]는 홈 최근 대화 줄의 열린 질문 수("질문 N" 알약 — 레포 안 세션 목록은 늘 0, LEADER-776).
 */
@Serializable
data class SessionRow(
    val id: Int,
    val title: String = "",
    val detail: String = "",
    val state: String = "done",
    val filter: String = "",
    val menu: List<SheetItem> = emptyList(),
    val swipe: ListAction? = null,
    val asks: Int = 0,
    @SerialName("do") val action: ChatDo? = null,
    /** 보관함 줄의 세션 요약(DV-928) — [다시 시작]을 누르면 응답 전에 저장소 열린 목록에 얹는다. */
    val summary: GriffinSummary? = null,
)

/**
 * 목록 화면 하나 — 레포 목록(홈)이면 [repos]와 최근 대화 탭 줄 [sessions]·그 빈 안내 [recentEmpty](LEADER-776),
 * 세션 목록·보관함이면 [sessions]. [intro]는 목록 위 안내 글(보관함).
 * [hits]는 찾기(q)로 대화에서 맞은 글 조각(세션 번호 → 조각).
 * [menu]는 레포 목록 상단 바 [⋮] 시트의 카드(카드마다 줄 — LEADER-755). 세션 목록은 상단 바 입구가 [actions]다.
 * [fab]은 레포 탭(홈)·세션 목록의 떠 있는 버튼, [recentFab]은 홈 최근 대화 탭의 [+ 새 대화](LEADER-791).
 */
@Serializable
data class ChatList(
    val v: Int = 1,
    val off: Boolean = false,
    val title: String = "",
    val subtitle: String? = null,
    val intro: String? = null,
    val repos: List<RepoRow> = emptyList(),
    val sessions: List<SessionRow> = emptyList(),
    val empty: ListEmpty? = null,
    @SerialName("recent_empty") val recentEmpty: ListEmpty? = null,
    /** 최근 대화 탭 끝 [더 보기] — 7일보다 오래된 열린 세션이 더 남았을 때만(LEADER-1474). */
    @SerialName("recent_more") val recentMore: ListMore? = null,
    val note: String? = null,
    val actions: List<ListAction> = emptyList(),
    val menu: List<List<SheetItem>> = emptyList(),
    val fab: ListAction? = null,
    @SerialName("recent_fab") val recentFab: ListAction? = null,
    val q: String? = null,
    val hits: Map<String, String> = emptyMap(),
    val refresh: Int? = null,
    val topics: List<String> = emptyList(),
    /**
     * 이 목록 전용 노바 대상(예: 롤플레이 홈 `"rp"`, UX-375). 있으면 앱 바 [actions] 아이콘들 앞에 노바 버튼을 그리고,
     * 누르면 그 대상의 새 노바 대화를 연다([ChatView.nova]와 같은 꼴). 없으면 버튼 없음.
     */
    val nova: String? = null,
)

/**
 * 그리핀 대화 데이터 창구. 실시간 갱신 주제는 SDUI와 같은 웹소켓 ui 알림([com.stellaforge.moonlet.core.ui.ServerUiRepository.invalidations])을 쓴다.
 * 대화 받기·동작·보내기·맡기기·세션 목록은 공통 채팅 계약([ChatBackend], #584) 그대로라 이 창구가 그리핀의 채팅 adapter다.
 * 목록 [list](LEADER-724 4): params가 비면 레포 목록, r(레포)·b(backend)면 그 세션 목록, archive=1이면 보관함(DV-804).
 * 그 밖(새 세션·레포·브랜치)은 그리핀 것.
 */
interface ChatRepository : ChatBackend {
    override val space: ChatSpace get() = ChatSpace.GRIFFIN

    /** 새 세션 화면(DV-804): r·b·m·p·tf·title — SDUI admin.cc/new와 같은 params. */
    suspend fun newSession(params: Map<String, String>): ChatNew = ChatNew(off = true)

    /** 작은 화면(DV-804): 제목 바꾸기·세션 보관·레포 관리·세션 메뉴 — SDUI와 같은 route·params. */
    suspend fun page(route: String, params: Map<String, String>): ChatPage = ChatPage(off = true)

    /** 지금 칸 값으로 다시 그린 작은 화면(예약 폼의 칩 — SDUI 액션 preview와 같다). */
    suspend fun pageWith(route: String, params: Map<String, String>, form: JsonObject, args: JsonObject): ChatPage = page(route, params)

    /** 그리핀 도메인 데이터(DV-924). null = 이 길이 없는 서버 — 새 세션 화면은 옛 길([newSession])로 그린다. */
    suspend fun state(): GriffinState? = null

    /** 열린 세션 요약을 [open]개까지 받는 [state](0 = 서버 기본 200 — 홈 최근 대화 [더 보기]가 그 너머를 받을 때 키운다, LEADER-1474). */
    suspend fun state(open: Int): GriffinState? = state()

    /** 새 세션 브랜치 칩 재료(DV-924). */
    suspend fun repoGit(rid: String): RepoGit = RepoGit()

    /** 세션 열기(DV-924) — 연 세션 번호. */
    suspend fun start(request: StartRequest): Int = throw ApiException(404, "세션을 열 수 없어요")

    /** 레포 폴더를 그 브랜치로(DV-924) — 알림 글. */
    suspend fun switchBranch(rid: String, branch: String): String? = throw ApiException(404, "브랜치를 바꾸지 못했어요")

    /** 레포 등록(DV-957). 거절이면 서버 이유로 [ApiException]. */
    suspend fun addRepo(path: String, name: String): AddedRepo = throw ApiException(404, "레포를 추가하지 못했어요")

    /** 레포를 그리핀 목록에서 뺀다(DV-957 — 폴더는 그대로). */
    suspend fun deleteRepo(rid: Int): Unit = throw ApiException(404, "레포를 빼지 못했어요")

    /** 대화 [sid]가 사는 메뉴 키(DV-5907). 모르면(이 길이 없는 서버·권한 없음·엔진 꺼짐) null — 부르는 쪽은 그리핀 메뉴로 연다. */
    suspend fun home(sid: Int): String? = null
}

class ChatApi(private val api: MoonletApi) : ChatRepository {
    override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = api.griffinSession(sid, pages, since)

    override suspend fun view(sid: Int, pages: Int, since: Int?, have: List<String>): ChatView = api.griffinSession(sid, pages, since, have)

    override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = api.griffinOp(sid, name, OpRequest(args))

    // v: 이 앱이 아는 목록 모양 — 2부터 레포 목록 상단 바가 [⋮] 시트·[+ 레포 추가](서버 HOME_MENU_VERSION, LEADER-755),
    // 3부터 홈이 [최근 대화 | 레포] 두 탭(서버 HOME_RECENT_VERSION — '답을 기다려요' 대신 최근 대화 줄, LEADER-776),
    // 4부터 최근 대화 [+ 새 대화]·레포 줄 [⋮]·[⋮] 시트에 '레포 관리' 없음(서버 HOME_REPO_SHEET_VERSION, LEADER-791),
    // 5부터 최근 대화 탭이 pages만큼 오래된 열린 세션을 이어 받고 끝에 [더 보기](recent_more)(서버 HOME_MORE_VERSION, LEADER-1474)
    override suspend fun list(params: Map<String, String>, q: String): ChatList =
        api.griffinList(params.filterKeys { it in LIST_PARAMS } + (if (q.isBlank()) emptyMap() else mapOf("q" to q)) +
            ("v" to LIST_VERSION))

    // v: 2부터 레포 칩 대신 레포 줄 → 시트, r이 없으면 최근에 일한 레포(서버 NEW_REPO_LINE_VERSION, LEADER-791)
    override suspend fun newSession(params: Map<String, String>): ChatNew =
        api.griffinNew(params.filterKeys { it in NEW_PARAMS } + ("v" to NEW_VERSION))

    override suspend fun page(route: String, params: Map<String, String>): ChatPage = api.griffinPage(mapOf("route" to route) + params)

    override suspend fun pageWith(route: String, params: Map<String, String>, form: JsonObject, args: JsonObject): ChatPage =
        api.griffinPageForm(PageFormRequest(route, params, form, args))

    // 이 길이 없는 서버(404)면 null — 새 세션 화면이 옛 길로 그린다
    override suspend fun state(): GriffinState? = state(0)

    override suspend fun state(open: Int): GriffinState? = try {
        api.griffinState(open)
    } catch (e: ApiException) {
        if (e.status == 404) null else throw e
    }

    override suspend fun repoGit(rid: String): RepoGit = api.griffinRepoGit(rid)

    override suspend fun start(request: StartRequest): Int = api.griffinStart(request).session.id

    override suspend fun switchBranch(rid: String, branch: String): String? = api.griffinSwitch(rid, SwitchRequest(branch)).toast

    override suspend fun addRepo(path: String, name: String): AddedRepo = api.griffinAddRepo(RepoRequest(path, name))

    override suspend fun deleteRepo(rid: Int) = api.griffinDeleteRepo(rid)

    override suspend fun home(sid: Int): String? = try {
        api.griffinHome(sid).menu?.takeIf { it.isNotBlank() }
    } catch (e: ApiException) {
        null
    }
}

@Serializable
internal data class PageFormRequest(val route: String, val params: Map<String, String>, val form: JsonObject, val args: JsonObject)

/** 새 세션 화면이 서버에 넘기는 params(SDUI admin.cc/new와 같다) + 그리핀 메뉴 밖에서 연 화면의 소속(scope·target, #571 · 롤플레이 list). */
private val NEW_PARAMS = setOf("r", "b", "m", "p", "tf", "title", "scope", "target", "list")

/**
 * 목록·보관함이 서버에 넘기는 params: 거르기(r·b·archive) + 소속(tf 모듈 대화 목록이면 scope=tf_module·target=모듈, #571 3단계 · 롤플레이 list=roleplay)
 * + 홈 최근 대화 탭의 받은 쪽수(pages, LEADER-1474).
 */
private val LIST_PARAMS = setOf("r", "b", "archive", "scope", "target", "list", "pages")

private const val LIST_VERSION = "5"

private const val NEW_VERSION = "2"
