package com.stellaforge.moonlet.ui.chat

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.sdui.SEARCH_ANIM_MS
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import com.stellaforge.moonlet.ui.common.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.Attach
import com.stellaforge.moonlet.core.chat.ChatAgent
import com.stellaforge.moonlet.core.chat.ChatCache
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.Choice
import com.stellaforge.moonlet.core.chat.ComposerSpec
import com.stellaforge.moonlet.core.chat.ComposerTool
import com.stellaforge.moonlet.core.chat.Greeting
import com.stellaforge.moonlet.core.chat.ModelLine
import com.stellaforge.moonlet.core.chat.NeedRepo
import com.stellaforge.moonlet.core.chat.RepoChoice
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.RepoLine
import com.stellaforge.moonlet.core.chat.SessionRow
import com.stellaforge.moonlet.core.chat.SheetItem
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.core.griffin.GriffinSummary
import com.stellaforge.moonlet.core.griffin.NewPicks
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenEdge
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.BottomFade
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.SectionHeader
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.components.glyphNamed
import com.stellaforge.moonlet.ui.griffin.GRIFFIN_REPOS_ROUTE
import com.stellaforge.moonlet.ui.griffin.LocalReposAction
import com.stellaforge.moonlet.ui.griffin.RepoAddSheet
import com.stellaforge.moonlet.ui.griffin.RepoLineCard
import com.stellaforge.moonlet.ui.griffin.RepoPickSheet
import com.stellaforge.moonlet.ui.griffin.listState
import com.stellaforge.moonlet.ui.griffin.opensRepoAdd
import com.stellaforge.moonlet.ui.sdui.ChatComposer
import com.stellaforge.moonlet.ui.sdui.PickedImage
import com.stellaforge.moonlet.ui.sdui.SCREEN_ENTER_MS
import com.stellaforge.moonlet.ui.sdui.SkeletonBody
import com.stellaforge.moonlet.ui.sdui.ToolChip
import com.stellaforge.moonlet.ui.sdui.composerBottom
import com.stellaforge.moonlet.ui.sdui.dismissComposerOnTap
import com.stellaforge.moonlet.ui.sdui.enterSends
import com.stellaforge.moonlet.ui.sdui.keepLinksWhole
import com.stellaforge.moonlet.ui.sdui.rememberPlusTiles
import com.stellaforge.moonlet.ui.sdui.str
import com.stellaforge.moonlet.ui.sdui.type
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.ReadingText
import com.stellaforge.moonlet.ui.theme.Space
import kotlin.math.roundToInt
import kotlin.random.Random
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 이 화면이 그리는 route(DV-804). 옛 앱·기존 그리핀은 같은 route를 SDUI로 받는다. */
internal const val CHAT_NEW_ROUTE = "admin.cc/new"

/** 모델 고르기 작은 화면(OpenCode·OpenRouter). 새 세션에서 열면 params r — 고른 모델은 그 새 세션 화면이 받는다(DV-924). */
internal const val CHAT_MODELS_ROUTE = "admin.cc/models"

/** SDUI 액션 하나를 부르고 돌아온 명령을 준다: (동작 이름, 인자, form). */
internal typealias NewAction = suspend (String, JsonObject, Map<String, JsonElement>) -> List<JsonObject>

/** 새 세션 화면을 그리는 길(DV-924): 앱 상태 · 옛 길(서버 화면 데이터). */
private enum class NewMode { App, Legacy }

private const val NEW_TITLE = "새 세션"

/** 붙일 수 있는 파일 수 · 큰 파일을 나눠 올리는 조각(서버 ui/screens/cc.py MAX_FILES·CHUNK_BYTES와 같다 — 서버가 다시 본다). */
private const val MAX_FILES = 20
private const val CHUNK_BYTES = 8 * 1024 * 1024

/**
 * 네이티브 새 세션 화면 하나의 상태(DV-804). 그리는 길이 둘이다:
 * - **앱 상태**(DV-922 1단계, DV-924): 레포·에이전트는 메모리 저장소 [store](`GET /api/cc/state`), 고른 레포·에이전트·모델·노력·worktree는
 *   이 상태가 든다. 화면 데이터([data])는 그것으로 앱이 만든다 — 고르면 서버에 묻지 않고 바로 바뀐다. 브랜치 칩만 git이라 따로 받고([git]),
 *   보내기는 고른 값을 실어 `POST /api/cc/sessions`. 저장소가 차 있으면 첫 프레임부터 그린다.
 * - **옛 길**: 레포 없는 새 대화(b = openrouter)와 이 길이 없는 서버. 데이터는 서버 cc_view.new_view, 동작은 SDUI 액션(route admin.cc/new) —
 *   [action]이 부르고, 돌아온 명령 중 reload는 여기서 다시 받고 나머지(back·navigate·toast)는 [run](화면 스택)이 실행한다.
 * 예약으로·파일 맡기기·strict는 두 길 모두 SDUI 액션이다. 쓰던 글·붙인 파일·고른 칩은 화면 스택의 그 화면에 붙어 있어 다른 화면에 갔다 와도 남는다.
 */
@Stable
internal class ChatNewState(
    private val repo: ChatRepository,
    params: Map<String, String>,
    private val scope: CoroutineScope,
    private val action: NewAction,
    private val run: (List<JsonObject>) -> Unit,
    private val onError: (ApiException) -> Unit = {},
    private val store: GriffinData = GriffinData(repo),
    /** 이미 누른 서버 동작(세션 열기·칩 동작·브랜치 바꾸기)의 수명(메뉴 스택) — 화면이 빠져도 응답까지 둔다. 조회·파일 맡기기는 [scope](화면 수명), #582. */
    private val work: CoroutineScope = scope,
    /** 쓰던 글을 둘 기기 기억(LEADER-972). null이면 화면 스택에만(시험·로그인 전). */
    private val cache: ChatCache.Handle? = null,
) {
    /**
     * 이 화면의 params(SDUI admin.cc/new와 같다 — 동작도 이 params로 부른다). 레포 줄(LEADER-791)에서 레포를 고르면 r이 바뀌고,
     * r 없이 열었으면(최근 대화 [+ 새 대화]) 처음 받은 레포(서버가 고른 최근 레포)로 r을 붙인다 — draft·칩 동작이 그 레포를 안다.
     */
    var params by mutableStateOf(params)
        private set

    /** 무엇으로 그리나(정하기 전 null). */
    private var mode by mutableStateOf<NewMode?>(null)

    /** 옛 길로 받은 화면 데이터. */
    private var legacy by mutableStateOf<ChatNew?>(null)

    /** 앱 상태로 그릴 때 저장소의 값(저장소가 바뀌면 [run]이 맞춘다). */
    private var shared by mutableStateOf(store.state.value)

    /** 앱 상태로 만든 화면 데이터 — 고른 것·저장소·git이 바뀌면 다시 만든다. */
    private val built by derivedStateOf { shared?.let(::build) }

    val data: ChatNew? get() = if (mode == NewMode.App) built else legacy

    /** 앱 상태: 고른 모델·노력(""= 기본)·새 worktree에서 시작. 에이전트를 바꾸면 처음으로(서버 draft와 같다). */
    var model by mutableStateOf("")
        private set
    var effort by mutableStateOf("")
        private set
    var worktree by mutableStateOf(false)
        private set

    /** 앱 상태: 고른 레포의 브랜치 칩 재료. [gitWaiting]이면 아직 안 옴 — 칩은 "브랜치"(새 worktree면 "새 worktree")로 흐리게(UX-173). */
    var git by mutableStateOf<RepoGit?>(null)
        private set
    var gitWaiting by mutableStateOf(false)
        private set
    private var gitFor: String? = null
    private var gitSeq = 0
    private var gitBusy = false

    var error by mutableStateOf<String?>(null)
        private set
    var loading by mutableStateOf(false)
        private set

    /** 기기 기억에서 이 화면 글을 찾는 이름 — 소속(tf 모듈 대화 등)마다 따로, 그리핀 메뉴는 "". */
    private val draftKey = params.filterKeys { it in SCOPE_PARAMS }.entries.sortedBy { it.key }.joinToString("-") { it.value }

    private var typed by mutableStateOf(cache?.newDraft(draftKey).orEmpty().let { TextFieldValue(it, TextRange(it.length)) })

    /**
     * 입력창 글. 처음 받을 때 서버가 채울 글(value)을 한 번 넣는다 — 그 뒤 다시 받아도 쓰던 글 그대로.
     * 글이 바뀌면 기기에 둔다 — 화면을 나가거나 앱을 껐다 켜도 이어 쓰게(LEADER-972). 보내서 비우면 지운다.
     */
    var text: TextFieldValue
        get() = typed
        set(value) {
            val changed = value.text != typed.text
            typed = value
            if (changed) cache?.putNewDraft(draftKey, value.text)
        }
    private var filled = false

    init {
        // 앱을 켜고 처음 연 화면이면 디스크의 글을 화면 밖에서 읽어 채운다 — 그새 사람이 쓰거나 링크가 채운 글은 두고
        if (cache != null && cache.newDraft(draftKey) == null) scope.launch {
            val d = cache.loadNewDraft(draftKey)
            if (d.isNotEmpty() && typed.text.isEmpty()) typed = TextFieldValue(d, TextRange(d.length))
        }
    }

    /** 입력창에 붙인 파일 — 맡기는 곳만 이 화면의 SDUI upload 액션(대화 화면과 같은 공통 첨부 상태, #584). */
    private val attachments = ChatAttachments(
        scope,
        upload = { file ->
            action("upload", JsonObject(emptyMap()), mapOf("files" to JsonArray(listOf(file))))
                .firstOrNull { it.type == "attached" }
                ?.let { a -> buildJsonObject { put("file_id", JsonPrimitive(a.str("file_id").orEmpty())); put("name", JsonPrimitive(a.str("name").orEmpty())) } }
        },
        onFail = { name, e ->
            onError(e)
            _toasts.send("$name: ${e.message}")
        },
    )

    val files get() = attachments.files

    /** 사람이 고른 에이전트·레포(아직 안 골랐으면 null — 데이터의 것). draft가 있는 화면은 서버가 기억하니 다시 받으면 비운다. */
    var agent by mutableStateOf<String?>(null)
        private set
    var repoPick by mutableStateOf<String?>(null)

    var sending by mutableStateOf(false)
        private set

    /** 누른 동작의 이름+인자 → 응답을 기다리는 중(같은 칩을 또 눌러도 한 번만). */
    val busy = mutableStateMapOf<String, Boolean>()

    private val _toasts = Channel<String>(Channel.BUFFERED)
    val toasts: Flow<String> = _toasts.receiveAsFlow()

    /**
     * 고른 레포(LEADER-798, UX-172) — 앱 쪽 상태다. 카드·시트 체크·보내기(start r·form repo)·목록에 미리 얹는 줄이 모두 이것을 읽고,
     * 서버 응답은 이것을 맞추기만 한다(고른 r로 받은 응답일 때만). 레포 줄이 없는 화면(레포 없는 대화·옛 서버)은 null.
     */
    var chosen by mutableStateOf<RepoChoice?>(null)
        private set
    private var pickSeq = 0

    /** 고른 레포의 화면을 기다리는 중 — 앱 바 로딩 원 · 칩(예전 레포 값) 흐림. 입력창·보내기는 막지 않는다. */
    var waiting by mutableStateOf(false)
        private set

    val shownAgent get() = agent ?: data?.agent
    val shownRepo get() = chosen?.id ?: repoPick ?: data?.repo

    /** 카드·시트가 그릴 레포 줄: 지금·고를 수 있는 레포는 서버 것, 고른 것은 [chosen]. */
    val shownLine get() = data?.repoLine?.let { l -> chosen?.let { p -> l.copy(id = p.id, name = p.name, path = p.path) } ?: l }

    /**
     * params로 받는다. 받는 사이 params가 바뀌었으면(레포를 또 고름) 늦게 온 이 응답은 버리고 false —
     * 엔진 알림으로 도는 받기(예전 r)가 고른 뒤에 끝나도 예전 레포로 되돌아가지 않는다(DV-922에서 본 것).
     */
    private suspend fun fetch(): Boolean {
        val asked = params
        val got = repo.newSession(asked)
        if (params != asked) return false
        legacy = got
        error = null
        waiting = false
        chosen = got.repoLine?.let { RepoChoice(it.id, it.name, it.path) }
        got.repoLine?.let { line -> if ("r" !in params && "b" !in params) params = params + ("r" to line.id) }
        if (got.draft) agent = null
        if (!filled && !got.off) {
            filled = true
            val v = got.composer.value
            if (v.isNotEmpty() && text.text.isEmpty()) text = TextFieldValue(v, TextRange(v.length))
        }
        return true
    }

    init {
        shared?.takeIf { !chat(it) && !scoped }?.let(::enterApp)
    }

    /** 레포 없는 새 대화(b가 레포에서 돌지 않는 에이전트)는 옛 길로 — 모델 줄·기본 모델이 엔진 모델 목록에서 온다. */
    private fun chat(st: GriffinState) = params["b"]?.let { b -> st.backends.none { it.name == b && it.pick == "repo" } } ?: false

    /**
     * 그리핀 메뉴 밖에서 연 새 대화([SCOPE_PARAMS] — tf 모듈 대화, #571 3단계). 화면은 서버 데이터(그 소속 플러그인이 칸을 채움)로 그리고,
     * 보내기는 소속을 실어 `POST /api/cc/sessions`. 그리핀 저장소(레포·에이전트·열린 세션)는 읽지도 얹지도 않는다 — 그리핀 목록에 섞이지 않게.
     */
    private val scoped get() = params.keys.any { it in SCOPE_PARAMS }

    /** 앱 상태로 그리기 시작: 레포는 params r(없으면 최근에 일한 레포), 입력창 글은 p(링크 + 빈칸, LEADER-664). */
    private fun enterApp(st: GriffinState) {
        shared = st
        if (mode == NewMode.App) return
        mode = NewMode.App
        error = null
        val first = st.repos.firstOrNull { it.id == params["r"] } ?: st.repos.firstOrNull()
        first?.let { r ->
            chosen = r
            params = params + ("r" to r.id)
            restorePicks(r.id, st)
        }
        if (!filled) {
            filled = true
            val v = params["p"]?.let { "$it " }.orEmpty()
            if (v.isNotEmpty() && text.text.isEmpty()) text = TextFieldValue(v, TextRange(v.length))
        }
        refreshGit()
    }

    /**
     * 고른 레포의 브랜치 칩 재료를 받는다. 레포가 바뀌었으면 예전 칩 글을 지우고 기다림 표시로(예전 레포의 브랜치가 새 레포 것처럼 보이지 않게),
     * 같은 레포면 지금 칩을 둔 채 조용히 바꾼다. 늦게 온 예전 응답은 버린다. 못 받거나 git이 아니면 칩을 뺀다 — 알림은 없다(브랜치는 안 골라도 보낸다).
     */
    private fun refreshGit() {
        val rid = chosen?.id ?: return
        if (rid == gitFor && gitBusy) return
        val seq = ++gitSeq
        if (rid != gitFor) {
            gitFor = rid
            git = null
            gitWaiting = true
        }
        gitBusy = true
        scope.launch {
            val got = try {
                repo.repoGit(rid)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                RepoGit()
            } finally {
                if (seq == gitSeq) gitBusy = false
            }
            if (seq != gitSeq) return@launch
            git = got
            gitWaiting = false
            store.keepGit(rid, got)
        }
    }

    suspend fun load(quiet: Boolean = true) {
        if (!quiet) loading = true
        try {
            if (mode == NewMode.Legacy || scoped) {
                mode = NewMode.Legacy
                if (fetch()) autoSend()
            } else {
                if (mode == NewMode.App) refreshGit() // 저장소를 다시 받는 동안 브랜치 칩도 함께
                val st = store.refresh()
                if (st == null || (mode == null && chat(st))) {
                    mode = NewMode.Legacy
                    fetch()
                } else {
                    enterApp(st)
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            onError(e)
            if (data == null) error = e.message
        } finally {
            if (!quiet) loading = false
        }
    }

    /**
     * 화면이 보이는 동안: 처음 받는다(저장소가 차 있으면 이미 그린 채 조용히). 다른 화면에서 돌아와도 다시 받는다.
     * 앱 상태면 저장소가 바뀔 때(홈이 받는 등) 그 값으로 다시 그린다. 그리핀 알림(admin.cc)에는 다시 받지 않는다 — 옛 길만 화면 주제 알림에 다시 받는다.
     */
    suspend fun run(invalidations: Flow<Set<String>>) = coroutineScope {
        launch { store.state.collect { st -> if (st != null && mode == NewMode.App) shared = st } }
        load(quiet = data != null)
        if (mode == NewMode.Legacy) invalidations.collect { topics ->
            if (ServerUiRepository.ALL_TOPICS in topics || data?.topics.orEmpty().any { it in topics }) load()
        }
    }

    /** 앱 상태로 만든 화면 데이터 — 옛 길 cc_view.new_view(v=2)와 같은 글·같은 갈래(엔진 꺼짐 · 레포 없음 · 레포 줄·에이전트 칩·입력창). */
    private fun build(st: GriffinState): ChatNew {
        if (st.off) return ChatNew(off = true, title = NEW_TITLE)
        if (st.repos.isEmpty()) return ChatNew(title = NEW_TITLE, needRepo = NeedRepo("먼저 세션을 열 레포를 등록해 주세요", "레포 추가",
            ChatDo(route = GRIFFIN_REPOS_ROUTE, params = mapOf("add" to "1"))))
        val r = chosen ?: st.repos.first()
        val inRepo = st.backends.filter { it.pick == "repo" }
        val ag = shownAgentIn(inRepo)
        val b = inRepo.firstOrNull { it.name == ag }
        val tf = params["tf"]
        val rid = JsonPrimitive(r.id.toIntOrNull() ?: 0)
        return ChatNew(
            title = NEW_TITLE,
            repoLine = RepoLine(r.id, r.name, r.path, st.repos),
            agents = if (inRepo.size > 1) inRepo.map { Choice(it.name, it.label) } else emptyList(),
            agent = ag,
            draft = true,
            greeting = Greeting("무엇을 할까요?", icon = "terminal", note = tf?.let { "$it 이야기를 이어요. 보내면 세션이 열리고, 이 일의 보고·결정이 이 대화로 와요." }
                ?: "첫 메시지를 보내면 세션이 열려요. 파일만 붙여 보내도 돼요."),
            composer = ComposerSpec(
                placeholder = "무엇을 할까요?",
                value = params["p"]?.let { "$it " }.orEmpty(),
                attach = Attach(MAX_FILES, CHUNK_BYTES),
                tools = listOfNotNull(modelTool(b, r), branchTool(b)).ifEmpty { null },
                plus = listOf(SheetItem("schedule", "이 프롬프트를 예약으로", "지금 말고 정해진 때마다 새 세션에서 돌려요",
                    ChatDo(op = "to_schedule", args = JsonObject(mapOf("r" to rid))))),
            ),
            start = JsonObject(buildMap {
                put("r", rid)
                if (tf != null) {
                    put("tf", JsonPrimitive(tf))
                    params["title"]?.let { put("title", JsonPrimitive(it)) }
                }
            }),
        )
    }

    private fun shownAgentIn(inRepo: List<ChatAgent>) =
        agent ?: params["b"]?.takeIf { b -> inRepo.any { it.name == b } } ?: inRepo.firstOrNull()?.name ?: "claude"

    /** 모델 칩: 서버가 준 기본 칩을 고른 모델·노력으로([ComposerTool.picked]). OpenCode는 고르기 화면에 이 레포·고른 모델을 붙인다. */
    private fun modelTool(b: ChatAgent?, r: RepoChoice): ComposerTool? {
        val base = b?.model ?: return null
        val open = base.action ?: return base.picked(model, effort)
        return base.copy(label = if (model.isEmpty()) base.label else model.substringAfter('/'),
            action = open.copy(params = open.params + ("r" to r.id) + (if (model.isEmpty()) emptyMap() else mapOf("m" to model))))
    }

    /**
     * 브랜치 칩(UX-173): git 응답 전엔 같은 자리에 "브랜치"(새 worktree를 골랐으면 "새 worktree") — 화면이 흐리게 막는다. git이 아니면 없음.
     * 이 앱 실행 중 같은 레포를 받은 적이 있으면 기다리는 동안 그 레포의 지난 글을 흐리게 — 대개 같은 글이라 칩 폭이 안 바뀐다(UX-268 3).
     */
    private fun branchTool(b: ChatAgent?): ComposerTool? {
        if (gitWaiting) {
            val last = gitFor?.let(store::lastGit)?.takeIf { it.git }
            val label = if (worktree) last?.newLabel ?: "새 worktree" else last?.tool?.label ?: "브랜치"
            return ComposerTool("branch", label)
        }
        val g = git?.takeIf { it.git } ?: return null
        val tool = g.tool ?: return null
        // 에이전트 모두 같은 선택 — 기본은 레포 폴더 지금 브랜치(LEADER-623). 서버 new_tools_data의 worktree 줄과 같은 글
        val item = if (g.top && b?.agent == true) SheetItem(
            icon = if (worktree) "account_tree" else "add",
            title = if (worktree) "레포 폴더에서 시작" else "새 worktree에서 시작",
            note = if (worktree) g.here else "브랜치 moonlet/<세션 번호> · 첫 메시지 전에 만들어요",
            action = ChatDo(op = "draft", args = JsonObject(mapOf("wt" to JsonPrimitive(if (worktree) "0" else "1")))),
        ) else null
        return tool.copy(label = if (worktree) g.newLabel else tool.label, worktree = item)
    }

    /** 새 세션 OpenCode 모델 고르기 화면에서 고른 모델(DV-924) — 이 화면의 앱 상태로. */
    fun pickModel(id: String) {
        model = id
        keepPicks()
    }

    /**
     * 이 레포에서 고르고 보내지 않은 것(에이전트·모델·노력·worktree)을 이어 쓴다(DV-928 — 옛 길에서 서버가 레포별로 6시간 기억하던 것과 같다).
     * 그 에이전트가 이제 없으면 쓰지 않는다. 링크의 에이전트(b)보다 앞선다(서버 _draft와 같다).
     */
    private fun restorePicks(rid: String, st: GriffinState) {
        val p = store.picks(rid) ?: return
        if (st.backends.none { it.name == p.agent && it.pick == "repo" }) return
        agent = p.agent
        model = p.model
        effort = p.effort
        worktree = p.worktree
    }

    /** 고른 것을 저장소에 둔다 — 화면을 닫았다 다시 열어도 이 레포는 이것으로 시작한다. */
    private fun keepPicks() {
        if (mode != NewMode.App) return
        val rid = chosen?.id ?: return
        val ag = shownAgent ?: return
        store.keepPicks(rid, NewPicks(ag, model, effort, worktree))
    }

    /** SDUI 액션이 읽는 form: 글(text) · 맡긴 파일(files) · 고른 레포(repo) · 고른 에이전트(backend). */
    private fun form(): Map<String, JsonElement> = buildMap {
        put("text", JsonPrimitive(text.text))
        put("files", JsonArray(files.mapNotNull { f ->
            f.fileId?.let { buildJsonObject { put("file_id", JsonPrimitive(it)); put("name", JsonPrimitive(f.name)); put("mime", JsonPrimitive(f.mime)) } }
        }))
        shownRepo?.let { put("repo", JsonPrimitive(it)) }
        shownAgent?.let { put("backend", JsonPrimitive(it)) }
    }

    private suspend fun follow(effects: List<JsonObject>) {
        if (effects.any { it.type == "reload" }) load()
        effects.filter { it.type != "reload" }.takeIf { it.isNotEmpty() }?.let(run)
    }

    /**
     * 동작 하나(칩·시트 줄). 실패하면 서버가 준 이유를 알림으로.
     * 앱 상태면 고르기(draft — 모델·노력·worktree)는 서버 없이 이 상태만 바꾸고, 브랜치 전환(switch_repo)은 전용 길로 부른다.
     */
    fun call(name: String, args: JsonObject = JsonObject(emptyMap())) {
        if (mode == NewMode.App && name == "draft") {
            fun arg(k: String) = (args[k] as? JsonPrimitive)?.content
            arg("model")?.let { model = it }
            arg("effort")?.let { effort = it }
            arg("wt")?.let { worktree = it == "1" }
            keepPicks()
            return
        }
        val key = "$name:$args"
        if (busy[key] == true) return
        if (mode == NewMode.App && name == "switch_repo") {
            val rid = chosen?.id ?: return
            val branch = (args["branch"] as? JsonPrimitive)?.content.orEmpty()
            busy[key] = true
            work.launch {
                try {
                    repo.switchBranch(rid, branch)?.let { _toasts.send(it) }
                    refreshGit()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiException) {
                    onError(e)
                    _toasts.send(e.message)
                } finally {
                    busy.remove(key)
                }
            }
            return
        }
        busy[key] = true
        work.launch {
            try {
                follow(action(name, args, form()))
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                _toasts.send(e.message)
            } finally {
                busy.remove(key)
            }
        }
    }

    /** 에이전트 칩. 새 세션 화면이면(draft) 서버에 알려 아랫줄 칩을 그 에이전트 것으로 바꾼다(DV-608). */
    fun pickAgent(id: String) {
        if (mode == NewMode.App) { // 앱 상태: 아랫줄 칩은 저장소의 그 에이전트 것으로 바로. 모델·노력·worktree는 처음으로(서버 draft와 같다)
            if (id == shownAgent) return
            agent = id
            model = ""
            effort = ""
            worktree = false
            keepPicks()
            return
        }
        agent = id
        if (data?.draft == true) call("draft")
    }

    /**
     * 레포 줄 시트에서 고른 레포(LEADER-791): r을 바꿔 다시 받는다 — 그 레포 세션 목록의 [+ 새 세션]으로 온 것과 같은 에이전트 칩·아랫줄 칩·draft.
     * 쓰던 글·붙인 파일은 그대로다. 고른 에이전트가 새 레포 draft와 다르면 그 에이전트로 draft를 맞춘다.
     * 카드는 고르자마자 그 레포다([chosen], LEADER-798) — 받기 전에 보내도 그 레포로 시작한다. 연달아 고르면 마지막 것만 남는다.
     * 못 받으면(아직 안 보냈을 때) 원래 레포(마지막으로 받은 화면의 레포)로 되돌리고 알림. 보낸 뒤면 열린 세션이 고른 레포라 그대로 둔다.
     */
    fun pickRepo(id: String) {
        if (mode == NewMode.App) { // 앱 상태: 카드·에이전트·모델 칩은 바로 그 레포로, 브랜치 칩만 기다림(UX-173). 고른 에이전트·모델은 그대로
            val st = shared ?: return
            if (id == chosen?.id) return
            chosen = st.repos.firstOrNull { it.id == id } ?: RepoChoice(id)
            params = params + ("r" to id)
            refreshGit()
            keepPicks() // 고른 에이전트·모델은 그대로 새 레포로(1단계와 같다) — 그 레포의 기억도 이것으로
            return
        }
        val line = data?.repoLine ?: return
        if (id == chosen?.id) return
        val seq = ++pickSeq
        params = params + ("r" to id)
        chosen = line.items.firstOrNull { it.id == id } ?: RepoChoice(id)
        if (id == line.id) {
            waiting = false // 받기 전에 원래 레포로 다시 고름 — 이미 그 화면이다
            return
        }
        waiting = true
        val keep = shownAgent
        scope.launch {
            try {
                if (!fetch() || seq != pickSeq) return@launch
                val d = data ?: return@launch
                if (sent == null && keep != null && d.draft && d.agent != keep && d.agents.any { it.id == keep }) pickAgent(keep)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                // 더 나중에 고름 · 그 사이 다른 받기가 이 레포 화면을 받음 · 이미 보냄 — 되돌리지 않는다
                if (seq != pickSeq || !waiting || sent != null) return@launch
                waiting = false
                chosen = RepoChoice(line.id, line.name, line.path)
                params = params + ("r" to line.id)
                _toasts.send("레포를 바꾸지 못했어요" + e.message.takeIf { it.isNotBlank() }?.let { ": $it" }.orEmpty())
            }
        }
    }

    /** 앱이 대신 보낸 첫 말을 이미 보냈나 · 다음 보내기가 그 말인가(StartRequest.auto). */
    private var autoSent = false
    private var autoNext = false

    /**
     * 앱이 대신 보낼 첫 말(params [com.stellaforge.moonlet.ui.components.NOVA_AUTO_PARAM] — 파일 노바 주간 정리안 "이번 주 정리안 보여 줘", LEADER-1362 3번):
     * 소속 대화 화면 데이터를 처음 받은 뒤 한 번만 입력창에 넣어 보낸다. 엔진은 이 말을 집주인 확인 말로 치지 않는다(auto).
     * 못 열리면 글은 입력창에 남는다 — 그때 사람이 다시 누른 보내기는 사람 말이다.
     */
    private fun autoSend() {
        val say = params[com.stellaforge.moonlet.ui.components.NOVA_AUTO_PARAM]?.takeIf { it.isNotBlank() } ?: return
        if (autoSent || sent != null || data?.off != false) return
        autoSent = true
        text = TextFieldValue(say, TextRange(say.length))
        autoNext = true
        send()
        autoNext = false
    }

    /**
     * 앱 상태의 세션 열기 몸통: 고른 레포·에이전트·모델·노력·worktree + 보낸 글·파일 + 이어 얘기(tf·title).
     * 새 worktree는 git 응답이 그 레포를 맨 위 폴더라고 했거나 아직 모를 때만(골라 둔 채 git 아닌 레포로 바꿨으면 싣지 않는다).
     * cid는 이 보내기 하나의 번호 — 응답을 잃고 같은 몸통이 다시 가도 세션은 하나다.
     */
    private fun startRequest(p: PendingSend): StartRequest {
        val tf = params["tf"]
        return StartRequest(
            repoId = chosen?.id?.toIntOrNull(),
            backend = shownAgent,
            model = model.ifEmpty { null },
            effort = effort.ifEmpty { null },
            worktree = worktree && (git?.let { it.git && it.top } ?: true),
            text = p.text,
            files = p.files.mapNotNull { it.fileId },
            tf = tf,
            title = params["title"].takeIf { tf != null },
            cid = p.key,
            scope = params["scope"],
            target = params["target"],
            list = params["list"],
            context = params[com.stellaforge.moonlet.ui.components.NOVA_CONTEXT_PARAM],
            auto = autoNext,
        )
    }

    /** 보낼 start 인자: r을 고른 레포로(받기 전에 보내도, LEADER-798). 레포 없는 대화의 b·m은 그대로. */
    private fun startArgs(d: ChatNew): JsonObject {
        val c = chosen ?: return d.start
        return if ("r" in d.start) JsonObject(d.start + ("r" to JsonPrimitive(c.id))) else d.start
    }

    /**
     * 레포 추가 시트가 레포 [rid]를 더했다(레포 없음 안내의 [레포 추가]). 앱 상태면 저장소에 이미 얹혔으니(DV-957) 다시 받지 않고 그 레포를 고른다
     * (옛 길에서 다시 받으면 서버가 최근 레포 = 그 레포를 골랐던 것과 같다). 옛 길이면 조용히 다시 받는다.
     */
    fun repoAdded(rid: String?) {
        if (mode == NewMode.App) {
            store.state.value?.let { shared = it } // 저장소를 지켜보는 쪽이 받기 전에도 새 레포 이름·경로로
            if (chosen == null && rid != null) pickRepo(rid)
        } else scope.launch { load() }
    }

    fun toast(message: String) {
        _toasts.trySend(message)
    }

    /** 보낸 첫 메시지(LEADER-741). 보내기를 누르자마자 입력창 위 내 말풍선으로 띄우고, 세션이 열리면 대화 화면이 이어 받는다([handoff]). */
    var sent by mutableStateOf<PendingSend?>(null)
        private set

    /** 입력창에 포커스가 있나 — 세션이 열려 대화 화면 입력창으로 바뀔 때 키보드를 닫지 않으려고 넘긴다. */
    var focused = false

    /**
     * 보내기 = start: 누르자마자 입력창을 비우고 보낸 글을 말풍선으로 띄운다(에이전트 칩·모델 줄·인사는 걷힌다).
     * 세션이 열리면 서버가 [뒤로 · 그 대화 열기]를 주고 화면 스택이 이 화면을 그 자리에서 대화 화면으로 바꾼다(전환 없음, LEADER-741).
     * 못 열면 말풍선을 거두고 글·파일을 입력창에 되돌린 뒤 알림.
     */
    fun send() {
        val d = data ?: return
        if (sending || attachments.uploading || (text.text.isBlank() && files.isEmpty())) return
        sending = true
        val body = form()
        val p = PendingSend(PENDING_PREFIX + Random.nextLong().toULong().toString(36), text.text, attachments.take())
        sent = p
        text = TextFieldValue("")
        // 소속을 붙여 연 새 대화(#571)도 전용 길로 — 소속은 startRequest가 싣는다
        val request = if (mode == NewMode.App || scoped) startRequest(p) else null
        work.launch {
            var opened = false
            try {
                if (request != null) {
                    // 앱 상태: 고른 값을 실어 전용 길로(브랜치 칩 응답 전이어도 — 브랜치는 그 레포 지금 브랜치). 열리면 옛 길과 같이 스택이 대화로 바꾼다
                    val sid = repo.start(request)
                    opened = true
                    // 보냈으니 이 레포에서 고른 것은 잊는다(서버 start가 draft를 지우던 것과 같다). 새 세션 줄은 저장소 목록에 먼저 얹는다(DV-928) —
                    // 그리핀 저장소는 그리핀 세션만 들어, 소속 대화는 얹지 않는다(그 목록은 돌아오면 서버에서 다시 받는다)
                    chosen?.id?.let { store.keepPicks(it, null) }
                    if (store.hasSessions && !scoped) store.show(startedSummary(sid)).done()
                    run(listOf(JsonObject(mapOf("type" to JsonPrimitive("back"))), navigate(CHAT_SESSION_ROUTE, mapOf("s" to sid.toString()))))
                    return@launch
                }
                val effects = action("start", startArgs(d), body)
                opened = effects.any { it.type == "navigate" }
                follow(effects)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                _toasts.send(e.message)
            } finally {
                sending = false
                if (!opened) {
                    sent = null
                    if (text.text.isEmpty()) text = TextFieldValue(p.text, TextRange(p.text.length))
                    attachments.restore(p.files, first = true)
                }
            }
        }
    }

    /** 세션이 열린 대화 화면이 이어 받을 것: 말풍선 · 상단 바 글 · 입력창 모양 · 포커스(LEADER-741). 보낸 글이 없으면 null. */
    fun handoff(): ChatHandoff? {
        val p = sent ?: return null
        val d = data ?: return null
        return ChatHandoff(p, d.title, d.subtitle, d.composer, focused)
    }

    /**
     * 세션 [sid]가 열렸을 때 그 세션 목록(r=레포 또는 b=레포 없는 backend)에 먼저 얹을 줄(UX-156): 제목 = 보낸 첫 글 첫 줄(60자),
     * 비면 이 화면 상단 바 제목 · 아래 줄 "방금" · 실행 중. 서버 줄이 오면 그것으로 바뀐다. 어느 목록인지 모르면 null.
     */
    fun startedRow(sid: Int): Pair<Map<String, String>, SessionRow>? {
        val d = data ?: return null
        val start = startArgs(d)
        fun arg(k: String) = (start[k] as? JsonPrimitive)?.content
        val where = arg("r")?.let { mapOf("r" to it) } ?: arg("b")?.let { mapOf("b" to it) } ?: shownRepo?.let { mapOf("r" to it) } ?: return null
        val first = sent?.text.orEmpty().lineSequence().map { it.trim() }.firstOrNull { it.isNotEmpty() }?.take(60)
        return where to SessionRow(sid, first ?: d.title, detail = "방금", state = "running",
            action = ChatDo(route = CHAT_SESSION_ROUTE, params = mapOf("s" to sid.toString())))
    }

    /**
     * 세션 [sid]가 열렸을 때 저장소에 먼저 얹을 요약(DV-928): 제목 = 보낸 첫 글 첫 줄(60자, 비면 상단 바 제목) · 고른 레포·에이전트 · 진행 중 ·
     * 마지막 활동 지금. 줄 글(아래 줄 "방금" 등)은 목록이 요약으로 만든다. 서버 요약이 cc 이벤트로 오면 그것으로 바뀐다.
     */
    private fun startedSummary(sid: Int): GriffinSummary {
        val first = sent?.text.orEmpty().lineSequence().map { it.trim() }.firstOrNull { it.isNotEmpty() }?.take(60)
        return GriffinSummary(sid, title = first ?: data?.title, repoId = chosen?.id?.toIntOrNull() ?: 0, repoName = chosen?.name,
            backend = shownAgent, status = "running")
    }

    /**
     * 세션 [sid]가 열렸을 때 홈 최근 대화 탭에 먼저 얹을 줄(LEADER-791, UX-162): [startedRow]와 같은 줄 + 아래 줄 앞 레포 이름(서버 최근 대화 줄과 같은 모양).
     * 레포 줄이 없는 화면(레포 없는 대화·옛 서버)은 null.
     */
    fun homeRow(sid: Int): SessionRow? {
        val name = shownLine?.name ?: return null
        val row = startedRow(sid)?.second ?: return null
        return row.copy(detail = "$name · ${row.detail}")
    }

    /**
     * 세션 [sid]가 열렸다(화면 스택이 이 화면을 대화로 바꿈) — 그 레포·backend 세션 목록과 홈 최근 대화 탭에 서버보다 먼저 줄을 얹는다(UX-156, LEADER-791, #581).
     * 저장소가 세션 요약을 들면 저장소에(이미 얹었으면 그대로), 아니면(옛 서버) 계정 공통 [GriffinData.rows]에 — 어느 목록이 스택에 있는지 찾지 않는다.
     * 서버 줄이 오면 그것으로 바뀐다.
     */
    fun opened(sid: Int) {
        val (where, row) = startedRow(sid) ?: return
        if (store.hasSessions) {
            if (store.shown(sid) != null) return
            val rid = where["r"]
            store.show(GriffinSummary(sid, title = row.title, repoId = rid?.toIntOrNull() ?: 0,
                repoName = store.state.value?.repos?.firstOrNull { it.id == rid }?.name, backend = where["b"], status = "running")).done()
            return
        }
        store.rows.show(row, where).done()
        homeRow(sid)?.let { store.rows.show(it, emptyMap()).done() }
    }

    /** 누르면 할 일: 동작(op)은 [confirm]이 있으면 화면이 먼저 묻는다. 화면 열기는 스택에 쌓는다. */
    fun perform(d: ChatDo, confirmed: Boolean = false, onConfirm: (ChatDo) -> Unit = {}) {
        when {
            d.op != null -> if (d.confirm != null && !confirmed) onConfirm(d) else call(d.op!!, d.args)
            d.route != null -> run(listOf(navigate(d.route!!, d.params)))
        }
    }

    /** 고른 파일을 하나씩 맡긴다([ChatAttachments.pick] — 대화 화면 [ChatSession.attach]와 같은 상태). */
    fun attach(picked: List<PickedImage>, max: Int, chunk: Int?) = attachments.pick(picked, max, chunk)

    fun removeFile(index: Int) = attachments.remove(index)
}

private fun navigate(route: String, params: Map<String, String>) = JsonObject(mapOf(
    "type" to JsonPrimitive("navigate"),
    "route" to JsonPrimitive(route),
    "params" to JsonObject(params.mapValues { JsonPrimitive(it.value) }),
))

/** 본문 줄 key. */
private const val REPOS = "#repos"
private const val REPO_LINE = "#repo-line"
private const val AGENTS = "#agents"
private const val MODEL = "#model"
private const val GREETING = "#greeting"

/**
 * 네이티브 새 세션 화면(DV-804). SDUI admin.cc/new와 같은 자리·같은 동작:
 * 상단 바(새 세션) → 레포 줄(→ 레포 고르기 시트, LEADER-791 — 옛 서버는 부제 레포 이름 + 옛 링크의 레포 칩) · 에이전트 칩 ·
 * (새 대화면) 모델 줄 → 인사 → 맨 아래 대화 화면과 같은 입력창(칩·[+]).
 * 엔진이 꺼져 있으면 안내, 레포가 하나도 없으면 [레포 추가](레포 추가 시트).
 */
@Composable
internal fun ChatNewScreen(
    state: ChatNewState,
    invalidations: Flow<Set<String>>,
    listState: LazyListState,
    onBack: (() -> Unit)?,
    onOpenLink: (String) -> Unit,
    onClose: (() -> Unit)? = null,
    onFold: (() -> Unit)? = null,
    live: Boolean = true,
    /** 다른 화면 안에 끼워 넣을 때 머리 줄 대신 그릴 것(브리핑 기사 상세 노바 시트). null이면 화면 머리 줄. */
    header: (@Composable () -> Unit)? = null,
) {
    if (live) RunWhileStarted(state) { state.run(invalidations) }
    val d = state.data
    val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
    var sheet by remember { mutableStateOf<ChatSheet?>(null) }
    var confirm by remember { mutableStateOf<ChatDo?>(null) }
    var repoSheet by remember { mutableStateOf(false) }
    var addingRepo by remember { mutableStateOf(false) }
    val reposAction = LocalReposAction.current
    // [레포 추가](레포 없음)는 화면 이동 없이 레포 추가 시트(LEADER-791)
    val perform: (ChatDo) -> Unit = { a -> if (a.opensRepoAdd() && reposAction != null) addingRepo = true else state.perform(a) { confirm = it } }
    LaunchedEffect(state) { state.toasts.collect { launch { snackbar.showSnackbar(it, withDismissAction = true) } } }
    // 앱 바 [←]: 화면 빼기와 키보드 내림을 같은 프레임에 시작한다 — 나가는 화면은 마지막 크기로 남아 입력창이 따로 내려가지 않는다(UX-268 4)
    val keyboard = LocalSoftwareKeyboardController.current
    ReadingText(true) {
        ScreenScaffold(
            title = d?.title ?: "",
            loading = state.loading || state.waiting,
            error = state.error,
            onBack = onBack?.let { back -> { keyboard?.hide(); back() } },
            leading = onFold?.let { fold -> { IconButton(onClick = fold) { Icon(MoonletIcons.PanelClose, contentDescription = "왼쪽 칸 접기") } } },
            // 노바 새 대화 [⋮] → '이전 대화'(LEADER-952 · UX-253) — 대화 화면(ChatSessionScreen)과 같은 자리·아이콘. menu가 없으면(그리핀 새 세션) 그대로.
            actions = if (d?.menu.isNullOrEmpty() || d?.off == true) onClose?.let { close -> { IconButton(onClick = close) { Icon(MoonletIcons.Close, contentDescription = "닫기") } } }
            else { ->
                IconButton(onClick = { sheet = ChatSheet.Menu }, modifier = Modifier.testTag("session-menu")) {
                    Icon(MoonletIcons.MoreVert, contentDescription = "세션 메뉴")
                }
                onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
            },
            subtitle = d?.subtitle,
            titleIcon = glyphNamed(d?.glyph), // 노바 새 대화: [←] [노바 문양] 노바(UX-232)
            header = header,
        ) {
            when {
                d == null -> if (state.error == null) Box(Modifier.padding(ScreenContentPadding)) { SkeletonBody(DEFAULT_SKELETON) }
                d.off -> Column(Modifier.padding(ScreenContentPadding)) {
                    EmptyState("세션 엔진이 꺼져 있어요", icon = MoonletIcons.Terminal, error = true)
                }
                d.needRepo != null -> Column(Modifier.padding(ScreenContentPadding)) {
                    val need = d.needRepo!!
                    EmptyState(need.title, icon = MoonletIcons.named("description"), button = need.action?.let { a ->
                        { MoonletButton(need.label, { perform(a) }) }
                    })
                }
                // 끼워 넣은 화면(노바 시트)은 키보드를 먼저 띄우지 않는다 — 띄우면 시트가 반 높이를 건너뛰고 전체로 간다(UX-273 1절, DV-1566)
                else -> NewBody(d, state, listState, onOpenLink, perform, { repoSheet = true }, autofocus = header == null) { sheet = it }
            }
        }
        sheet?.let { s -> ChatSheetHost(s, d?.title.orEmpty(), d?.menu.orEmpty(),{ n, a -> state.call(n, a) }, { sheet = it }, perform) }
        state.shownLine?.takeIf { repoSheet }?.let { line -> RepoPickSheet(line, { repoSheet = false }, state::pickRepo) }
        if (addingRepo && reposAction != null) {
            RepoAddSheet(reposAction, onClose = { addingRepo = false }) { message, rid ->
                addingRepo = false
                message?.let(state::toast)
                state.repoAdded(rid)
            }
        }
        confirm?.let { a ->
            AlertDialog(
                onDismissRequest = { confirm = null },
                text = { Text(a.confirm.orEmpty()) },
                confirmButton = { TextButton(onClick = { confirm = null; state.perform(a, confirmed = true) }) { Text("확인") } },
                dismissButton = { TextButton(onClick = { confirm = null }) { Text("취소") } },
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NewBody(
    d: ChatNew,
    state: ChatNewState,
    listState: LazyListState,
    open: (String) -> Unit,
    perform: (ChatDo) -> Unit,
    openRepos: () -> Unit,
    autofocus: Boolean,
    openSheet: (ChatSheet) -> Unit,
) {
    val density = LocalDensity.current
    // 입력창이 있는 화면은 폰 탭 바를 치운다(대화 화면·SDUI 새 세션과 같다)
    LocalChromeVisibility.current?.let { chrome ->
        DisposableEffect(chrome) {
            chrome.chatScreen = true
            onDispose { chrome.chatScreen = false }
        }
    }
    val focus = LocalFocusManager.current
    val barInset = LocalBottomBarInset.current
    val spot = LocalSnackbar.current
    if (spot != null) DisposableEffect(spot) { onDispose { spot.composerHeight = 0.dp } }
    val sent = state.sent
    val greetingAlpha by animateFloatAsState(if (keyboardInsets.getBottom(density) > 0) 0f else 1f, tween(SEARCH_ANIM_MS), label = "greeting")
    // 입력창을 먼저 재고 그 높이로 목록 아래 여백을 같은 측정 단계에서 정한다(대화 화면과 같다, issue #643)
    ComposerLayout(
        Modifier.fillMaxSize(),
        composer = {
            Column(
                Modifier.fillMaxWidth()
                    // 스낵바는 화면 틀(Shell)에 있어 같은 측정 단계에 못 든다 — 그쪽만 크기를 적어 알린다
                    .onSizeChanged { size -> spot?.composerHeight = with(density) { size.height.toDp() } }
                    .padding(bottom = composerBottom(barInset)),
            ) {
                NewComposer(d, state, open, perform, openSheet, autofocus)
            }
        },
    ) { composerHeight -> Box(Modifier.fillMaxSize()) {
        if (sent != null) SentRow(sent, composerHeight, open) else LazyColumn(
            Modifier.fillMaxSize().bleed(ScreenSide).dismissComposerOnTap(focus).testTag("griffin-new"),
            state = listState,
            verticalArrangement = Arrangement.spacedBy(Space.MD), // SDUI 화면 줄 간격(rowGap)과 같다
            contentPadding = insetPadding(LocalTopBarInset.current, ScreenEdge, composerHeight + BottomFadeAbove),
        ) {
            // 레포 줄 → 레포 고르기 시트(LEADER-791, UX-162). 옛 서버는 레포 줄 대신 r 없는 링크의 레포 칩을 준다
            state.shownLine?.let { line -> item(key = REPO_LINE) { Box(Modifier.padding(horizontal = Inset.PAGE)) { RepoLineCard(line, openRepos) } } }
            d.repos?.takeIf { d.repoLine == null }?.let { repos ->
                item(key = REPOS) {
                    Column(Modifier.padding(horizontal = Inset.PAGE), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                        SectionHeader("레포")
                        Chips(repos, state.shownRepo) { state.repoPick = it }
                    }
                }
            }
            if (d.agents.isNotEmpty()) item(key = AGENTS) {
                Box(Modifier.padding(horizontal = Inset.PAGE)) { Chips(d.agents, state.shownAgent, state::pickAgent.takeIf { !state.waiting }) }
            }
            d.model?.let { m -> item(key = MODEL) { Box(Modifier.padding(horizontal = Inset.PAGE)) { ModelLineCard(m, perform) } } }
            // 키보드가 떠 있으면 안내를 흐려 지운다 — 줄어든 높이에선 입력창 밑에 반쯤 가리고, 제목은 입력 칸 자리표시 글과 같다(UX-268 2).
            // 자리는 그대로 두어(마지막 줄) 위 줄들이 움직이지 않는다. 키보드 inset이 없는 데스크톱·웹은 늘 보인다
            d.greeting?.let { g -> item(key = GREETING) {
                Box(Modifier.padding(horizontal = Inset.PAGE).graphicsLayer { alpha = greetingAlpha }) { GreetingView(g) }
            } }
        }
        // 입력창 뒤로 칩·인사가 바탕색에 옅어지며 들어간다(LEADER-862, 대화 화면과 같다)
        BottomFade(MoonletTheme.colors.bg, barInset, composerHeight)
    } }
}

/**
 * 보내기를 누른 뒤의 본문(LEADER-741): 칩·모델 줄·인사를 걷고 보낸 글만 내 말풍선으로. 말풍선은 입력창 바로 위에 뜬 뒤 대화 화면에서 보낸 글처럼
 * 맨 위로 올라간다 — 세션이 열리면 대화 화면이 그 자리(대화 목록 첫 줄)에 같은 말풍선을 이어 그린다.
 */
@Composable
private fun SentRow(sent: PendingSend, composerHeight: Dp, open: (String) -> Unit) {
    val rise = remember(sent.key) { Animatable(1f) }
    LaunchedEffect(sent.key) { rise.animateTo(0f, tween(SCREEN_ENTER_MS, easing = FastOutSlowInEasing)) }
    Box(
        Modifier.fillMaxSize().bleed(ScreenSide).testTag("griffin-new")
            // 대화 화면 목록과 같은 안쪽 여백 — 다 올라간 자리가 대화 화면의 첫 줄 자리다
            .padding(insetPadding(LocalTopBarInset.current, ScreenEdge, composerHeight + BottomFadeAbove)),
    ) {
        Box(Modifier.padding(horizontal = Inset.PAGE).layout { m, c ->
            val p = m.measure(c.copy(minHeight = 0))
            layout(p.width, c.maxHeight) { p.place(0, ((c.maxHeight - p.height).coerceAtLeast(0) * rise.value).roundToInt()) }
        }) { SentBubble(sent, open) }
    }
}

/** 하나만 고르는 칩 묶음(SDUI chips와 같은 모양). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun Chips(choices: List<Choice>, selected: String?, onPick: ((String) -> Unit)?) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        // onPick이 없으면 흐리게 막는다(MoonletChip 비활성)
        choices.forEach { c -> MoonletChip(selected = c.id == selected, onClick = { onPick?.invoke(c.id) }, label = c.label, enabled = onPick != null) }
    }
}

/** 새 대화(OpenRouter)·옵션 화면의 모델 줄 — SDUI model_line과 같다: 모델 · 이름 · id + [바꾸기]. */
@Composable
internal fun ModelLineCard(m: ModelLine, perform: (ChatDo) -> Unit) {
    val c = MoonletTheme.colors
    MoonletCard(Modifier.fillMaxWidth()) {
        ListRow(m.name, supporting = m.id, overline = "모델",
            leading = { Icon(MoonletIcons.Chat, contentDescription = null, tint = c.textMuted) },
            trailing = { Text("바꾸기", style = MaterialTheme.typography.labelLarge, color = c.accent) },
            onClick = m.action?.let { a -> { perform(a) } })
    }
}

/** 맨 아래 입력창 — 대화 화면과 같은 부품([ChatComposer]): 칩은 모델·브랜치 바텀시트, [+]는 사진·파일 타일 + 예약으로. */
@Composable
private fun NewComposer(d: ChatNew, state: ChatNewState, open: (String) -> Unit, perform: (ChatDo) -> Unit, openSheet: (ChatSheet) -> Unit, autofocus: Boolean) {
    val spec = d.composer
    val attach = spec.attach
    val tiles = attach?.let { a -> rememberPlusTiles(a.max) { picked -> state.attach(picked, a.max, a.chunk) } }
    ChatComposer(
        text = state.text,
        onText = { state.text = keepLinksWhole(state.text, it) },
        placeholder = spec.placeholder,
        hint = spec.hint,
        enabled = !spec.disabled,
        files = state.files,
        onRemoveFile = state::removeFile,
        attach = attach != null,
        tiles = tiles,
        room = attach != null && state.files.size < attach.max,
        plusMenu = if (spec.plus.isEmpty()) null else ({ close -> PlusMenu(spec.plus) { close(); perform(it) } }),
        // 고른 레포를 받기 전에는 예전 레포의 칩이라 흐리게 막는다(UX-172) — 자리·크기는 그대로.
        // 앱 상태(DV-924)는 브랜치 칩만 git 응답 전에 "브랜치"로 흐리게(UX-173)
        tools = spec.tools.orEmpty().map { tool ->
            { m: Modifier ->
                ToolChip(tool.label, m, enabled = !state.waiting && !(tool.type == "branch" && state.gitWaiting)) {
                    when {
                        tool.type == "model" && tool.choices.isNotEmpty() -> openSheet(ChatSheet.Model(tool))
                        tool.type == "branch" -> openSheet(ChatSheet.Branch(tool))
                        else -> tool.action?.let(perform)
                    }
                }
            }
        },
        sending = state.sending,
        onSend = state::send,
        onStop = null,
        onOpenLink = open,
        modifier = Modifier.testTag("griffin-composer").onFocusChanged { state.focused = it.hasFocus },
        // 첫 지시를 쓰러 오는 화면이라 바로 키보드를(AR-40, SDUI와 같다). 노바 시트 안은 빼고
        autofocus = autofocus,
        // 대화 화면 입력창 아래 단축키 안내 줄만큼 빈 줄 — 세션이 열려 안내가 생겨도 입력창이 제자리다(LEADER-741)
        footer = if (enterSends) "" else null,
    )
}
