package com.stellaforge.moonlet.ui.chat

import androidx.compose.runtime.Immutable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.chat.ChatBackend
import com.stellaforge.moonlet.core.chat.ChatFile
import com.stellaforge.moonlet.core.chat.ChatFileRef
import com.stellaforge.moonlet.core.chat.toArgs
import com.stellaforge.moonlet.core.chat.ChatMessage
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.ComposerSpec
import com.stellaforge.moonlet.core.chat.ChatCache
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatHead
import com.stellaforge.moonlet.core.chat.ChatLocal
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.LiveJob
import com.stellaforge.moonlet.core.chat.LiveTurn
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.sdui.PickedImage
import com.stellaforge.moonlet.ui.sdui.composerLinks
import kotlin.random.Random
import kotlin.time.Clock
import kotlin.time.ExperimentalTime
import kotlin.time.TimeMark
import kotlin.time.TimeSource
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 화면이 할 일(알림·복사·화면 열기·뒤로). 상태가 낸다 — 띄우는 것은 화면 틀이 한다. */
internal sealed interface ChatSessionEvent {
    data class Toast(val message: String, val undoLabel: String? = null, val undo: ChatDo? = null) : ChatSessionEvent
    data class Copy(val text: String, val message: String?) : ChatSessionEvent
    data class Open(val route: String, val params: Map<String, String>) : ChatSessionEvent
    data class OpenUrl(val url: String) : ChatSessionEvent
    data object Back : ChatSessionEvent
}

/** 보내자마자 띄운 말풍선의 key 머리 — 서버 줄 key와 겹치지 않는 글자. */
internal const val PENDING_PREFIX = "#sending:"

/**
 * 기기에 둔 스크롤 자리(LEADER-724 3): 보이던 첫 대화 줄([anchor])과 그 줄 위끝에서 내려 본 양(px).
 * [end]는 맨 아래에서 떠났을 때 마지막으로 보인 줄 — 그 뒤에 새 줄이 없으면 맨 아래로, 있으면 [anchor] 자리로 연다(LEADER-886).
 */
internal data class ScrollSpot(val anchor: String, val offset: Int, val end: String? = null)

private fun ChatLocal.spot(): ScrollSpot? = anchor?.let { ScrollSpot(it, offset, end) }

/** 입력창에 쓰던 것(글·지시·지시 칸 열림·첨부) — [✎ 수정] 동안 따로 둔다. */
internal data class Draft(val text: TextFieldValue, val ooc: TextFieldValue, val oocOpen: Boolean, val files: List<ComposerFile>)

/**
 * 갈라 낸 롤플레이(AR-67 단계 ④, DV-14883)의 입력창에 처음 채울 말 — 새 대화 화면이 처음 만들어질 때 한 번 꺼낸다.
 * 기기에 두지 않는다(메모리만): 한 번 채운 뒤에는 입력창 글이 지금처럼 [ChatLocal.draft]로 남는다.
 */
internal object ChatPrefill {
    private val pending = mutableMapOf<Int, Pair<String, String>>()

    fun put(sid: Int, text: String, ooc: String) {
        pending[sid] = text to ooc
    }

    fun take(sid: Int): Pair<String, String>? = pending.remove(sid)
}

/** 고치는 내 말(LEADER-1228): 서버 이벤트 번호 [seq] · 대화 줄 [key](테두리·흐림 기준) · 수정 전에 쓰던 것 [saved]. */
internal data class EditTarget(val seq: Int, val key: String, val saved: Draft)

/** 이미 보낸 첨부의 형식(되살린 첨부 칩 아이콘·보낼 때 이름표). 사진이면 image/<확장자>. */
private fun ChatFile.mime(): String = if (image) "image/${kind.lowercase()}" else "application/octet-stream"

/**
 * 보내기를 누른 내 말(LEADER-724 1). [accepted]는 서버가 받아들인 때의 받기 번호 — 그 뒤에 시작한 받기가 끝나면 서버의 내 말 줄(또는 대기 말풍선)이
 * 대신하므로 걷는다. [failed]면 보내지 못해 [다시 보내기]를 붙인다.
 * [queued]면 답하는 중에 보낸 글이라 대화가 아니라 입력창 위 대기열에 띄운다(LEADER-730, SDUI와 같다). 보내지 못하면 대화 쪽 실패 말풍선으로 내려온다.
 */
@Immutable
internal data class PendingSend(
    val key: String,
    val text: String,
    val files: List<ComposerFile>,
    val failed: Boolean = false,
    val accepted: Int? = null,
    val queued: Boolean = false,
    /** 말풍선 바로 위 시간 구분선 글 — 서버가 이 말 앞에 넣을 구분선을 미리 그린다([sendDivider], LEADER-780). 없으면 null. */
    val divider: String? = null,
    /** 롤플레이 OOC 지시(UX-371) — 대사와 따로 보낸다. 없으면 "". */
    val ooc: String = "",
) {
    /** 대기열에 띄우는 말풍선인가(대화 목록·맨 위 붙이기에서 뺀다). */
    val inQueue get() = queued && !failed

    /** send에 실어 보내는 id(LEADER-775). 서버는 같은 id를 한 번만 받고 그 줄(대화·대기열)에 실어 돌려준다. */
    val cid get() = key.removePrefix(PENDING_PREFIX)

    /** 미리 그린 시간 구분선 줄의 key. */
    val dividerKey get() = "$key:time"

    /** 맨 위에 붙일 줄 — 구분선이 있으면 그 줄(서버 줄로 넘어갈 때 구분선 + 내 말이 같은 자리에 그대로). */
    val pinKey get() = if (divider != null) dividerKey else key
}

/**
 * 지금 보낼 내 말 앞에 서버가 시간 구분선을 넣을지(cc_view chat(): 앞 이벤트와 30분 넘게 벌어짐 · 날이 바뀜 · 첫 말) — 넣으면 그 글.
 * 글은 서버 time_label과 같다. 보내는 말은 늘 오늘이라 "오후 3:12"꼴이다. 날짜는 서버와 같이 한국 시간으로 본다(가족이 모두 한국, [MessageTime]).
 * [lastAt]을 모르는 옛 서버 데이터(대화가 있는데 null)는 구분선을 그리지 않는다(지금과 같다).
 * 시계가 몇 초 어긋나 서버와 판단이 다르면 지금처럼 서버 줄이 올 때 한 번 맞춘다.
 */
internal fun sendDivider(v: ChatView?, nowSec: Double): String? {
    v ?: return null
    val last = v.lastAt
    if (last == null && v.items.isNotEmpty()) return null
    if (last != null && nowSec - last <= DIVIDER_GAP_SECONDS && kstDay(nowSec) == kstDay(last)) return null
    val minutes = (((nowSec + KST_SECONDS) / 60).toLong()).mod(24 * 60L)
    val hour = (minutes / 60).toInt()
    return "${if (hour < 12) "오전" else "오후"} ${if (hour % 12 == 0) 12 else hour % 12}:${(minutes % 60).toString().padStart(2, '0')}"
}

private fun kstDay(sec: Double): Long = (sec.toLong() + KST_SECONDS).floorDiv(86_400L)

@OptIn(ExperimentalTime::class)
private fun epochSeconds(): Double = Clock.System.now().toEpochMilliseconds() / 1000.0

private const val KST_SECONDS = 9 * 3600

/** 서버 GAP_SECONDS(ui/screens/cc.py) — 내 말 사이가 이만큼 넘게 벌어지면 구분선. */
private const val DIVIDER_GAP_SECONDS = 30 * 60

/**
 * 새 세션 화면에서 첫 메시지를 보내 연 대화가 첫 프레임부터 그릴 것(LEADER-741): 보낸 말풍선 · 상단 바 글 · 입력창 모양 · 입력창 포커스.
 * 서버 데이터가 오기 전에도 뼈대 없이 새 세션 화면과 같은 자리에 같은 것이 보이게 한다.
 */
@Immutable
internal data class ChatHandoff(
    val sent: PendingSend,
    val title: String,
    val subtitle: String?,
    val composer: ComposerSpec,
    val focused: Boolean,
)

/**
 * 네이티브 그리핀 대화 화면 하나의 상태(LEADER-704). 화면 스택의 그 화면(UiEntry)에 붙어 있어 다른 탭에 갔다 와도 쓰던 글·붙인 파일이 남는다.
 * 데이터는 [repo]의 대화 데이터(서버 cc_view.py), 갱신은 SDUI와 같은 웹소켓 ui 주제 알림([invalidations]) + (끊겼을 때만) 데이터의 refresh(초)다.
 * 동작은 서버의 같은 액션(op)을 부른다. 결과를 아는 동작은 누르자마자 바꾸고 응답의 바뀐 상태로 맞춘다 — 실패하면 되돌린다([op], DV-1080).
 * [cache]가 있으면 쓰던 글·스크롤 자리·펼친 도구 묶음·마지막 대화를 기기에 두고, 새로 만들 때 그것부터 보인다(LEADER-724 3).
 * 서버와는 공통 채팅 계약([ChatBackend], #584)으로만 이야기한다 — 그리핀이 아닌 기능도 제 adapter로 같은 대화 상태·화면을 쓴다.
 * [cache]는 그 기능의 공간([ChatBackend.space])으로 연 것을 준다.
 */
@Stable
internal class ChatSession(
    private val repo: ChatBackend,
    val sid: Int,
    private val scope: CoroutineScope,
    private val onError: (ApiException) -> Unit = {},
    /** 이 화면을 연 로그인 세대의 기기 기억(#580) — 로그아웃 뒤에는 읽기가 비고 쓰기를 버린다. */
    private val cache: ChatCache.Handle? = null,
    /** 지금 시각(epoch 초) — 보낼 때 시간 구분선을 그릴지 본다([sendDivider]). 시험이 바꾼다. */
    private val now: () -> Double = ::epochSeconds,
    /** 이미 누른 서버 동작(보내기·op)의 수명(메뉴 스택) — 화면이 빠져도 응답까지 둔다. 조회·파일 맡기기는 [scope](화면 수명), #582. */
    private val work: CoroutineScope = scope,
    /**
     * 웹소켓 연결 상태(DV-1080). 붙어 있으면 데이터의 refresh(턴 중 5초·엔진 끊김 3초) 폴링을 하지 않는다 — 갱신은 알림으로 온다.
     * null이면(모름) 지금처럼 폴링한다.
     */
    private val connection: StateFlow<ConnectionState>? = null,
) {
    // 화면(컴포지션) 안에서 만들어지니 메모리에 있는 것만 본다. 디스크는 [restore]가 화면 밖에서 읽는다(#585)
    private var local: ChatLocal = cache?.local(sid) ?: ChatLocal()

    /**
     * 보이는 대화 = 서버에서 받은 마지막 대화([server])에 누른 동작이 먼저 바꾼 것([guesses])을 누른 순서로 얹은 것(DV-1080).
     * 처음엔 기기에 둔 마지막 대화(있으면) — 화면을 열자마자 보이고, 받으면 바뀐 것만 이어 붙인다(LEADER-724 3).
     */
    var view by mutableStateOf<ChatView?>(cache?.view(sid))
        private set

    /** 서버에서 받은 마지막 대화(먼저 바꾼 것 없이). */
    private var server: ChatView? = view

    /**
     * 누른 동작 하나가 먼저 바꾼 것(DV-1080 — 누르자마자 반영, 실패하면 되돌림). 응답 전에는 [until] = MAX라 어떤 받기가 와도 얹는다.
     * 응답이 오면 [change]는 응답의 바뀐 상태로 바뀌고, 그 뒤에 시작한 받기(차례 ≥ [until])가 끝나면 서버를 따른다 —
     * 그 전에 시작한 받기(옛 상태)가 늦게 와도 덮지 않는다.
     */
    private class Pressed(var change: (ChatView) -> ChatView, var until: Int = Int.MAX_VALUE)

    private val guesses = mutableListOf<Pressed>()

    /** 이 기기에서 보낸 입력어 추천(LEADER-973). 서버가 지운 화면을 받기 전까지 같은 추천을 다시 보이지 않는다 — 보낸 뒤 빈 입력창에 또 떠 두 번 보내지 않게. */
    private var spent by mutableStateOf<String?>(null)

    /** 빈 입력창에 흐린 글로 보일 입력어 추천(UX-267 A안) — 보일 조건은 서버가 정한다. */
    val suggestion: String? get() = view?.composer?.suggestion?.takeIf { it != spent }

    private fun reshow() {
        view = server?.let { s -> guesses.fold(s) { v, g -> g.change(v) } }
    }

    /** 지금 턴 답 글에서 보인 글자 수([LiveRows]가 적는다). */
    internal var liveShown = 0

    /**
     * 흘리던 지금 턴 답 글이 끝나 답 줄로 옮겨 간 그 줄 key와, 옮길 때 보이던 글자 수(DV-1101). 그 줄은 거기서부터 이어 흐른다 —
     * 서버가 마지막 0.5~1.5초에 쓴 글을 지금 턴으로 주지 못하고 답 줄에 한꺼번에 실어도 툭 붙지 않게.
     */
    var handoff by mutableStateOf<Pair<String, Int>?>(null)
        private set

    /** 옮겨 온 답 줄 [key]가 다 흘렀다. */
    fun handoffDone(key: String) {
        if (handoff?.first == key) handoff = null
    }

    /**
     * 지금 턴 경과 글([ticking])마다 서버 값(tpl·elapsed)과 그 값을 받은 시각(단조 시계). 줄 밖에 두어, 스크롤로 지금 턴 줄이
     * 버려졌다 다시 만들어져도 받은 시각부터 이어 센다(DV-22136 — 줄 안 remember만 쓰면 서버가 준 elapsed로 되돌아갔다).
     * 키는 상태 줄 [TICK_STATUS] · 작업 줄 [tickKey]. 값이 바뀐 줄만 새로 재고, 사라진 줄은 지운다(다음 턴이 옛 시각을 물려받지 않게).
     */
    private val ticks = HashMap<String, Triple<String, Int, TimeMark>>()

    private fun markTicks(live: LiveTurn?) {
        val now = HashMap<String, Pair<String, Int>>()
        fun put(key: String, tpl: String?, elapsed: Int?) {
            if (tpl != null && elapsed != null) now[key] = tpl to elapsed
        }
        live?.status?.let { put(TICK_STATUS, it.tpl, it.elapsed) }
        live?.jobs?.forEach { put(tickKey(it), it.tpl, it.elapsed) }
        ticks.keys.retainAll(now.keys)
        now.forEach { (k, v) ->
            val old = ticks[k]
            if (old == null || old.first != v.first || old.second != v.second) ticks[k] = Triple(v.first, v.second, TimeSource.Monotonic.markNow())
        }
    }

    /** [key] 경과 글의 서버 값([tpl]·[elapsed])을 받은 시각. 아직 못 쟀으면(처음 화면이 캐시 등) 지금 잰다. */
    internal fun tickSince(key: String, tpl: String, elapsed: Int): TimeMark {
        val old = ticks[key]
        if (old != null && old.first == tpl && old.second == elapsed) return old.third
        return TimeSource.Monotonic.markNow().also { ticks[key] = Triple(tpl, elapsed, it) }
    }

    private fun showServer(next: ChatView?) {
        val before = server
        // 지금 턴 줄이 화면에 없어 보인 글자를 모르면(0) 옮기지 않는다 — 답 줄은 바로 다 보인다
        if (before != null && before.live?.doc.orEmpty().isNotEmpty() && next != null && next.live?.doc.orEmpty().isEmpty() && liveShown > 0) {
            val old = before.items.mapTo(HashSet()) { it.key }
            next.items.firstOrNull { it.type == "answer" && it.key !in old }?.let { handoff = it.key to liveShown }
            liveShown = 0
        }
        markTicks(next?.live)
        server = next
        if (next?.composer?.suggestion == null) spent = null // 서버가 보낸 추천을 지웠다 — 다음 턴 추천은 다시 보인다
        reshow()
    }

    /**
     * 제목 바꾸기로 먼저 바꾼 제목과 받기 차례(DV-957). 이 차례부터 시작한 받기나 그 제목이 실린 받기가 오면 서버 제목을 따른다 —
     * 그 전에 시작한 받기(옛 제목)가 늦게 와도 덮지 않는다.
     */
    private var titled by mutableStateOf<Pair<String, Int>?>(null)

    /** 상단 바 제목. */
    val title: String? get() = titled?.first ?: view?.title

    /** 제목을 먼저 [t]로(제목 바꾸기 [저장]). 서버가 끝나면 [Guess.settle](다듬은 제목), 실패하면 [Guess.undo]. */
    fun retitle(t: String): Guess {
        titled = t to Int.MAX_VALUE
        return object : Guess {
            override fun done() = settle(null)

            override fun undo() {
                if (titled?.first == t) titled = null
            }

            override fun settle(title: String?) {
                if (titled?.first == t) titled = (title ?: t) to fetches + 1
            }
        }
    }

    /** 보관을 돌아갈 목록에 맡긴다(대화 [⋮] 보관하기 — 목록 [⋮]·밀어서 보관과 같은 길, DV-957). 맡겼으면 true. 화면 스택이 준다. */
    var archiveVia: ((JsonObject) -> Boolean)? = null

    /** 보이는 대화가 기기에 둔 것이고 아직 서버에서 받지 못했다. 그동안 상단 바에 받는 중을 보인다. */
    var stale by mutableStateOf(view != null)
        private set
    var error by mutableStateOf<String?>(null)
        private set
    var loading by mutableStateOf(false)
        private set

    /** 받은 대화 쪽수(한 쪽 30개 이벤트, 서버 PAGE). [이전 보기]가 하나씩 늘린다. */
    var pages by mutableStateOf(view?.pages ?: 1)
        private set

    /** [이전 보기]로 옛 대화를 받는 중. */
    var loadingMore by mutableStateOf(false)
        private set

    private var typed by mutableStateOf(TextFieldValue(local.draft, TextRange(local.draft.length)))

    /** 입력창 글(커서까지). 다시 받아도 그대로 — 쓰던 글은 사람의 것이다. 글이 바뀌면 기기에 둔다(앱을 껐다 켜도 남게, LEADER-724 3). */
    var text: TextFieldValue
        get() = typed
        set(value) {
            val changed = value.text != typed.text
            typed = value
            if (changed) keep(local.copy(draft = value.text))
        }

    /** 입력창에 붙인 파일 — 맡기는 곳만 이 대화의 upload op(공통 첨부 상태, #584). */
    private val attachments = ChatAttachments(
        scope,
        upload = { file ->
            repo.upload(sid, file)?.let { buildJsonObject { put("file_id", JsonPrimitive(it.fileId)); put("name", JsonPrimitive(it.name)) } }
        },
        onFail = { name, e ->
            onError(e)
            _events.send(ChatSessionEvent.Toast("$name: ${e.message}"))
        },
    )

    /** 입력창에 붙인 파일(하나씩 맡기는 중이면 uploading). */
    val files get() = attachments.files

    /**
     * 결정 답하기 입력창에 붙인 그림·동영상(LEADER-920) — 대화에 보낼 파일과 따로, tf 답 자리에 맡긴다(op tf_upload).
     * 결정 하나씩 답하므로 한 벌이다. 답하면 비운다.
     */
    private val tfAttachments = ChatAttachments(
        scope,
        upload = { file -> repo.op(sid, "tf_upload", buildJsonObject { put("file", file) }).file?.let {
            buildJsonObject { put("file_id", JsonPrimitive(it.fileId)); put("name", JsonPrimitive(it.name)) }
        } },
        onFail = { name, e ->
            onError(e)
            _events.send(ChatSessionEvent.Toast("$name: ${e.message}"))
        },
    )
    val tfFiles get() = tfAttachments.files
    fun tfAttach(picked: List<PickedImage>, max: Int, chunk: Int?) = tfAttachments.pick(picked, max, chunk)
    fun tfRemoveFile(index: Int) = tfAttachments.remove(index)

    /** X로 닫은 결정 답하기 입력창(티켓 번호). 결정은 열린 채 — 대화 안 결정 기록을 누르면 다시 연다(LEADER-920). */
    val tfClosed = mutableStateListOf<String>()

    /**
     * 결정에 답한다(LEADER-920): 칩이면 그 [choice], ↑면 서버가 준 free 답. 글(drafts["tfnote_<티켓>"])과 붙인 파일(맡긴 id)이 함께 간다.
     * 다 올라가기 전에는 보내지 않는다. 답하면 글·파일을 비운다.
     */
    fun tfAnswer(item: ChatItem, choice: String) {
        if (tfAttachments.files.any { it.uploading }) return
        val key = "tfnote_${item.ticket}"
        val files = tfAttachments.files.mapNotNull { f -> f.fileId?.let { buildJsonObject { put("file_id", JsonPrimitive(it)); put("name", JsonPrimitive(f.name)) } } }
        val args = buildJsonObject {
            put("node", JsonPrimitive(item.node)); put("ticket", JsonPrimitive(item.ticket)); put("choice", JsonPrimitive(choice))
            put("note", JsonPrimitive(drafts[key].orEmpty())); put("files", JsonArray(files))
        }
        op("tf_answer", args) { drafts.remove(key); tfAttachments.take() }
    }

    /** 보내는 중(보내기 자리가 로딩). */
    var sending by mutableStateOf(false)
        private set

    /** 롤플레이 OOC 지시 글(UX-371) — 대사([text])와 따로 한 메시지에 실려 간다. 보내면 비운다. */
    var ooc by mutableStateOf(TextFieldValue(""))

    /** 지시 칸이 열려 있나(OOC 칩을 켰거나 지시 글이 남아 있음). 보내면 닫는다. */
    var oocOpen by mutableStateOf(false)

    init {
        // 갈라 낸 롤플레이(DV-14883): 갈라 낸 그 말을 입력창에 채워 둔다(보내지 않음 — [✎ 수정]과 같은 꼴, 대사·지시 칸)
        ChatPrefill.take(sid)?.let { (body, note) ->
            text = TextFieldValue(body, TextRange(body.length))
            ooc = TextFieldValue(note, TextRange(note.length))
            oocOpen = note.isNotEmpty()
        }
    }

    /** 누른 동작의 이름+인자 → 응답을 기다리는 중. 그동안 같은 버튼을 또 누르면 무시한다(DV-151과 같은 이유). */
    val busy = mutableStateMapOf<String, Boolean>()

    /** 결정 카드 코멘트·직접 쓰기 답처럼 카드 안에 쓰는 글(칸 이름 → 글). */
    val drafts = mutableStateMapOf<String, String>()

    private val _events = Channel<ChatSessionEvent>(Channel.BUFFERED)
    val events: Flow<ChatSessionEvent> = _events.receiveAsFlow()

    /** 보내자마자 띄운 내 말(LEADER-724 1). 서버가 받은 뒤 새로 받은 데이터에 실리면 걷는다. */
    val pending = mutableStateListOf<PendingSend>()

    /** 펼친 도구 묶음(줄 key, LEADER-724 2). 목록 밖으로 스크롤됐다 돌아와도·다시 받아도·다른 탭에 갔다 와도·앱을 껐다 켜도(3) 펼친 채로 둔다. */
    val unfolded = mutableStateMapOf<String, Boolean>().apply { local.unfolded.forEach { put(it, true) } }

    /** 대화 안 찾기(LEADER-724 3). 화면에 붙여 다른 탭에 갔다 와도 찾던 그대로다. */
    val find = ChatFind()

    /** 이 세션을 마지막으로 볼 때의 스크롤 자리(옛 기억으로 맨 아래였으면 null). 화면이 처음 한 번 꺼내 그 자리로 간다. */
    private var restoreAt: ScrollSpot? = local.spot()

    /** 서버에서 받기를 마친 횟수. 돌아온 화면이 새 답을 받은 뒤 자리를 맞추려고 본다(LEADER-886). */
    var fresh by mutableStateOf(0)
        private set

    /** 입력창에 포커스를 달라는 횟수([quote]가 올린다). 화면은 바뀔 때마다 입력창을 고른다. */
    var focusAsks by mutableStateOf(0)
        private set

    private val wake = Channel<Unit>(Channel.CONFLATED)

    /** 한 번에 하나만 받는다. 받는 중에 또 부르면 다음 한 번으로 모은다 — 알림·보내기·동작이 겹쳐 같은 순간 서너 번 받던 것(11-11 로그). */
    private val fetching = Mutex()
    private var queued: CompletableDeferred<Unit>? = null
    private var fetches = 0
    private var wantFull = false

    /**
     * 데이터를 받는다. [quiet]면 로딩 표시 없이(배경 갱신). 실패해도 보던 데이터는 둔다(#300).
     * 처음과 [full]·쪽수가 바뀐 때만 전체를, 그 밖에는 받은 seq 뒤로 바뀐 줄만 받아 붙인다(LEADER-724 1, 서버 DV-782).
     */
    suspend fun load(quiet: Boolean = true, full: Boolean = false) {
        if (full) wantFull = true
        queued?.let { return it.await() } // 줄 선 받기가 이 부름도 대신한다(그것이 시작하기 전이라 그 뒤 바뀐 것까지 받는다)
        val mine = CompletableDeferred<Unit>().also { queued = it }
        try {
            fetching.withLock {
                if (queued === mine) queued = null
                fetch(quiet)
            }
        } finally {
            if (queued === mine) queued = null
            mine.complete(Unit)
        }
    }

    private suspend fun fetch(quiet: Boolean) {
        if (!quiet) loading = true
        val id = ++fetches
        try {
            val old = view
            // 기기에 둔 답 복사 줄에 참조 주소가 없으면(LEADER-754 앞 서버가 준 것) 한 번 전체로 받아 [인용]이 보이게 한다
            val noRefs = old?.items?.any { it.type == "copy" && it.text != null && it.url == null } == true
            val since = old?.seq?.takeIf { !wantFull && !noRefs && it > 0 && old.pages == pages && !old.offline }
            val got = if (since == null) repo.view(sid, pages, null) else repo.view(sid, pages, since, old?.have().orEmpty())
            val merged = got.mergedInto(old) ?: repo.view(sid, pages) // 앱에 없는 줄이 "같음"으로 왔다 — 전체로 맞춘다
            guesses.removeAll { id >= it.until } // 응답 뒤에 시작한 받기 — 서버가 그 동작을 이미 담았다
            showServer(merged)
            if (since == null) wantFull = false
            error = null
            stale = false
            fresh++
            cache?.putView(sid, merged)
            titled?.let { (t, after) -> if (id >= after || view?.title == t) titled = null }
            // 서버 줄에 내 말풍선 id가 실렸으면 바로 걷는다 — 응답을 잃어 "보내지 못했어요"가 된 것도(LEADER-775).
            // cid를 안 싣는 옛 서버에서는 받아들인 뒤 시작한 받기가 끝나면 걷는다(LEADER-724 1)
            val landed = view?.let { v -> v.items.mapNotNull { it.cid } + v.waiting?.items.orEmpty().mapNotNull { it.cid } }.orEmpty().toSet()
            pending.removeAll { it.cid in landed || it.accepted != null && it.accepted < id }
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            onError(e)
            if (view == null) error = e.message
        } finally {
            if (!quiet) loading = false
        }
    }

    /**
     * 화면이 보이는 동안 돈다: 처음 받고, 지금 화면 주제의 갱신 알림이 오면(또는 [ServerUiRepository.ALL_TOPICS]) 다시 받는다.
     * 데이터가 refresh(초)를 주면 웹소켓이 끊겨 있는 동안만 알림 없이도 다시 받는다(DV-1080 — 붙어 있으면 알림이 온다). 알림은 모으기만 하고 바로 돌아온다.
     * 다시 연결되면([ServerUiRepository.ALL_TOPICS]) 전체를 받아 맞춘다 — 그 밖에는 바뀐 줄만.
     */
    suspend fun run(invalidations: Flow<Set<String>>) = coroutineScope {
        val pending = mutableSetOf<String>()
        launch {
            invalidations.collect { topics ->
                pending += topics
                wake.trySend(Unit)
            }
        }
        // 연결이 바뀌면 기다리기를 다시 정한다(끊기면 폴링 시작 · 붙으면 멈춤)
        connection?.let { c -> launch { c.collect { wake.trySend(Unit) } } }
        restore()
        load(quiet = view != null && !stale)
        while (true) {
            val every = view?.refresh?.takeIf { it > 0 && connection?.value != ConnectionState.Connected }
            val woke = if (every == null) {
                wake.receive()
                true
            } else {
                withTimeoutOrNull(every * 1000L) { wake.receive() } != null
            }
            val topics = pending.toSet().also { pending.clear() }
            val mine = view?.topics.orEmpty()
            val all = ServerUiRepository.ALL_TOPICS in topics
            if (!woke || all || mine.any { it in topics }) load(full = all)
        }
    }

    /**
     * 메모리에 없던 기기 기억(앱을 켜고 처음 여는 세션)을 화면 밖에서 읽어 채운다(#585). 첫 받기 전에 부른다([run]) —
     * 그래서 늦게 읽힌 기억이 서버에서 받은 대화를 덮지 않는다. 그새 보인 대화(새 세션 화면이 넘긴 것)나 사람이 손댄 글·자리·펼침은 두고,
     * 손대지 않은 것만 기억으로 채운다. 스크롤 자리는 대화보다 먼저 둔다 — 화면은 대화가 처음 보일 때 그 자리를 꺼낸다.
     */
    suspend fun restore() {
        val c = cache ?: return
        if (restored) return
        restored = true
        val (l, v) = c.load(sid)
        if (local == ChatLocal() && typed.text.isEmpty()) {
            local = l
            typed = TextFieldValue(l.draft, TextRange(l.draft.length))
            l.unfolded.forEach { unfolded[it] = true }
            if (view == null) restoreAt = l.spot()
        }
        if (view == null && v != null) {
            pages = v.pages
            stale = true
            showServer(v)
        }
    }

    private var restored = false

    /**
     * 새 세션 화면이 넘긴 것으로 첫 프레임을 채운다(LEADER-741). 서버 데이터를 받기 전까지 상단 바는 새 세션 화면 글, 입력창은 같은 모양
     * (칩은 누를 수 없게 — 새 세션 화면의 동작이라), 보낸 글은 말풍선. 첫 받기가 끝나면 말풍선은 서버의 첫 메시지 줄로 바뀐다.
     */
    fun seed(h: ChatHandoff) {
        if (view == null) showServer(ChatView(
            id = sid, title = h.title, subtitle = h.subtitle,
            composer = h.composer.copy(value = "", plus = emptyList(), tools = h.composer.tools?.map { it.copy(type = "", action = null) }),
        ))
        pending += h.sent.copy(accepted = 0)
        if (h.focused) {
            composerOpen = true
            focusAsks++
        }
    }

    /** 입력창을 펼친 채로 시작한다 — 새 세션 화면에서 펼친 입력창으로 보내 이어 받았을 때([seed]). */
    var composerOpen = false
        private set

    /** 도구 묶음 하나를 펼치거나 접는다. 기기에도 둔다. */
    fun toggleFold(key: String) {
        if (unfolded[key] == true) unfolded.remove(key) else unfolded[key] = true
        keep(local.copy(unfolded = unfolded.keys.toList()))
    }

    /** 앞서 본 스크롤 자리(줄 key · 그 줄 위끝에서 내려 본 px). 한 번만 준다 — 두 번째부터는 화면 스택이 자리를 기억한다. */
    fun takeRestore(): ScrollSpot? = restoreAt.also { restoreAt = null }

    /** 지금 스크롤 자리를 기기에 둔다. null이면(보이는 대화 줄이 없음) 맨 아래 — 다음에 열면 맨 아래부터. */
    fun keepScroll(spot: ScrollSpot?) {
        if (local.spot() != spot) keep(local.copy(anchor = spot?.anchor, offset = spot?.offset ?: 0, end = spot?.end))
    }

    private fun keep(next: ChatLocal) {
        local = next
        cache?.putLocal(sid, next)
    }

    /** [이전 보기]: 한 쪽 더 받는다. 실패하면 쪽수를 되돌린다. */
    fun loadMore() {
        val v = view ?: return
        if (loadingMore || !v.more) return
        scope.launch { older() }
    }

    /** 한 쪽 더 받고 끝날 때까지 기다린다. 받았으면 참(이미 받는 중이거나 더 없거나 못 받았으면 거짓). */
    private suspend fun older(): Boolean {
        if (loadingMore || view?.more != true) return false
        loadingMore = true
        val want = pages + 1
        pages = want
        try {
            load()
            // 받은 쪽수로 본다 — 그 사이 끝난 다른 받기(옛 쪽수의 알림 갱신)가 view를 바꿔도 받은 것으로 치지 않는다(#583)
            val got = view?.pages == want
            if (!got && pages == want) pages -= 1 // 못 받음 — 다음 받기가 옛 쪽수의 바뀐 줄만 받게
            return got
        } finally {
            loadingMore = false
        }
    }

    /** 누르면 할 일 하나. 동작(op)은 [confirm]이 있으면 화면이 먼저 물은 뒤 [confirmed]로 다시 부른다. */
    fun perform(action: ChatDo?, confirmed: Boolean = false, onConfirm: (ChatDo) -> Unit = {}) {
        action ?: return
        when {
            action.op != null -> if (action.confirm != null && !confirmed) onConfirm(action) else op(action.op!!, action.args)
            action.route != null -> _events.trySend(ChatSessionEvent.Open(action.route!!, action.params))
            action.copy != null -> _events.trySend(ChatSessionEvent.Copy(action.copy!!, action.message))
            action.url != null -> _events.trySend(ChatSessionEvent.OpenUrl(action.url!!))
        }
    }

    fun busyKey(name: String, args: JsonObject = JsonObject(emptyMap())) = "$name:$args"

    /** 짧은 알림 하나(복사했어요 등). */
    fun toast(message: String) {
        _events.trySend(ChatSessionEvent.Toast(message))
    }

    /**
     * 서버 동작 하나(DV-1080 — LEADER-799 4단계). 멈추기·질문 답·칩처럼 결과를 아는 동작은 누르자마자 화면을 바꾸고([guessOp]),
     * 응답의 바뀐 상태([OpResult.state])로 맞춘다 — 화면 전체를 다시 받지 않는다(대화 줄은 세션 주제 알림으로 바뀐 줄만).
     * 실패하면 먼저 바꾼 것을 되돌리고 서버가 준 이유를 알림으로. 응답에 상태가 없으면(옛 서버·그 밖의 동작) 지금처럼 데이터를 다시 받는다.
     */
    fun op(name: String, args: JsonObject = JsonObject(emptyMap()), after: (OpResult) -> Unit = {}) {
        if (name == "archive" && archiveVia?.invoke(args) == true) return
        val key = busyKey(name, args)
        if (busy[key] == true) return
        busy[key] = true
        // 누른 순서의 자리 — 먼저 바꿀 것이 없는 동작도 응답의 상태가 이 자리에 얹혀, 늦게 온 앞 동작의 응답이 뒤 동작을 덮지 않는다
        val guess = Pressed(view?.let { guessOp(it, name, args) } ?: { it })
        guesses += guess
        reshow()
        work.launch {
            var settled = false
            try {
                val result = repo.op(sid, name, args)
                after(result)
                val state = result.state
                if (state != null) guess.change = { it.withHead(state) }
                guess.until = fetches + 1
                settled = true
                reshow()
                result.toast?.let { _events.send(ChatSessionEvent.Toast(it, result.undo?.label, result.undo?.action)) }
                if (result.back) _events.send(ChatSessionEvent.Back) else if (state == null) load()
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                _events.send(ChatSessionEvent.Toast(e.message))
            } finally {
                if (!settled) { // 실패·끊김: 먼저 바꾼 것을 되돌린다
                    guesses.remove(guess)
                    reshow()
                }
                busy.remove(key)
            }
        }
    }

    /** 다른 화면(모델·노력 화면)이 이 세션에 한 동작의 응답 상태로 맞춘다(DV-1080) — 이 대화 화면도 다시 받지 않는다. */
    fun settle(state: ChatHead) {
        guesses += Pressed({ it.withHead(state) }, fetches + 1)
        reshow()
    }

    /**
     * 보내기: 누르자마자 입력창을 비우고 내 말풍선을 띄운 뒤([pending], LEADER-724 1) 글·붙인 파일(맡긴 id만)을 보낸다.
     * 실패하면 그 말풍선에 [다시 보내기]가 붙는다([resend]). 보내는 동안 다음 글은 기다린다 — 보낸 순서가 바뀌지 않게.
     */
    fun send() {
        if (sending) return
        editing?.let { return sendEdit(it) }
        val body = text.text
        val note = ooc.text.trim()
        if (body.isBlank() && files.isEmpty() && note.isEmpty()) return
        if (body == suggestion) spent = body
        text = TextFieldValue("")
        ooc = TextFieldValue("")
        oocOpen = false
        val sent = attachments.take()
        val queued = view?.composer?.queues == true
        // 대화에 이미 띄운 말풍선이 있으면 그것이 바로 앞 이벤트다 — 구분선은 첫 말풍선만
        val divider = if (queued || pending.any { !it.inQueue }) null else sendDivider(view, now())
        val p = PendingSend(PENDING_PREFIX + Random.nextLong().toULong().toString(36), body, sent, queued = queued, divider = divider, ooc = note)
        pending += p
        deliver(p)
    }

    /**
     * 답 아래 [인용](LEADER-754): 답 원문 대신 그 답을 가리키는 참조 `[라벨](주소)` 하나를 입력창 맨 앞(이미 넣은 참조 칩들 뒤)에 넣는다.
     * 화면에는 칩([com.stellaforge.moonlet.ui.sdui.LinkLabels]), 에이전트에는 엔진이 답 원문 인용으로 펼쳐 보낸다. 같은 답은 하나만.
     * 칩 뒤 빈칸 하나, 그 뒤 쓰던 글. 커서는 끝, 입력창을 고른다.
     */
    fun quote(url: String, label: String) {
        val t = text.text
        if (composerLinks(t).none { it.url == url }) {
            val lead = leadingRefsEnd(t)
            val head = t.substring(0, lead).trimEnd()
            val ref = "[$label]($url)"
            val next = (if (head.isEmpty()) ref else "$head $ref") + " " + t.substring(lead).trimStart()
            text = TextFieldValue(next, TextRange(next.length))
        }
        focusAsks++
    }

    /** 이 대화 안 답으로 가라는 요청(답 복사 줄 key, 횟수). 화면이 받아 스크롤하고 그 답 덩어리를 잠깐 칠한다. */
    var jump by mutableStateOf<Pair<String, Int>?>(null)
        private set
    private var jumps = 0
    private var seeking = false

    /**
     * 답 참조를 눌렀을 때(LEADER-754): 그 답이 받은 대화에 있으면 [jump]. 없으면 [이전 보기]처럼 앞 대화를 한 쪽씩 더 받아 찾는다.
     * 맨 처음까지 받아도 없으면(지워졌거나 다시 받기로 바뀜) 알림. 찾는 동안 다시 눌러도 겹쳐 부르지 않는다.
     */
    fun goToAnswer(seq: Int) {
        if (seeking) return
        seeking = true
        scope.launch {
            try {
                val key = "copy:$seq"
                while (true) {
                    val v = view ?: return@launch
                    if (v.items.any { it.key == key }) {
                        jump = key to ++jumps
                        return@launch
                    }
                    if (!v.more || !older()) {
                        toast("그 답을 찾지 못했어요")
                        return@launch
                    }
                }
            } finally {
                seeking = false
            }
        }
    }

    /**
     * 데스크톱 ↑(빈 입력창, LEADER-724 4): 마지막 내 글을 고치러 입력창으로 가져온다. 되는 범위는 셋이다.
     * - 답을 기다리는 대기 글이 있으면 가장 늦은 것을 대기열에서 빼 입력창으로(아직 Claude가 읽지 않았으니 정말 고친다 — 대기 글 [취소]와 같다).
     * - 보내지 못한 말풍선이 있으면 가장 늦은 것을 걷고 글·붙인 파일을 입력창으로.
     * - 아니면 이미 보낸 마지막 내 말을 입력창에 복사한다(보낸 말은 대화에서 바꿀 수 없다 — 고쳐 새로 보낸다).
     * 가져올 것이 없으면 false(↑는 입력창 커서 이동으로 그대로 간다).
     */
    fun recallLast(): Boolean {
        val v = view
        v?.waiting?.items?.lastOrNull()?.let { cancelWaiting(it.id); return true }
        pending.lastOrNull { it.failed }?.let { p ->
            pending.remove(p)
            attachments.restore(p.files)
            text = TextFieldValue(p.text, TextRange(p.text.length))
            if (p.ooc.isNotEmpty()) {
                ooc = TextFieldValue(p.ooc, TextRange(p.ooc.length))
                oocOpen = true
            }
            return true
        }
        val last = v?.items?.lastOrNull { it.type == "user" && !it.text.isNullOrBlank() }?.text ?: return false
        text = TextFieldValue(last, TextRange(last.length))
        return true
    }

    /** 내 말풍선을 눌러 [✎ 수정]이 뜬 줄 key(UX-374 안 C — 한 번에 하나). 같은 말풍선을 다시 누르거나 다른 곳을 누르면 null. */
    var picked by mutableStateOf<String?>(null)

    /** 내 말풍선(또는 OOC 지시 블록)을 한 번 눌렀다 — [✎ 수정]을 띄우거나 닫는다. 수정이 안 되는 세션이면 아무 일 없음. */
    fun pick(key: String) {
        if (view?.edit != true) return
        picks++
        picked = if (picked == key) null else key
    }

    /** [pick]을 부른 횟수 — 목록의 "다른 곳 누름"이 같은 누름에서 말풍선이 이미 처리했는지 본다(글 고르기 칸이 누름을 소비해 소비 여부로는 못 가른다). */
    internal var picks = 0
        private set

    /** 고치는 중인 내 말(LEADER-1228) — 보내면 그 말부터 아래 대화를 지우고 고친 말로 잇는다. null이면 보통 보내기. */
    var editing by mutableStateOf<EditTarget?>(null)
        private set

    /** 답을 만드는 중(도는 턴·대기 글) — [✎ 수정]은 흐리고 안 눌린다([다시 받기]와 같다, 서버도 거절). [중지] 뒤엔 풀린다. */
    val editBlocked: Boolean
        get() = view?.let { it.stoppable || it.live != null || !it.waiting?.items.isNullOrEmpty() } ?: true

    /**
     * [✎ 수정](LEADER-1228·UX-374): 새 창 없이 아래 입력창에 그 말의 원문을 그대로 채운다 — 대사는 대사 칸, OOC 지시는 지시 칸(열림),
     * 첨부는 첨부로(세션에 이미 올린 파일 id). 쓰던 글·지시·첨부는 따로 두었다가 그만두거나 보낸 뒤 되돌린다([cancelEdit]·[send]).
     * 다른 말을 또 고르면 대상만 바꾼다(처음 두었던 쓰던 글은 그대로).
     */
    fun startEdit(item: ChatItem) {
        val seq = item.key.removePrefix("ev:").toIntOrNull() ?: return
        picked = null
        if (editBlocked) return
        val taken = attachments.take()
        val saved = editing?.saved ?: Draft(text, ooc, oocOpen, taken)
        val body = item.src ?: item.text.orEmpty()
        text = TextFieldValue(body, TextRange(body.length))
        val note = item.ooc.orEmpty()
        ooc = TextFieldValue(note, TextRange(note.length))
        oocOpen = note.isNotEmpty()
        attachments.restore(item.files.mapNotNull { f -> f.id?.let { ComposerFile("sent:$it", f.name, f.mime(), fileId = it) } })
        editing = EditTarget(seq, item.key, saved)
        focusAsks++
    }

    /** [⑂ 여기서 갈라 내기]로 새 롤플레이를 만드는 중인 내 말 key — 그 말풍선 아래 "갈라 내는 중…", 그동안 다시 누르지 않는다. */
    var branching by mutableStateOf<String?>(null)
        private set

    /**
     * 롤플레이 내 말풍선 [⑂ 여기서 갈라 내기](AR-67 단계 ④, UX 명세 DV-14883 4절): 확인 창 없이 서버가 그 말 직전 턴까지를 가진
     * 새 롤플레이를 만들고(원본은 그대로) → 그 대화를 열고 → 입력창에 그 말(대사·OOC 지시)을 채워 둔다(보내지 않음, [✎ 수정]과 같은 꼴).
     * 답을 만드는 중이면 [✎ 수정]처럼 막는다(서버도 거절). 실패하면 이유를 알림으로.
     */
    fun branch(item: ChatItem) {
        val seq = item.key.removePrefix("ev:").toIntOrNull() ?: return
        if (editBlocked || branching != null) return
        picked = null
        branching = item.key
        work.launch {
            try {
                val r = repo.op(sid, "branch", JsonObject(mapOf("seq" to JsonPrimitive(seq))))
                val open = r.open
                val nid = open?.params?.get("s")?.toIntOrNull()
                if (open?.route == null || nid == null) {
                    _events.send(ChatSessionEvent.Toast("갈라 낸 롤플레이를 열지 못했어요"))
                    return@launch
                }
                ChatPrefill.put(nid, item.src ?: item.text.orEmpty(), item.ooc.orEmpty())
                _events.send(ChatSessionEvent.Open(open.route!!, open.params))
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                _events.send(ChatSessionEvent.Toast(e.message))
            } finally {
                branching = null
            }
        }
    }

    /** 수정 그만두기(띠의 ✕, 데스크톱 Esc). 대화는 그대로, 입력창은 쓰던 글로. */
    fun cancelEdit() {
        val e = editing ?: return
        editing = null
        attachments.take()
        putBack(e.saved)
    }

    private fun putBack(d: Draft) {
        text = d.text
        ooc = d.ooc
        oocOpen = d.oocOpen
        attachments.restore(d.files)
    }

    /** 고친 말 보내기(확인 창 없이 바로): 서버가 그 말부터 아래 대화를 지우고 고친 말로 잇는다. 실패하면 고치던 그대로 입력창에 남긴다. */
    private fun sendEdit(e: EditTarget) {
        val body = text.text
        val note = ooc.text.trim()
        if (body.isBlank() && files.isEmpty() && note.isEmpty()) return
        if (files.any { it.uploading }) return
        val sent = attachments.take()
        val typed = Draft(text, ooc, oocOpen, sent)
        val cid = PENDING_PREFIX + Random.nextLong().toULong().toString(36)
        val message = ChatMessage(cid, body, sent.mapNotNull { f -> f.fileId?.let { ChatFileRef(it, f.name, f.mime) } }, ooc = note)
        val args = JsonObject(message.toArgs() + ("seq" to JsonPrimitive(e.seq)))
        editing = null
        putBack(e.saved)
        sending = true
        work.launch {
            try {
                repo.op(sid, "edit", args)
                load()
            } catch (x: CancellationException) {
                throw x
            } catch (x: ApiException) {
                onError(x)
                _events.send(ChatSessionEvent.Toast(x.message))
                // 고친 글을 잃지 않게 수정 중으로 되돌린다(쓰던 글은 다시 따로 둔다)
                val now = Draft(text, ooc, oocOpen, attachments.take())
                putBack(typed)
                editing = e.copy(saved = now)
            } finally {
                sending = false
            }
        }
    }

    /** 보내지 못한 말풍선의 [다시 보내기]. */
    fun resend(key: String) {
        if (sending) return
        val p = pending.firstOrNull { it.key == key && it.failed } ?: return
        editPending(key) { it.copy(failed = false) }
        deliver(p)
    }

    private fun editPending(key: String, change: (PendingSend) -> PendingSend) {
        val i = pending.indexOfFirst { it.key == key }
        if (i >= 0) pending[i] = change(pending[i])
    }

    private fun deliver(p: PendingSend) {
        sending = true
        // [다시 보내기]도 같은 cid — 서버가 이미 받았으면 또 넣지 않는다
        val message = ChatMessage(p.cid, p.text, p.files.mapNotNull { f -> f.fileId?.let { ChatFileRef(it, f.name, f.mime) } }, ooc = p.ooc)
        work.launch {
            try {
                repo.send(sid, message)
                editPending(p.key) { it.copy(accepted = fetches) } // 이 뒤에 시작한 받기가 서버의 내 말 줄을 가져오면 걷는다
                sending = false
                load()
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                onError(e)
                editPending(p.key) { it.copy(failed = true) }
                _events.send(ChatSessionEvent.Toast(e.message))
                sending = false
                load() // 응답만 잃었고 서버는 받았을 수 있다 — 그 줄이 오면 실패 말풍선이 걷힌다(LEADER-775)
            } finally {
                sending = false
            }
        }
    }

    /**
     * 대기 글 [취소](LEADER-700): 엔진 대기열에서 빼고 그 글을 입력창으로 되돌린다.
     * 입력창에 쓰던 글은 지우지 않고 그 뒤에 줄을 바꿔 붙인다. 붙인 파일은 그대로(그 글의 파일은 이미 세션 폴더로 옮겨져 되돌리지 않는다).
     */
    fun cancelWaiting(id: Int) = op("cancel_waiting", buildJsonObject { put("id", JsonPrimitive(id)) }) { result ->
        val back = result.text.orEmpty()
        val draft = text.text.trimEnd()
        val next = if (draft.isNotEmpty() && back.isNotEmpty()) "$draft\n$back" else draft.ifEmpty { back }
        text = TextFieldValue(next, TextRange(next.length))
    }

    /** 고른(찍은) 파일을 하나씩 맡긴다([ChatAttachments.pick] — 20개까지, 큰 파일은 [chunk]씩 나눠). */
    fun attach(picked: List<PickedImage>, max: Int, chunk: Int?) = attachments.pick(picked, max, chunk)

    fun removeFile(index: Int) = attachments.remove(index)
}
