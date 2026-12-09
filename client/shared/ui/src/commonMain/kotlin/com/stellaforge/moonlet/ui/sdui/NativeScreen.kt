package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.lifecycle.viewModelScope
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.network.ApiException
import kotlinx.coroutines.CoroutineScope
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 앱이 직접 그리는 화면의 종류(#582). 기능(그리핀 등)이 정하고 만든다 — 화면 스택은 이것을 들고 다니며 [create]와 [NativeScreen.Content]만 부른다.
 * 앱이 모르는 route에는 종류가 없다(null) — SDUI로 그린다.
 */
internal interface NativeKind {
    /** 이 화면의 상태를 만든다. 화면 틀이 그 화면을 처음 그릴 때 한 번 — 그 뒤는 화면 스택의 그 화면에 붙어 탭을 옮겨도 남는다. */
    fun create(host: NativeHost): NativeScreen

    /** 두 칸에서 왼쪽 칸 접기를 제 기억([com.stellaforge.moonlet.ui.news.ArticleLayout])으로 정하는 화면인가 — 데스크톱 기사 화면(LEADER-1101). */
    val ownsFold: Boolean get() = false
}

/** 메뉴 스택 하나에 등록한 앱 화면들: route·params → 종류. 모르면 null(SDUI). */
internal fun interface NativeScreens {
    fun kind(route: String, params: Map<String, String>): NativeKind?
}

/** 앱 화면 하나의 상태와 그리기. */
internal interface NativeScreen {
    @Composable
    fun Content(chrome: NativeChrome)

    /**
     * 스택이 이 화면을 그 자리에서 [next] 종류의 화면으로 바꿨다(새 세션 → 대화, LEADER-741).
     * 넘겨줄 것(보낸 말풍선·초안·포커스)은 다음 화면이 [NativeHost.replaced]로 꺼내 간다. 다른 화면에 알릴 것은 계정 공통 저장소로(#581).
     */
    fun replacedBy(next: NativeKind?) {}
}

/** 화면 틀이 정한 머리 줄 버튼. null이면 그 버튼이 없다. */
internal class NativeChrome(
    val onBack: (() -> Unit)?,
    val onClose: (() -> Unit)? = null,
    val onFold: (() -> Unit)? = null,
)

/**
 * 앱 화면이 화면 스택에 기대는 것(#582). 상태를 만들 때 한 번 받는다.
 *
 * 작업 수명:
 * - [scope]: 이 화면의 수명. 화면이 스택에서 빠지면(뒤로 · 탭 첫 화면으로 · 그 자리에서 바꿈 · 로그아웃) 취소된다.
 *   조회·검색·다시 받기와 파일 맡기기는 여기서 한다. 맡기던 파일은 이 화면 입력창에만 붙어 있어, 화면이 빠지면 더 올릴 까닭이 없다.
 * - [work]: 메뉴 스택의 수명(로그아웃·계정 전환까지). 이미 누른 서버 동작(보내기 · 세션 열기 · 보관 등)은 화면이 빠져도 응답까지 둔다.
 *   앱에서 끊어도 서버가 받은 일은 취소되지 않는다 — 끊으면 결과(실패 말풍선 등)만 잃는다.
 * - [run]·[open]·[leave]는 이 화면이 스택에 있을 때만 듣는다 — 빠진 화면의 늦은 응답이 지금 화면을 옮기지 않게.
 */
internal class NativeHost(
    val core: MoonletCore,
    private val vm: ServerScreenViewModel,
    private val entry: UiEntry,
) {
    val route: String get() = entry.route

    /** 이 화면이 든 메뉴 스택의 메뉴 키(스택 첫 화면 route). 그리핀 화면을 tf 메뉴에서 열면 tf다(#571). */
    val menu: String get() = vm.stack.first().route

    /** 이 화면을 연 params(처음 그대로). */
    val link: Map<String, String> get() = entry.link.second

    /** 지금 params(load_more 등으로 바뀔 수 있다). */
    val params: Map<String, String> get() = entry.params

    /** 화면마다 따로 두는 스크롤 위치(하위 화면에 갔다 와도 보던 곳). */
    val listState: LazyListState get() = entry.listState

    val scope: CoroutineScope get() = entry.scope(vm.viewModelScope)
    val work: CoroutineScope get() = vm.viewModelScope

    /** 이 화면이 그 자리에서 바꿔 든 화면(새 세션 → 대화). */
    val replaced: NativeScreen? get() = entry.replaced?.native

    val inStack: Boolean get() = entry in vm.stack

    /**
     * 이 화면 위에 [match](route, params)에 드는 화면이 쌓였나 — 스냅숏 상태라 그리는 중에 읽으면 쌓이고 빠질 때 다시 그린다.
     * 뷰어 창(Dialog)은 위에 노바 대화가 쌓인 동안 내린다(UX-397 — 창이 대화를 덮지 않게). 두 칸의 오른쪽 칸(폴더)은 세지 않는다.
     */
    fun covered(match: (String, Map<String, String>) -> Boolean): Boolean {
        val i = vm.stack.indexOf(entry)
        return i >= 0 && (i + 1 until vm.stack.size).any { vm.stack[it].let { e -> match(e.route, e.params) } }
    }

    /** 서버가 준 명령을 이 화면에서 실행한다(SDUI 화면과 같다). */
    fun run(commands: List<JsonObject>) {
        if (inStack) vm.run(commands, origin = entry)
    }

    /** 이 화면에서 화면 하나를 연다 — 두 칸의 왼쪽 칸이면 오른쪽 칸을 바꾼다(SDUI 목록과 같다). */
    fun open(route: String, params: Map<String, String>) {
        if (inStack) vm.open(route, params, origin = entry)
    }

    /** 맨 위에 쌓는다(대화 화면 안 링크 — 연 화면이 어디든 맨 위에). */
    fun push(route: String, params: Map<String, String>) {
        if (inStack) vm.open(route, params)
    }

    /** 맨 위 화면이면 [n]단계 뒤로(보관한 대화 등). */
    fun leave(n: Int = 1) {
        if (entry === vm.current) repeat(n) { vm.back() }
    }

    /** 맨 위 화면이면 [n]단계 아래 앱 화면(뒤로 [n]번 하면 보일 화면). 아니거나 SDUI 화면이면 null. */
    fun below(n: Int): NativeScreen? = if (entry === vm.current) vm.stack.getOrNull(vm.stack.lastIndex - n)?.native else null

    /** 스택 알림 하나(서버 toast와 같다) — 이 화면이 스택에서 빠진 뒤에도 뜬다(닫고 나서 온 응답). */
    fun toast(message: String) = vm.run(listOf(JsonObject(mapOf("type" to JsonPrimitive("toast"), "message" to JsonPrimitive(message)))))

    /** 스택의 앱 화면들(이 화면 포함). */
    fun peers(): List<NativeScreen> = vm.stack.mapNotNull { it.native }

    fun apiError(e: ApiException) = core.usage.apiError(entry.route, e)
}
