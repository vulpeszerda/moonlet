package com.stellaforge.moonlet.ui.shell

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.layer.GraphicsLayer
import androidx.compose.ui.graphics.layer.drawLayer
import androidx.compose.ui.graphics.rememberGraphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.screen.ScreenCapture
import com.stellaforge.moonlet.ui.sdui.MenuStacks
import com.stellaforge.moonlet.ui.sdui.UiEntry
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlin.concurrent.Volatile

/** 보내는 사진의 긴 변 한도(픽셀). 그리핀이 읽기에 충분하고, 서버 프레임 한도(4MB)에 넉넉히 든다. */
internal const val GRAB_MAX_SIDE = 1600

/** 사진(base64 전) 크기 한도 — 서버 SNAP_MAX_BYTES 4MB에서 base64(4/3배)와 화면 정보를 뺀 몫. */
internal const val GRAB_MAX_BYTES = 2_800_000

/**
 * 그리핀 화면 보기(LEADER-1029)의 찍기. 화면 틀 맨 바깥을 [GraphicsLayer]에 그려 두고, 찍을 때 그 레이어를 사진으로 만든다 —
 * OS 화면 캡처 권한이 없어도 된다. 앱 창 안만 찍힌다(상태 표시줄 같은 시스템 UI와 따로 뜨는 창 — 팝업·대화 상자 — 는 빠진다).
 * 보이는 것은 그대로다: 레이어에 그린 것을 그대로 화면에 그린다.
 *
 * (A) 그리핀으로 넘어가는 첫 프레임을 그리기 단계에서 알아챈다([griffin]이 false → true): 그 프레임부터 레이어를 새로 그리지 않아
 * 레이어가 직전 화면을 들고 있고, [onEnterGriffin]이 그것을 찍은 뒤 [release]로 다시 그리게 한다. 화면 틀이 바뀌는 길(탭·알림·
 * 화면 안 링크)이 여럿이라 그리기 단계 한 곳에서 본다.
 */
internal class ScreenGrab(
    private val layer: GraphicsLayer,
    private val griffin: () -> Boolean,
    private val onEnterGriffin: () -> Unit,
) {
    /** 켜져 있으면 레이어를 새로 그리지 않고 화면에만 그린다. 그리기 단계에서만 바꾸고 읽는다. */
    private var frozen = false

    /** 직전 프레임이 그리핀이었나. null = 아직 안 그림(처음부터 그리핀이면 찍지 않는다). */
    private var wasGriffin: Boolean? = null

    /** [release]가 그리기를 다시 부르는 데 쓴다. */
    private var redraw by mutableIntStateOf(0)

    @Volatile
    private var releaseAsked = false

    fun Modifier.grab(): Modifier = drawWithContent {
        redraw // 읽어 둔다 — [release]가 바꾸면 다시 그린다
        val now = griffin()
        if (releaseAsked) {
            releaseAsked = false
            frozen = false
        }
        if (wasGriffin == false && now && !frozen) {
            frozen = true
            onEnterGriffin()
        }
        wasGriffin = now
        if (frozen) {
            drawContent()
        } else {
            layer.record { this@drawWithContent.drawContent() }
            drawLayer(layer)
        }
    }

    /** 직전 화면을 다 찍었다 — 다음 프레임부터 다시 레이어에 그린다. */
    fun release() {
        releaseAsked = true
        redraw++
    }

    /** 레이어에 든 마지막 화면을 PNG로. 못 찍으면 null. 메인 스레드에서 부른다. */
    suspend fun capture(): ScreenCapture? {
        if (layer.size.width <= 0 || layer.size.height <= 0) return null
        val image = layer.toImageBitmap()
        return withContext(Dispatchers.Default) { encodeCapture(image) }
    }
}

/**
 * 화면 틀이 그리핀 화면 보기를 켠다(집주인 계정일 때만 — 아니면 null을 돌려주고 아무것도 하지 않는다).
 * 보이는 화면이 바뀔 때마다 화면 정보를 알리고([MoonletCore.screen] report), 그리핀으로 넘어가기 직전 화면을 찍어 보내고(snap),
 * 서버가 달라고 하면 지금 화면을 찍는다(attach). 돌려준 [ScreenGrab]의 grab()을 화면 틀 맨 바깥에 단다.
 */
@Composable
internal fun rememberScreenGrab(core: MoonletCore, me: Me, selectedKey: String, stacks: MenuStacks): ScreenGrab? {
    if (!me.user.isOwner) return null
    val key = rememberUpdatedState(selectedKey)
    val meState = rememberUpdatedState(me)
    val window = LocalWindowInfo.current
    val density = LocalDensity.current.density
    val scope = rememberCoroutineScope()
    val layer = rememberGraphicsLayer()
    val last = remember { LastOther() }
    val grab = remember(layer, stacks) {
        ScreenGrab(layer, griffin = { griffinShown(key.value, stacks) }, onEnterGriffin = {
            scope.launch { snapBeforeGriffin(core, last) }
        })
    }
    last.grab = grab
    DisposableEffect(grab) {
        core.screen.attach { withContext(Dispatchers.Main) { grab.capture() } }
        onDispose { core.screen.detach() }
    }
    LaunchedEffect(grab) {
        snapshotFlow {
            val size = window.containerSize
            screenInfo(meState.value, key.value, stacks, size.width, size.height, density)
        }.distinctUntilChanged().collect { info ->
            if (info["griffin_full"] != JsonPrimitive(true)) last.info = info
            core.screen.report(info)
        }
    }
    return grab
}

/** 그리핀이 아닌 마지막 화면 정보 — 그리핀으로 넘어간 뒤 찍는 직전 화면에 붙인다. */
private class LastOther {
    @Volatile
    var info: JsonObject? = null
    var grab: ScreenGrab? = null
}

private suspend fun snapBeforeGriffin(core: MoonletCore, last: LastOther) {
    val grab = last.grab ?: return
    // 찍기가 실패해도(플랫폼 레이어 오류 등) 앱은 그대로 — 이번 사진만 없다
    val shot = try {
        grab.capture()
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        null
    } finally {
        grab.release()
    }
    val info = last.info ?: return
    if (shot != null) core.screen.snap(shot, info)
}

/** 지금 보이는 것이 그리핀 대화인가: 그리핀 메뉴이거나, 다른 메뉴 스택 맨 위에 그리핀 화면(링크로 연 대화)이 올라와 있다. */
internal fun griffinShown(key: String, stacks: MenuStacks): Boolean =
    key == Menu.GRIFFIN || stacks.top(key)?.route?.let(::isGriffinRoute) == true

private fun isGriffinRoute(route: String) = route == Menu.GRIFFIN || route.startsWith(Menu.GRIFFIN + "/")

/**
 * 서버 screen.py 형식의 화면 정보(platform·app_version·ui_version은 [MoonletCore.screen]이 붙인다).
 * 지금 메뉴의 맨 위 화면이 SDUI면 kind=sdui(서버가 route·params로 트리를 다시 만든다), 앱이 그리는 화면(그리핀 대화·VPN·나 등)이면 native.
 */
internal fun screenInfo(me: Me, key: String, stacks: MenuStacks, w: Int, h: Int, density: Float): JsonObject {
    val all = stacks.entries().mapValues { (_, list) -> list.map(::entryInfo) }
    val menuTitle = selectedMenu(me, key)?.title ?: if (key == ME) "나" else key
    val top = stacks.top(key)
    val current = top?.let(::entryInfo) ?: nativeInfo(key, menuTitle)
    val stackInfo = if (key in all) all else all + (key to listOf(current))
    return JsonObject(current + mapOf(
        "menu" to JsonPrimitive(key),
        "stacks" to JsonObject(stackInfo.mapValues { (_, list) -> JsonArray(list.map(::JsonObject)) }),
        "griffin_full" to JsonPrimitive(griffinShown(key, stacks)),
        "window" to JsonObject(mapOf("w" to JsonPrimitive(w), "h" to JsonPrimitive(h), "density" to JsonPrimitive(density))),
    ))
}

private fun entryInfo(entry: UiEntry): Map<String, JsonElement> = mapOf(
    "kind" to JsonPrimitive(if (entry.kind != null) "native" else "sdui"),
    "route" to JsonPrimitive(entry.route),
    "params" to JsonObject(entry.params.mapValues { JsonPrimitive(it.value) }),
    "title" to JsonPrimitive(entry.screen?.title.orEmpty()),
)

/** 서버 정의 화면이 아닌 메뉴(VPN·멤버·나 등, Shell의 Destination) — 사진만, 트리는 미룬다(LEADER-1029 지시 4). */
private fun nativeInfo(key: String, title: String): Map<String, JsonElement> = mapOf(
    "kind" to JsonPrimitive("native"),
    "route" to JsonPrimitive(key),
    "params" to JsonObject(emptyMap()),
    "title" to JsonPrimitive(title),
)

/** 긴 변을 [GRAB_MAX_SIDE] 안으로 줄여 PNG로 만든다. 그래도 [GRAB_MAX_BYTES]를 넘으면 반씩 더 줄인다. */
internal fun encodeCapture(image: ImageBitmap): ScreenCapture? {
    var side = minOf(GRAB_MAX_SIDE, maxOf(image.width, image.height))
    repeat(4) {
        val png = encodePng(image, side) ?: return null
        if (png.png.size <= GRAB_MAX_BYTES) return png
        side /= 2
    }
    return null
}

/** [image]를 긴 변이 [maxSide] 안이 되게 (비율 그대로) 줄여 PNG로 만든다. 플랫폼마다 사진 다루는 법이 달라 따로 둔다. */
internal expect fun encodePng(image: ImageBitmap, maxSide: Int): ScreenCapture?

/** 긴 변이 [maxSide] 안이 되는 크기. 이미 작으면 그대로. */
internal fun fitSize(w: Int, h: Int, maxSide: Int): Pair<Int, Int> {
    val long = maxOf(w, h)
    if (long <= maxSide) return w to h
    val scale = maxSide.toDouble() / long
    return maxOf(1, (w * scale).toInt()) to maxOf(1, (h * scale).toInt())
}
