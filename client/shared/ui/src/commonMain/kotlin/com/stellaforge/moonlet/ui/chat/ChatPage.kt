package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatPage
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatRowChanges
import com.stellaforge.moonlet.core.chat.Choice
import com.stellaforge.moonlet.core.chat.ClosePage
import com.stellaforge.moonlet.core.chat.EditPreview
import com.stellaforge.moonlet.core.chat.ModelsPage
import com.stellaforge.moonlet.core.chat.OptionsPage
import com.stellaforge.moonlet.core.chat.PromptPage
import com.stellaforge.moonlet.core.chat.RenamePage
import com.stellaforge.moonlet.core.chat.RepoItem
import com.stellaforge.moonlet.core.chat.ReposPage
import com.stellaforge.moonlet.core.chat.ScheduleEditPage
import com.stellaforge.moonlet.core.chat.SchedulePage
import com.stellaforge.moonlet.core.chat.SchedulesPage
import com.stellaforge.moonlet.core.chat.SheetItem
import com.stellaforge.moonlet.core.chat.TicketsPage
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenEdge
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.LocalListRowSide
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.SectionHeader
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.components.listGroupItems
import com.stellaforge.moonlet.ui.griffin.GRIFFIN_REPOS_ROUTE
import com.stellaforge.moonlet.ui.griffin.LocalReposAction
import com.stellaforge.moonlet.ui.griffin.RepoAddSheet
import com.stellaforge.moonlet.ui.griffin.listState
import com.stellaforge.moonlet.ui.griffin.opensRepoAdd
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.sdui.SkeletonBody
import com.stellaforge.moonlet.ui.sdui.copyNotice
import com.stellaforge.moonlet.ui.sdui.str
import com.stellaforge.moonlet.ui.sdui.type
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 이 파일이 그리는 작은 화면 route(DV-804, 서버 cc_view.PAGES와 같다). 옛 앱·기존 그리핀은 같은 route를 SDUI로 받는다. */
internal val CHAT_PAGE_ROUTES = setOf(
    "admin.cc/rename", "admin.cc/close", "admin.cc/repos", "admin.cc/menu", "admin.cc/options", "admin.cc/models",
    "admin.cc/schedules", "admin.cc/schedule", "admin.cc/schedule/edit", "admin.cc/session/tickets",
)

private const val RENAME_ROUTE = "admin.cc/rename"
private const val CLOSE_ROUTE = "admin.cc/close"
private const val MENU_ROUTE = "admin.cc/menu"
private const val OPTIONS_ROUTE = "admin.cc/options"

/** 레포 관리 줄 하나(서버 repos_page의 줄과 같은 글·같은 확인 — 추가한 레포를 다시 받지 않고 얹을 때). */
private fun repoItem(id: Int, name: String, path: String) = RepoItem(id, name, path, ChatDo(
    op = "delete", args = JsonObject(mapOf("id" to JsonPrimitive(id))), confirm = "‘$name’ 레포를 목록에서 뺄까요? 폴더는 그대로예요.",
))

/** SDUI 폼 화면의 줄 폭 한도(서버 nodes.FORM_WIDTH — 제목 바꾸기). */
private val FORM_WIDTH = 720.dp

/** 예약 폼에서 다시 받아도 쓰던 대로 두는 글 칸. */
private val EDIT_TEXT = setOf("name", "prompt")

/**
 * 작은 화면 하나의 상태(DV-804). 데이터는 GET /api/cc/page, 동작은 그 route의 SDUI 액션 그대로다 — [action]이 부르고,
 * 돌아온 명령 중 reload는 여기서 데이터를 다시 받고 나머지(back·navigate·toast)는 [run](화면 스택)이 실행한다.
 * 글 칸([fields] — 제목·폴더 경로·이름)은 SDUI form과 같은 이름으로 실어 보낸다.
 */
@Stable
internal class ChatPageState(
    private val repo: ChatRepository,
    val route: String,
    val params: Map<String, String>,
    private val scope: CoroutineScope,
    private val action: NewAction,
    private val run: (List<JsonObject>) -> Unit,
    private val onError: (ApiException) -> Unit = {},
    /**
     * 계정 그리핀 저장소(제목 바꾸기 [저장] → 그 세션을 보이는 모든 목록의 제목을 먼저 바꾼다, UX-161·#581 ·
     * 레포 관리 [추가]·[빼기] → 홈 레포 탭도 바로, DV-957). 없으면 [rows]만.
     */
    private val store: GriffinData? = null,
    /** 서버 목록을 그대로 그리는 목록(보관함·옛 서버)의 공통 먼저 바꾼 것. */
    private val rows: ChatRowChanges? = store?.rows,
    /** 이미 누른 서버 동작의 수명(메뉴 스택) — 화면이 빠져도 응답까지 둔다. 조회·미리 보기는 [scope](화면 수명), #582. */
    private val work: CoroutineScope = scope,
    /** 같은 메뉴 스택의 대화 화면들(제목 바꾸기 [저장] → 그 대화의 상단 바 제목도 먼저, DV-957). */
    private val sessions: () -> List<ChatSession> = { emptyList() },
    /** 이 화면을 닫는다(맨 위일 때만 — 제목 바꾸기 [저장]을 누르자마자, DV-957). */
    private val leave: () -> Unit = {},
    /** 스택 알림 — 이 화면을 닫은 뒤에도 뜬다(제목 바꾸기의 결과·실패). */
    private val notify: (String) -> Unit = {},
    /** 보관을 [n]개 닫은 아래 목록에 맡긴다(세션 번호, worktree 인자, n). 그 아래가 목록이 아니면 false — 옛 길. */
    private val archiveVia: (Int, JsonObject, Int) -> Boolean = { _, _, _ -> false },
) {
    var data by mutableStateOf<ChatPage?>(null)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    var loading by mutableStateOf(false)
        private set

    /** 글 칸. 처음 받을 때 서버가 채울 글(제목)을 한 번 넣는다 — 그 뒤 다시 받아도 쓰던 글 그대로(SDUI reload와 같다). */
    val fields = mutableStateMapOf<String, String>()
    private var filled = false

    /** 여럿 고르는 칸(예약 폼 요일 days) — form에는 목록으로 실린다. */
    val lists = mutableStateMapOf<String, List<String>>()

    fun form(): Map<String, JsonElement> =
        fields.mapValues { JsonPrimitive(it.value) } + lists.mapValues { (_, v) -> JsonArray(v.map(::JsonPrimitive)) }

    /** 예약 폼 칸을 서버가 준 값으로. [keepText]면 쓰던 이름·프롬프트는 그대로(칩을 고르는 사이에 쓴 글이 되돌아가지 않게). */
    private fun fillEdit(e: ScheduleEditPage, keepText: Boolean) {
        e.form.forEach { (k, v) -> if (!keepText || k !in EDIT_TEXT) fields[k] = v }
        lists["days"] = e.daysValue
    }

    /**
     * 데이터 조회 번호(#583): 처음 받기·알림 갱신·미리 보기가 함께 [data]를 쓴다. 응답은 시작한 순서로만 반영한다 —
     * 늦게 시작한 조회가 이미 반영됐으면 먼저 시작한 조회의 늦은 응답은 버린다.
     */
    private var started = 0L
    private var applied = 0L

    private fun accept(ticket: Long, got: ChatPage): Boolean {
        if (ticket <= applied) return false
        applied = ticket
        data = got
        return true
    }

    /** 도는 미리 보기와 그 인자. 칸을 또 바꾸면 끊고 지금 칸 값으로 다시 묻는다. */
    private var preview: Job? = null
    private var previewArgs = JsonObject(emptyMap())

    /** 미리 본 적이 있다 — 그 뒤 다시 받기(알림·reload)도 지금 칸 값으로 묻는다. 늦게 시작한 받기가 이기니, 칸 값 없이 받아 고른 것을 되돌리지 않게(#583). */
    private var previewed = false

    /**
     * 지금 칸 값으로 다시 받는다(예약 폼의 칩·[확인]·Enter — SDUI 액션 preview, agent=1이면 모델·노력은 그 에이전트 기본).
     * 칩을 빨리 바꾸면 앞 미리 보기는 끊는다 — 늦게 온 앞 응답이 새 선택을 덮지 않고, 같은 인자라도 바뀐 칸 값으로 꼭 다시 묻는다(#583).
     * 끊은 미리 보기의 인자(agent=1)는 이어 싣는다.
     */
    fun refresh(args: JsonObject = JsonObject(emptyMap())) {
        previewed = true
        preview?.cancel()
        val asked = JsonObject(previewArgs + args)
        previewArgs = asked
        val ticket = ++started
        preview = scope.launch {
            try {
                val got = repo.pageWith(route, params, JsonObject(form()), asked)
                if (accept(ticket, got)) got.scheduleEdit?.let { fillEdit(it, keepText = true) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                _toasts.send(e.message)
            } finally {
                if (preview === coroutineContext[Job]) {
                    preview = null
                    previewArgs = JsonObject(emptyMap())
                }
            }
        }
    }

    /** 누른 동작의 이름+인자 → 응답을 기다리는 중(같은 버튼을 또 눌러도 한 번만). */
    val busy = mutableStateMapOf<String, Boolean>()

    private val _toasts = Channel<String>(Channel.BUFFERED)
    val toasts: Flow<String> = _toasts.receiveAsFlow()

    suspend fun load(quiet: Boolean = true) {
        if (!quiet) loading = true
        val ticket = ++started
        try {
            val seq = ++loads
            val got = if (previewed) repo.pageWith(route, params, JsonObject(form()), JsonObject(emptyMap())) else repo.page(route, params)
            // 더 늦게 시작한 조회(미리 보기 등)가 이미 반영됐으면 버린다. 먼저 뺀 레포는 빼기가 끝난 뒤 시작한 받기까지 빼 둔다(늦게 온 옛 응답이 되살리지 않게)
            if (!accept(ticket, shownRepos(got, seq))) return
            error = null
            if (!filled && !got.off) {
                filled = true
                got.rename?.let { if (fields["title"] == null) fields["title"] = it.value }
                got.options?.let { fields["model"] = it.model; fields["effort"] = it.effort; savedOptions = it.model to it.effort }
                got.prompt?.let { if (fields["system_prompt"] == null) fields["system_prompt"] = it.value }
                got.models?.let { if (fields["q"] == null) fields["q"] = it.q }
                got.scheduleEdit?.let { fillEdit(it, keepText = false) }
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

    /** 화면이 보이는 동안: 처음 받고, 화면 주제의 알림이 오면 다시 받는다(레포를 빼면 목록에서 사라진다). */
    suspend fun run(invalidations: Flow<Set<String>>) = coroutineScope {
        load(quiet = data != null)
        invalidations.collect { topics ->
            if (ServerUiRepository.ALL_TOPICS in topics || data?.topics.orEmpty().any { it in topics }) load()
        }
    }

    fun key(name: String, args: JsonObject = JsonObject(emptyMap())) = "$name:$args"

    /**
     * 동작 하나. 세션·레포 동작(DV-957)은 전용 길로 — 누르자마자 반영하고 실패하면 되돌린다:
     * 제목 바꾸기 [저장] · 세션 보관([남기기]·[지우기]·세션 메뉴 [보관하기]) · 레포 관리 [추가]·[빼기].
     * 그 밖(예약·모델·옵션 등)은 그 route의 SDUI 액션 — 실패하면 서버가 준 이유를 알림으로(SDUI와 같다).
     */
    fun call(name: String, args: JsonObject = JsonObject(emptyMap())) {
        val at = chatRoute(route)
        when {
            at == RENAME_ROUTE && name == "rename" -> if (rename()) return
            (at == CLOSE_ROUTE || at == MENU_ROUTE) && name == "archive" -> if (archive(args)) return
            at == GRIFFIN_REPOS_ROUTE && name == "add" -> return addRepo()
            at == GRIFFIN_REPOS_ROUTE && name == "delete" -> return dropRepo(args)
            at == OPTIONS_ROUTE && name == "options" -> if (pickOptions()) return
            at == CHAT_MODELS_ROUTE && name == "pick" && params["s"] != null -> return pickModel(args)
        }
        val key = key(name, args)
        if (busy[key] == true) return
        busy[key] = true
        work.launch {
            try {
                val effects = action(name, args, form())
                if (effects.any { it.type == "reload" }) load()
                effects.filter { it.type != "reload" }.takeIf { it.isNotEmpty() }?.let(run)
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

    /**
     * 제목 바꾸기 [저장](UX-161 → DV-957): 목록 줄과 대화 화면 제목을 먼저 바꾸고 화면을 바로 닫은 뒤 `op/rename`.
     * 끝나면 서버가 다듬은 제목으로 맞추고, 실패하면 옛 제목으로 되돌려 알린다(이 화면은 닫혔으니 스택 알림으로).
     * 빈 제목은 그대로 서버에 물어(옛 길) 이 화면에 이유를 띄운다 — 닫지 않는다.
     */
    private fun rename(): Boolean {
        val sid = params["s"]?.toIntOrNull() ?: return false
        val title = fields["title"]?.trim().takeUnless { it.isNullOrEmpty() } ?: return false
        val s = store?.takeIf { it.hasSessions }
        val guessed = listOfNotNull(s?.retitle(sid, title)?.let(::StoreGuess), rows?.retitle(sid, title)?.let(::RowGuess)) +
            sessions().filter { it.sid == sid }.map { it.retitle(title) }
        leave()
        work.launch { // 이 화면은 이미 닫혔다 — 응답까지 메뉴 스택 수명으로(#582)
            try {
                val r = repo.op(sid, "rename", JsonObject(mapOf("title" to JsonPrimitive(title))))
                guessed.forEach { it.settle(r.session?.title) }
                r.toast?.let(notify)
            } catch (e: CancellationException) {
                guessed.forEach { it.undo() }
                throw e
            } catch (e: ApiException) {
                guessed.forEach { it.undo() }
                onError(e)
                notify(e.message.ifBlank { "제목을 바꾸지 못했어요. 다시 해 주세요" })
            }
        }
        return true
    }

    /**
     * 세션 보관(세션 보관 화면 [남기기]·[지우기] · 세션 메뉴 화면 [보관하기], DV-957): 옛 SDUI 액션처럼 목록까지 닫고([CLOSE_ROUTE]는 from=list면 하나,
     * 아니면 대화 화면까지 둘 — 메뉴는 하나), 그 목록이 줄을 먼저 빼고 `op/archive`(worktree)를 부른다 — 밀어서 보관·목록 [⋮] 보관과 같은 길이다.
     * 닫은 아래가 목록이 아니면 false(옛 길).
     */
    private fun archive(args: JsonObject): Boolean {
        val sid = params["s"]?.toIntOrNull() ?: return false
        val pops = if (chatRoute(route) == CLOSE_ROUTE && params["from"] != "list") 2 else 1
        return archiveVia(sid, args, pops)
    }

    /** 모델·노력 화면에서 서버가 받아들인 마지막 값(model, effort) — 고르기가 실패하면 칩을 이것으로 되돌린다. */
    private var savedOptions: Pair<String, String>? = null

    /**
     * 모델·노력 화면의 칩(DV-1080 — 대화 입력창 칩과 같은 동작): 칩은 고르자마자 바뀌어 있고([fields]), 대화 동작 `op/options`로 보낸다.
     * 화면을 다시 받지 않는다. 응답의 바뀐 상태로 같은 스택의 그 대화 입력창 칩도 맞춘다. 실패하면 (그 뒤에 또 고르지 않았으면) 칩을 되돌려 알린다.
     */
    private fun pickOptions(): Boolean {
        val sid = params["s"]?.toIntOrNull() ?: return false
        val picked = fields["model"].orEmpty() to fields["effort"].orEmpty()
        val key = key("options", JsonObject(mapOf("model" to JsonPrimitive(picked.first), "effort" to JsonPrimitive(picked.second))))
        if (busy[key] == true) return true
        busy[key] = true
        work.launch {
            try {
                val r = repo.op(sid, "options", JsonObject(mapOf("model" to JsonPrimitive(picked.first), "effort" to JsonPrimitive(picked.second))))
                savedOptions = picked
                r.state?.let { st -> sessions().filter { it.sid == sid }.forEach { it.settle(st) } }
                r.toast?.let { _toasts.send(it) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                val now = fields["model"].orEmpty() to fields["effort"].orEmpty()
                savedOptions?.takeIf { now == picked }?.let { (m, ef) -> fields["model"] = m; fields["effort"] = ef }
                _toasts.send(e.message)
            } finally {
                busy.remove(key)
            }
        }
        return true
    }

    /**
     * 대화의 모델 고르기(OpenCode·OpenRouter, DV-1080): 줄을 누르자마자 이 화면을 닫고 SDUI 액션 pick을 보낸다(옛 길은 응답이 와야 닫혔다).
     * 결과·실패 알림은 화면을 닫은 뒤에도 뜨는 스택 알림으로. 대화 입력창 칩 글은 엔진이 지은 이름이라 먼저 바꾸지 않는다 — 세션 주제 알림으로 맞는다.
     */
    private fun pickModel(args: JsonObject) {
        val key = key("pick", args)
        if (busy[key] == true) return
        busy[key] = true
        val form = form()
        leave()
        work.launch { // 이 화면은 이미 닫혔다 — 응답까지 메뉴 스택 수명으로(#582)
            try {
                action("pick", args, form).filter { it.type == "toast" }.forEach { e -> e.str("message")?.let(notify) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                notify(e.message)
            } finally {
                busy.remove(key)
            }
        }
    }

    /** 레포 관리에서 먼저 뺀 레포 → 이 받기 차례부터 서버를 따른다(동작 중이면 MAX). */
    private val goneRepos = mutableMapOf<Int, Int>()
    private var loads = 0

    private fun shownRepos(got: ChatPage, seq: Int): ChatPage {
        val r = got.repos ?: return got
        goneRepos.entries.removeAll { (id, after) -> seq >= after || r.items.none { it.id == id } }
        return if (goneRepos.isEmpty()) got else got.copy(repos = r.copy(items = r.items.filter { it.id !in goneRepos }))
    }

    /** 레포 관리 [빼기](확인 뒤, DV-957): 줄을 먼저 빼고(저장소 홈 레포 탭도) `DELETE /api/cc/repos/{id}` — 실패하면 되돌려 알린다. */
    private fun dropRepo(args: JsonObject) {
        val rid = (args["id"] as? JsonPrimitive)?.content?.toIntOrNull() ?: return
        val key = key("delete", args)
        if (busy[key] == true) return
        busy[key] = true
        val items = data?.repos?.items.orEmpty()
        val at = items.indexOfFirst { it.id == rid }
        val item = items.getOrNull(at)
        goneRepos[rid] = Int.MAX_VALUE
        data?.let { d -> d.repos?.let { r -> data = d.copy(repos = r.copy(items = r.items.filter { it.id != rid })) } }
        // 홈 레포 탭도 먼저 — 저장소로 그리면 저장소에, 아니면 서버 목록들의 공통 먼저 바꾼 것에(#581)
        val s = store?.takeIf { it.hasSessions }
        val change: Guess? = s?.dropRepo(rid)?.let(::StoreGuess) ?: rows?.dropRepo(rid)?.let(::RowGuess)
        work.launch {
            try {
                repo.deleteRepo(rid)
                goneRepos[rid] = loads + 1
                change?.done()
            } catch (e: CancellationException) {
                goneRepos.remove(rid)
                change?.undo()
                throw e
            } catch (e: ApiException) {
                goneRepos.remove(rid)
                change?.undo()
                val d = data
                val r = d?.repos
                if (item != null && r != null && r.items.none { it.id == rid }) {
                    data = d.copy(repos = r.copy(items = r.items.toMutableList().apply { add(at.coerceAtMost(size), item) }))
                }
                onError(e)
                _toasts.send(e.message.ifBlank { "레포를 빼지 못했어요. 다시 해 주세요" })
            } finally {
                busy.remove(key)
            }
        }
    }

    /**
     * 레포 관리 [추가](DV-957): `POST /api/cc/repos` — 폴더가 있는지·홈 아래인지는 서버만 알아 응답을 기다린다(레포 추가 시트와 같다).
     * 받은 레포를 이 목록 끝과 저장소에 바로 얹고 칸을 비운다. 다시 받지 않는다.
     */
    private fun addRepo() {
        val key = key("add")
        if (busy[key] == true) return
        busy[key] = true
        work.launch {
            try {
                val got = repo.addRepo(fields["path"].orEmpty(), fields["name"].orEmpty())
                store?.addRepo(got.repo)
                got.repo.id.toIntOrNull()?.let { id ->
                    data?.repos?.takeIf { r -> r.items.none { it.id == id } }?.let { r ->
                        data = data?.copy(repos = r.copy(items = r.items + repoItem(id, got.repo.name, got.repo.path), empty = null))
                    }
                }
                fields["path"] = ""
                fields["name"] = ""
                got.toast?.let { _toasts.send(it) }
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

    fun toast(message: String) {
        _toasts.trySend(message)
    }

    /** 조용히 다시 받는다(레포 추가 시트가 레포를 더한 뒤 — 예약 빈 화면이 예약 만들기로 바뀐다). */
    fun reload() {
        scope.launch { load() }
    }

    /** 누르면 할 일: 동작(op)은 [confirm]이 있으면 화면이 먼저 묻는다. 화면 열기는 스택에 쌓는다. 복사는 화면이 한다. */
    fun perform(d: ChatDo, confirmed: Boolean = false, onConfirm: (ChatDo) -> Unit = {}) {
        when {
            d.op != null -> if (d.confirm != null && !confirmed) onConfirm(d) else call(d.op!!, d.args)
            d.route != null -> run(listOf(JsonObject(mapOf(
                "type" to JsonPrimitive("navigate"),
                "route" to JsonPrimitive(d.route!!),
                "params" to JsonObject(d.params.mapValues { JsonPrimitive(it.value) }),
            ))))
        }
    }
}

/**
 * 네이티브 작은 화면(DV-804) — SDUI 화면과 같은 자리·같은 글·같은 동작:
 * 제목 바꾸기(제목 칸 · [저장] · 안내) · 세션 보관(안내 · worktree 카드 · [남기기] · [지우기] · 안내) ·
 * 레포 관리(안내 · 레포 목록[빼기] · 레포 추가 카드) · 세션 메뉴(전폭 목록).
 */
@Composable
internal fun ChatPageScreen(
    state: ChatPageState,
    invalidations: Flow<Set<String>>,
    listState: LazyListState,
    onBack: (() -> Unit)?,
    onClose: (() -> Unit)? = null,
    onFold: (() -> Unit)? = null,
    live: Boolean = true,
) {
    if (live) RunWhileStarted(state) { state.run(invalidations) }
    val d = state.data
    val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
    @Suppress("DEPRECATION")
    val clipboard = LocalClipboardManager.current
    var confirm by remember { mutableStateOf<ChatDo?>(null) }
    var addingRepo by remember { mutableStateOf(false) }
    val reposAction = LocalReposAction.current
    val perform: (ChatDo) -> Unit = { a ->
        when {
            a.copy != null -> {
                clipboard.setText(AnnotatedString(a.copy!!))
                copyNotice(a.message)?.let(state::toast)
            }
            // 예약 빈 화면의 [레포 추가]는 화면 이동 없이 레포 추가 시트(LEADER-791)
            a.opensRepoAdd() && reposAction != null -> addingRepo = true
            else -> state.perform(a) { confirm = it }
        }
    }
    LaunchedEffect(state) { state.toasts.collect { launch { snackbar.showSnackbar(it, withDismissAction = true) } } }
    ScreenScaffold(
        title = d?.title ?: "",
        loading = state.loading,
        error = state.error,
        onBack = onBack,
        leading = onFold?.let { fold -> { IconButton(onClick = fold) { Icon(MoonletIcons.PanelClose, contentDescription = "왼쪽 칸 접기") } } },
        actions = {
            d?.actions.orEmpty().forEach { a ->
                IconButton(onClick = { a.action?.let(perform) }, modifier = Modifier.testTag("page-action-${a.icon}")) {
                    Icon(MoonletIcons.named(a.icon) ?: MoonletIcons.ChevronRight, contentDescription = a.label)
                }
            }
            onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
        },
        subtitle = d?.subtitle,
    ) {
        when {
            d == null -> if (state.error == null) Box(Modifier.padding(ScreenContentPadding)) { SkeletonBody(DEFAULT_SKELETON) }
            d.off -> Column(Modifier.padding(ScreenContentPadding)) {
                EmptyState("세션 엔진이 꺼져 있어요", icon = MoonletIcons.Terminal, error = true)
            }
            else -> PageBody(d, state, listState, perform)
        }
    }
    if (addingRepo && reposAction != null) {
        RepoAddSheet(reposAction, onClose = { addingRepo = false }) { message, _ ->
            addingRepo = false
            message?.let(state::toast)
            state.reload()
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

/** 본문 줄 하나(SDUI 화면 본문 한 덩이): 좌우 화면 여백, [maxWidth]면 그 폭까지 칸 가운데. [edge]면 여백 없이(전폭 목록). */
@Composable
private fun Block(edge: Boolean = false, maxWidth: Dp? = null, content: @Composable () -> Unit) {
    val row = Modifier.fillMaxWidth().padding(horizontal = if (edge) 0.dp else Inset.PAGE)
    if (maxWidth == null) Box(row) { content() }
    else Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.TopCenter) { Box(Modifier.widthIn(max = maxWidth).then(row)) { content() } }
}

@Composable
private fun PageBody(d: ChatPage, state: ChatPageState, listState: LazyListState, perform: (ChatDo) -> Unit) {
    val barInset = LocalBottomBarInset.current
    LazyColumn(
        Modifier.fillMaxSize().bleed(ScreenSide).testTag("griffin-page"),
        state = listState,
        // 줄 간격(Space.MD — SDUI 화면 rowGap과 같다)은 spacedBy 대신 덩이 위 여백으로 준다: 전폭 목록은 줄 하나 = 항목 하나라
        // 줄 사이에는 간격이 없어야 한다(UX-161, listGroupItems)
        // 전폭 목록으로 시작하는 화면(세션 메뉴)은 SDUI처럼 위 여백 없이 — 줄 자체 위 여백이 있다
        contentPadding = if (d.menu != null) PaddingValues(bottom = barInset + 72.dp)
            else insetPadding(LocalTopBarInset.current, ScreenEdge, barInset + 72.dp),
    ) {
        val gap = Gap()
        fun block(key: String, content: @Composable () -> Unit) {
            val top = gap()
            item(key = key) { Box(Modifier.animateItem().padding(top = top)) { content() } }
        }
        d.rename?.let { r -> block("rename") { RenameBody(r, state) } }
        d.close?.let { c -> block("close") { CloseBody(c, state, perform) } }
        d.repos?.let { r -> block("repos") { ReposBody(r, state, perform) } }
        d.menu?.let { items -> block("menu") { Block(edge = true) { MenuBody(items, perform) } } }
        d.options?.let { o -> block("options") { OptionsBody(o, state) } }
        d.prompt?.let { p -> block("prompt") { PromptBody(p, state, perform) } }
        d.models?.let { m -> block("models") { ModelsBody(m, state, perform) } }
        d.schedules?.let { sc -> schedulesItems(sc, gap, { k, c -> block(k, c) }, perform) }
        d.schedule?.let { sc -> block("schedule") { ScheduleBody(sc, state, perform) } }
        d.scheduleEdit?.let { e -> block("schedule-edit") { ScheduleEditBody(e, state) } }
        d.tickets?.let { t -> ticketsItems(t, { k, c -> block(k, c) }, perform) }
        d.empty?.let { e ->
            block("empty") {
                Block {
                    EmptyState(e.title, icon = MoonletIcons.named(e.icon), button = e.button?.let { b ->
                        { MoonletButton(b.label, { b.action?.let(perform) }, icon = MoonletIcons.named(b.icon)) }
                    })
                }
            }
        }
    }
}

/** 본문 덩이 위 여백: 첫 덩이는 0, 그 뒤는 [Space.MD](예전 spacedBy와 같은 자리). */
private class Gap {
    private var n = 0
    operator fun invoke(): Dp = if (n++ == 0) 0.dp else Space.MD
}

/** 겹치지 않는 줄 key — [want]가 없거나 이미 쓴 것이면 `#<prefix>:<번호>`(LazyColumn은 key가 겹치면 죽는다). */
private fun uniqueKeys(prefix: String, wants: List<String?>): List<String> {
    val seen = HashSet<String>()
    return wants.mapIndexed { i, w -> w?.let { "$prefix:$it" }?.takeIf { seen.add(it) } ?: "#$prefix:$i" }
}

@Composable
private fun Muted(text: String, warn: Boolean = false, small: Boolean = true) = Text(
    text.keepWords(),
    style = if (small) MaterialTheme.typography.bodySmall else MaterialTheme.typography.bodyMedium,
    color = if (warn) MoonletTheme.colors.warning else MoonletTheme.colors.textMuted,
)

@Composable
private fun RenameBody(r: RenamePage, state: ChatPageState) {
    val save = { state.call("rename") }
    Block(maxWidth = FORM_WIDTH) {
        Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
            OutlinedTextField(
                value = state.fields["title"].orEmpty(),
                onValueChange = { state.fields["title"] = it },
                modifier = Modifier.fillMaxWidth().testTag("page-title"),
                label = { Text("제목") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { save() }),
            )
            MoonletButton("저장", save, icon = MoonletIcons.Check, loading = state.busy[state.key("rename")] == true)
            r.note?.let { Muted(it) }
        }
    }
}

@Composable
private fun CloseBody(c: ClosePage, state: ChatPageState, perform: (ChatDo) -> Unit) {
    Block {
        Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
            Text(c.intro.keepWords(), style = MaterialTheme.typography.bodyMedium)
            c.worktree?.let { w ->
                MoonletCard(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                        CompositionLocalProvider(LocalListRowSide provides 0.dp) {
                            ListRow(w.path, supporting = w.branch, overline = "worktree",
                                leading = { MoonletIcons.named("account_tree")?.let { Icon(it, contentDescription = null, tint = MoonletTheme.colors.textMuted) } })
                        }
                        Text(w.changes, style = MaterialTheme.typography.labelMedium,
                            color = if (w.warn) MoonletTheme.colors.warning else MoonletTheme.colors.textMuted)
                        w.files.forEach { line ->
                            Text(line, style = MaterialTheme.typography.labelSmall, fontFamily = FontFamily.Monospace,
                                color = MoonletTheme.colors.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        w.ahead?.let { Text(it, style = MaterialTheme.typography.labelMedium, color = MoonletTheme.colors.textMuted) }
                    }
                }
            }
            c.keep?.let { keep ->
                MoonletButton("보관(worktree 남기기)", { perform(keep) }, icon = MoonletIcons.named("archive"),
                    loading = state.busy[state.key(keep.op.orEmpty(), keep.args)] == true)
            }
            if (c.worktree != null) {
                val remove = c.remove
                MoonletButton("보관(worktree 지우기)", { remove?.let(perform) }, variant = ButtonVariant.OUTLINED,
                    icon = MoonletIcons.Delete, enabled = remove != null,
                    loading = remove != null && state.busy[state.key(remove.op.orEmpty(), remove.args)] == true)
            }
            c.note?.let { Muted(it, warn = c.warn) }
        }
    }
}

@Composable
private fun ReposBody(r: ReposPage, state: ChatPageState, perform: (ChatDo) -> Unit) {
    // 홈 [+ 레포 추가](add=1, LEADER-755)로 열면 '레포 추가' 카드가 보이게 내리고 '폴더 경로' 칸에 바로 쓴다
    val path = remember { FocusRequester() }
    val shown = remember { BringIntoViewRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    if (state.params["add"] == "1") LaunchedEffect(Unit) {
        withFrameNanos {} // 칸이 자리를 잡은 뒤에 포커스·스크롤한다(첫 구성 때는 아직 붙지 않았다)
        path.requestFocus()
        keyboard?.show()
        shown.bringIntoView()
    }
    Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        Block { Muted(r.intro) }
        if (r.items.isNotEmpty()) Block(edge = true) {
            ListGroup(r.items.map { item ->
                @Composable {
                    ListRow(item.name, supporting = item.detail, trailing = item.delete?.let { del ->
                        { IconButton(onClick = { perform(del) }) { Icon(MoonletIcons.Delete, contentDescription = "빼기") } }
                    }, trailingTouch = true)
                }
            })
        }
        r.empty?.let { Block { EmptyState(it, icon = MoonletIcons.named("description")) } }
        Block { SectionHeader("레포 추가") }
        Block {
            MoonletCard(Modifier.fillMaxWidth().bringIntoViewRequester(shown)) {
                Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                    OutlinedTextField(state.fields["path"].orEmpty(), { state.fields["path"] = it },
                        Modifier.fillMaxWidth().focusRequester(path).testTag("repos-path"),
                        label = { Text("폴더 경로") }, placeholder = { Text("/Users/stella/workspace/moonlet") }, singleLine = true)
                    OutlinedTextField(state.fields["name"].orEmpty(), { state.fields["name"] = it }, Modifier.fillMaxWidth(),
                        label = { Text("이름(비우면 폴더 이름)") }, singleLine = true)
                    MoonletButton("추가", { state.call("add") }, icon = MoonletIcons.named("add"), loading = state.busy[state.key("add")] == true)
                }
            }
        }
    }
}

/** 모델·effort(SDUI options_screen): 안내 · 모델 칩 · effort 칩. 칩을 고르면 두 값을 실어 options — 다음 턴부터. */
@Composable
private fun OptionsBody(o: OptionsPage, state: ChatPageState) {
    val pick = { key: String -> { value: String -> state.fields[key] = value; state.call("options") } }
    Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        o.note?.let { Block { Muted(it) } }
        Block { SectionHeader("모델") }
        Block { Chips(o.models, state.fields["model"], pick("model")) }
        Block { SectionHeader("effort(생각 깊이)") }
        Block { Chips(o.efforts, state.fields["effort"], pick("effort")) }
    }
}

/** OpenRouter 세션(SDUI options_screen의 is_chat): 모델 줄(→ 모델 고르기) · 시스템 프롬프트 칸 · [저장] · 안내(이 세션 비용). */
@Composable
private fun PromptBody(p: PromptPage, state: ChatPageState, perform: (ChatDo) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        Block { ModelLineCard(p.model, perform) }
        Block { SectionHeader("시스템 프롬프트") }
        Block {
            OutlinedTextField(state.fields["system_prompt"].orEmpty(), { state.fields["system_prompt"] = it },
                Modifier.fillMaxWidth().testTag("page-prompt"), placeholder = { Text(p.placeholder) }, minLines = 3)
        }
        Block { MoonletButton("저장", { state.call("prompt") }, icon = MoonletIcons.Check, loading = state.busy[state.key("prompt")] == true) }
        p.note?.let { Block { Muted(it) } }
    }
}

/** 모델 고르기(SDUI models_screen): 찾기 칸 + [찾기](누를 때만 묻는다) · 묶음마다 머리 + 전폭 목록(지금 것에 체크) · 빈 글 · 한도 글 · 안내. */
@Composable
private fun ModelsBody(m: ModelsPage, state: ChatPageState, perform: (ChatDo) -> Unit) {
    val search = { state.call("search") }
    Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        Block {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                OutlinedTextField(state.fields["q"].orEmpty(), { state.fields["q"] = it }, Modifier.weight(1f).testTag("page-q"),
                    placeholder = { Text(m.placeholder) }, singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { search() }))
                MoonletButton("찾기", search, variant = ButtonVariant.TONAL, icon = MoonletIcons.Search,
                    loading = state.busy[state.key("search")] == true)
            }
        }
        m.groups.forEach { g ->
            Block { SectionHeader(g.title) }
            if (g.items.isNotEmpty()) Block(edge = true) {
                ListGroup(g.items.map { row ->
                    @Composable {
                        ListRow(row.name, supporting = row.detail, onClick = row.action?.let { a -> { perform(a) } },
                            trailing = if (row.current) ({ Icon(MoonletIcons.Check, contentDescription = "지금 모델", tint = MoonletTheme.colors.accent) }) else null)
                    }
                })
            }
        }
        m.empty?.let { Block { EmptyState(it, icon = MoonletIcons.Search) } }
        m.limit?.let { Block { Text(it, style = MaterialTheme.typography.labelSmall, color = MoonletTheme.colors.textMuted) } }
        m.note?.let { Block { Muted(it) } }
    }
}

/**
 * 예약 목록(SDUI cc_schedule.schedules): 안내 · 레포 머리 + 전폭 목록(앞 시계/일시정지 · 뒤 마지막 실행 세션 버튼).
 * 줄 하나 = 목록 항목 하나(key = 예약 번호, [listGroupItems]) — 예약이 생기고 빠질 때 그 줄만 움직인다(UX-161).
 */
private fun LazyListScope.schedulesItems(
    p: SchedulesPage, gap: Gap, block: (String, @Composable () -> Unit) -> Unit, perform: (ChatDo) -> Unit,
) {
    block("schedules-intro") { Block { Muted(p.intro) } }
    val keys = uniqueKeys("sc", p.groups.flatMap { g -> g.items.map { it.action?.params?.get("id") } }).iterator()
    p.groups.forEachIndexed { gi, g ->
        g.title?.let { block("schedules-head:$gi") { Block { SectionHeader(it) } } }
        val rows = g.items.map { keys.next() to it }
        listGroupItems(rows, gap(), { it.first }) { (_, row) ->
            val c = MoonletTheme.colors
            ListRow(row.name, supporting = row.detail, onClick = row.action?.let { a -> { perform(a) } },
                leading = {
                    Icon(if (row.paused) MoonletIcons.Pause else MoonletIcons.Schedule, contentDescription = null,
                        tint = if (row.paused) c.textMuted else c.accent)
                },
                trailing = row.last?.let { last ->
                    { IconButton(onClick = { perform(last) }) { Icon(MoonletIcons.Chat, contentDescription = "마지막 실행 세션 열기") } }
                }, trailingTouch = true)
        }
    }
}

/**
 * 이 대화의 tf 지시(SDUI session_tickets): 답을 기다려요(앞 체크 · 작은 머리 · 제목 · 뒤 화살표) · 맡긴 지시 · 이어 받은 티켓(티켓 카드).
 * 줄·카드 하나 = 목록 항목 하나(key = 그 티켓) — 새 지시가 생기면 그 카드만 나타나고 아래는 밀린다(UX-161).
 * 줄 사이가 떨어진 줄·카드라 전폭 목록([listGroupItems] — 줄 사이 선, 간격 없음)이 아니라 덩이마다 위 여백을 둔다(모양 그대로).
 */
private fun LazyListScope.ticketsItems(t: TicketsPage, block: (String, @Composable () -> Unit) -> Unit, perform: (ChatDo) -> Unit) {
    if (t.waiting.isNotEmpty()) block("tickets-wait-head") { Block { SectionHeader("답을 기다려요") } }
    t.waiting.zip(uniqueKeys("tw", t.waiting.map { w -> w.action?.params?.values?.joinToString(",") })).forEach { (w, key) ->
        block(key) {
            val c = MoonletTheme.colors
            Block {
                ListRow(w.title, overline = w.overline, onClick = w.action?.let { a -> { perform(a) } },
                    leading = { Icon(MoonletIcons.TaskAlt, contentDescription = null, tint = c.accent) },
                    trailing = { Icon(MoonletIcons.ChevronRight, contentDescription = null, tint = c.textMuted) })
            }
        }
    }
    listOf(Triple("sent", "맡긴 지시", t.sent), Triple("taken", "이어 받은 티켓", t.taken)).forEach { (name, title, cards) ->
        if (cards.isNotEmpty()) block("tickets-head:$name") { Block { SectionHeader(title) } }
        cards.zip(uniqueKeys("t$name", cards.map { it.head })).forEach { (card, key) ->
            block(key) {
                Block { TfTicketCard(card.head, AnnotatedString(card.title.keepWords()), card.state, card.owner, card.action?.let { a -> { perform(a) } }) }
            }
        }
    }
}

/**
 * 예약 하나(SDUI cc_schedule.schedule_detail): 일시정지 카드 · 프롬프트 카드 · 주기·다음 실행·에이전트 줄 ·
 * [지금 한 번]·[일시정지/재개] · 실행 기록(→ 그 세션) · [예약 지우기]. 폭은 폼 화면 한도까지.
 */
@Composable
private fun ScheduleBody(p: SchedulePage, state: ChatPageState, perform: (ChatDo) -> Unit) {
    val c = MoonletTheme.colors
    val busy = { a: ChatDo? -> a != null && state.busy[state.key(a.op.orEmpty(), a.args)] == true }
    Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        p.paused?.let { note ->
            Block(maxWidth = FORM_WIDTH) {
                MoonletCard(Modifier.fillMaxWidth(), variant = CardVariant.TINTED) {
                    Row(Modifier.padding(Space.LG), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                        StatusIndicator("일시정지", "idle")
                        Text(note.keepWords(), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                    }
                }
            }
        }
        Block(maxWidth = FORM_WIDTH) { SectionHeader("프롬프트") }
        Block(maxWidth = FORM_WIDTH) {
            MoonletCard(Modifier.fillMaxWidth()) {
                Text(p.prompt.keepWords(), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(Space.LG))
            }
        }
        Block(edge = true, maxWidth = FORM_WIDTH) {
            ListGroup(p.rows.map { row ->
                @Composable {
                    ListRow(row.title, supporting = row.detail, overline = row.overline,
                        leading = MoonletIcons.named(row.icon)?.let { icon -> { Icon(icon, contentDescription = null, tint = c.textMuted) } })
                }
            })
        }
        Block(maxWidth = FORM_WIDTH) {
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                p.run?.let { run ->
                    MoonletButton("지금 한 번", { perform(run) }, Modifier.weight(1f), icon = MoonletIcons.PlayArrow, loading = busy(run))
                }
                p.pause?.let { pause ->
                    MoonletButton(pause.label, { pause.action?.let(perform) }, Modifier.weight(1f), variant = ButtonVariant.TONAL,
                        icon = MoonletIcons.named(pause.icon), loading = busy(pause.action))
                }
            }
        }
        Block(maxWidth = FORM_WIDTH) { SectionHeader(p.runsTitle) }
        if (p.runs.isNotEmpty()) Block(edge = true, maxWidth = FORM_WIDTH) {
            ListGroup(p.runs.map { run ->
                @Composable {
                    ListRow(run.title, supporting = run.detail, onClick = run.action?.let { a -> { perform(a) } },
                        trailing = { Icon(MoonletIcons.ChevronRight, contentDescription = null, tint = c.textMuted) })
                }
            })
        }
        p.runsEmpty?.let { Block(maxWidth = FORM_WIDTH) { Muted(it) } }
        p.delete?.let { del ->
            Block(maxWidth = FORM_WIDTH) {
                MoonletButton("예약 지우기", { perform(del) }, variant = ButtonVariant.DANGER, icon = MoonletIcons.Delete, loading = busy(del))
            }
        }
    }
}

/**
 * 예약 만들기·고치기(SDUI cc_schedule.edit_screen, 무엇을 → 언제 → 누가): 레포 칩(만들 때만) · 이름 · 프롬프트 · 언제 칩 ·
 * 프리셋마다 고를 것(요일·날짜·간격 / 시각 줄 → 시트 / cron 칸) · 다음 실행 카드 · 누가 칩 · 모델·노력 줄(→ 시트) · [저장].
 * 칩을 고르면(시트는 [확인]) 지금 칸 값으로 다시 받는다([ChatPageState.refresh] — SDUI 액션 preview). 폭은 폼 화면 한도까지.
 */
@Composable
private fun ScheduleEditBody(e: ScheduleEditPage, state: ChatPageState) {
    val c = MoonletTheme.colors
    val f = state.fields
    val preview = { state.refresh() }
    val pick = { key: String -> { value: String -> f[key] = value; preview() } }
    var sheet by remember { mutableStateOf<String?>(null) }
    Column(verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        e.repos?.let { repos ->
            Field {
                Column(verticalArrangement = Arrangement.spacedBy(Space.XS)) {
                    SectionHeader("레포")
                    Chips(repos, f["repo"]) { f["repo"] = it }
                }
            }
        }
        Field {
            OutlinedTextField(f["name"].orEmpty(), { f["name"] = it }, Modifier.fillMaxWidth().testTag("page-name"),
                label = { Text("이름") }, placeholder = { Text(e.namePlaceholder) }, singleLine = true)
        }
        Field {
            OutlinedTextField(f["prompt"].orEmpty(), { f["prompt"] = it }, Modifier.fillMaxWidth().testTag("page-prompt"),
                label = { Text("프롬프트") }, placeholder = { Text(e.promptPlaceholder) }, minLines = 3)
        }
        Field { SectionHeader("언제") }
        Field { Chips(e.kinds, f["kind"], pick("kind")) }
        e.days?.let { days ->
            Field { SectionHeader("요일") }
            Field {
                MultiChips(days, state.lists["days"].orEmpty()) { state.lists["days"] = it; preview() }
            }
        }
        e.domNote?.let { note ->
            Field { SectionHeader("날짜") }
            Field {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                    OutlinedTextField(f["dom"].orEmpty(), { f["dom"] = it }, Modifier.weight(1f), singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done),
                        keyboardActions = KeyboardActions(onDone = { preview() }))
                    Text("일", style = MaterialTheme.typography.bodyMedium)
                }
            }
            Field { Text(note.keepWords(), style = MaterialTheme.typography.labelSmall, color = c.textMuted) }
        }
        e.everyH?.let { Field { SectionHeader("간격") }; Field { Chips(it, f["every_h"], pick("every_h")) } }
        e.everyM?.let { Field { SectionHeader("간격") }; Field { Chips(it, f["every_m"], pick("every_m")) } }
        e.time?.let { t -> Block(edge = true, maxWidth = FORM_WIDTH) { ListGroup(listOf(@Composable { PickRow(t.label, t.value, MoonletIcons.Schedule) { sheet = "time" } })) } }
        e.cron?.let { cron ->
            Field {
                OutlinedTextField(f["cron"].orEmpty(), { f["cron"] = it }, Modifier.fillMaxWidth(), label = { Text(cron.label) },
                    placeholder = { Text(cron.placeholder) }, singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done), keyboardActions = KeyboardActions(onDone = { preview() }))
            }
            cron.note?.let { Field { Text(it.keepWords(), style = MaterialTheme.typography.labelSmall, color = c.textMuted) } }
            Field { MoonletButton("미리보기", preview, variant = ButtonVariant.TEXT, icon = MoonletIcons.Refresh) }
        }
        Field { PreviewCard(e.preview) }
        Field { SectionHeader("누가 돌릴까요") }
        e.agents?.let { agents ->
            Field {
                Chips(agents, f["backend"]) { f["backend"] = it; state.refresh(JsonObject(mapOf("agent" to JsonPrimitive("1")))) }
            }
        }
        e.modelNone?.let { Field { Muted(it) } }
        e.model?.let { m -> Block(edge = true, maxWidth = FORM_WIDTH) { ListGroup(listOf(@Composable { PickRow(m.label, m.value, MoonletIcons.Chat) { sheet = "model" } })) } }
        Field {
            MoonletButton(e.save, { state.call("save") }, Modifier.fillMaxWidth(), icon = MoonletIcons.Check,
                loading = state.busy[state.key("save")] == true)
        }
    }
    val close = { sheet = null }
    val confirm = { sheet = null; preview() }
    when (sheet) {
        "time" -> e.time?.let { t ->
            BottomSheet(close) {
                SheetFrame(t.label, close) {
                    t.h12s?.let { h12s ->
                        Segmented(listOf("am" to "오전", "pm" to "오후"), f["ampm"], onSelect = { f["ampm"] = it }, modifier = Modifier.fillMaxWidth())
                        SectionHeader("시")
                        Chips(h12s, f["h12"]) { f["h12"] = it }
                        SectionHeader("분")
                    }
                    Chips(t.minutes, f["minute"]) { f["minute"] = it }
                    MoonletButton("확인", confirm, Modifier.fillMaxWidth())
                }
            }
        }
        "model" -> e.model?.let { m ->
            BottomSheet(close) {
                SheetFrame("모델", close) {
                    m.models?.let { SectionHeader("모델"); Chips(it, f["model"]) { v -> f["model"] = v } }
                    if (m.models == null) m.field?.let { fl ->
                        OutlinedTextField(f["model"].orEmpty(), { f["model"] = it }, Modifier.fillMaxWidth(), label = { Text(fl.label) },
                            placeholder = { Text(fl.placeholder) }, singleLine = true)
                    }
                    m.efforts?.let { SectionHeader("노력(생각 깊이)"); Chips(it, f["effort"]) { v -> f["effort"] = v } }
                    m.effortNote?.let { Text(it.keepWords(), style = MaterialTheme.typography.labelSmall, color = c.textMuted) }
                    MoonletButton("확인", confirm, Modifier.fillMaxWidth())
                }
            }
        }
    }
}

/** 폼 화면의 본문 줄(폭은 폼 화면 한도까지). */
@Composable
private fun Field(content: @Composable () -> Unit) = Block(maxWidth = FORM_WIDTH, content = content)

/** 한 줄 요약('시각 · 오전 9:00 >', SDUI pick_row) — 누르면 고르는 칩이 든 시트. */
@Composable
private fun PickRow(label: String, value: String, icon: ImageVector, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    ListRow(value, overline = label, onClick = onClick,
        leading = { Icon(icon, contentDescription = null, tint = c.textMuted) },
        trailing = { Icon(MoonletIcons.ChevronRight, contentDescription = null, tint = c.textMuted) })
}

/** 여럿 고르는 칩 묶음(SDUI chips multi — 예약 요일). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun MultiChips(choices: List<Choice>, selected: List<String>, onChange: (List<String>) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        choices.forEach { ch ->
            val on = ch.id in selected
            MoonletChip(selected = on, onClick = { onChange(if (on) selected - ch.id else selected + ch.id) }, label = ch.label)
        }
    }
}

/** 다음 실행 카드(SDUI cc_schedule.preview_card): 틀린 cron은 빨간 글 · 빈 cron은 안내 · 아니면 주기 · 다음 실행 · 잦음 경고. */
@Composable
private fun PreviewCard(p: EditPreview) {
    val c = MoonletTheme.colors
    val small = MaterialTheme.typography.bodySmall
    val (variant, body) = when {
        p.error != null -> (if (p.outlined) CardVariant.OUTLINED else CardVariant.FILLED) to @Composable { Text(p.error!!.keepWords(), style = small, color = MaterialTheme.colorScheme.error) }
        p.hint != null -> CardVariant.OUTLINED to @Composable { Text(p.hint!!.keepWords(), style = small, color = c.textMuted) }
        else -> CardVariant.TINTED to @Composable {
            Text(p.title.orEmpty(), style = MaterialTheme.typography.titleMedium)
            p.detail?.let { Text(it.keepWords(), style = small, color = c.textMuted) }
            p.warn?.let { Text(it.keepWords(), style = small, color = c.warning) }
        }
    }
    MoonletCard(Modifier.fillMaxWidth(), variant = variant) {
        Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.XS)) { body() }
    }
}

/** 세션 메뉴(SDUI list_group + icon_item): 원형 면 아이콘 · 제목 · 부제. */
@Composable
private fun MenuBody(items: List<SheetItem>, perform: (ChatDo) -> Unit) {
    ListGroup(items.map { item ->
        @Composable {
            ListRow(item.title, supporting = item.note, onClick = item.action?.let { a -> { perform(a) } },
                leading = MoonletIcons.named(item.icon)?.let { icon ->
                    {
                        Box(Modifier.background(MaterialTheme.colorScheme.surfaceContainerHigh, CircleShape).padding(Space.SM)) {
                            Icon(icon, contentDescription = null, tint = MoonletTheme.colors.text, modifier = Modifier.size(IconSize.L))
                        }
                    }
                })
        }
    })
}
