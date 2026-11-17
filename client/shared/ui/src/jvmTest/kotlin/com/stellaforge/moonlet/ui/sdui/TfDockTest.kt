package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.FoldStore
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.BottomFadeBand
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 그리핀 입력창 위 tf 진행 띠(LEADER-587 → 590): 화면 dock은 입력창 위에 떠 있는 버블, 접힘은 한 단계.
 * 지시가 많으면 요약 한 줄로 접히고, 한 번 펼치면 모든 행이 보인다(행 안에 접힌 메모 없음). 행을 누르면 그 티켓으로.
 * 행은 두 줄: [점 · 번호 · 담당] / 제목 두 줄까지(LEADER-797).
 * 접음·펼침은 기기에 기억한다(disclosure remember, 렌더러 19). 대화는 버블 뒤로 흐르고 마지막 메시지는 버블 위에서 끝난다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class TfDockTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.tf_band의 행: [점(또는 내 답 알약) · 번호 · 담당] / 제목 두 줄까지, 행을 누르면 그 티켓(LEADER-797)
    private fun row(id: String, title: String, mark: String, who: String) = """
        {"type":"column","spacing":"none","width":"fill","padding":["xs","none"],
         "click":{"type":"open_menu","key":"tf","route":"tf/ticket","params":{"node":"tftf:/","t":"$id"}},
         "children":[{"type":"row","align":"center","spacing":"sm","children":[
            $mark,{"type":"text","text":"$id · $who","style":"label_small","color":"text_muted","max_lines":1,"weight":1}]},
           {"type":"text","text":"$title","style":"body_medium","max_lines":2}]}"""

    private val dot = """{"type":"status","label":"","tone":"live","style":"dot"}"""
    private val long = "세션 목록 '진행 중' 아이콘을 새로고침 화살표에서 돌아가는 원형 스피너로 바꾸기"

    // 서버 cc.tf_band 모양(지시 여덟 — 내 답 기다림 하나, 높이 한도를 넘긴다)
    private val band = json.decodeFromString<JsonObject>(
        """{"type":"disclosure","title":"tf 진행 중 8 · 내 답 1","scroll":true,"remember":"cc.tf_band",
            "head":{"type":"row","align":"center","spacing":"sm","children":[
              {"type":"text","text":"tf 진행 중 8","style":"label_medium","color":"text_muted"},
              {"type":"status","label":"내 답 1","tone":"human","style":"pill"}]},
            "children":[${row("UP-14", "세션 목록 검색 넓히기", """{"type":"status","label":"내 답","tone":"human","style":"pill"}""", "리더")},
              ${(4..10).joinToString(",") { row("LEADER-58$it", long, dot, "구축") }}]}""",
    )

    private fun scope(onCommands: (List<JsonObject>) -> Unit = {}) =
        RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = onCommands, onEdit = { _, _ -> })

    private fun click(scene: ImageComposeScene, xDp: Float, yDp: Float) {
        val at = Offset(xDp * DENSITY, yDp * DENSITY)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
    }

    private fun bandScene(folds: FoldStore?, limit: Int, onHeight: (Int) -> Unit, onCommands: (List<JsonObject>) -> Unit = {}) =
        ImageComposeScene(WIDTH * DENSITY, 800 * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalFoldStore provides folds) {
                    Box(Modifier.fillMaxWidth().heightIn(max = limit.dp).onSizeChanged { onHeight(it.height / DENSITY) }) {
                        UiNode(band, scope(onCommands), Modifier.fillMaxWidth())
                    }
                }
            }
        }

    @Test
    fun foldedLineOpensAllRowsWithProgressInOneStepAndRowOpensTicket() {
        var height = 0
        val opened = mutableListOf<String>()
        val limit = 260 // dp — 폰 본문 자리(약 700dp)의 30% + 머리 줄 48dp 남짓
        val scene = bandScene(null, limit, { height = it }) { c -> c.forEach { opened += it["params"]!!.jsonObject["t"]!!.jsonPrimitive.content } }
        try {
            scene.render()
            val folded = height
            assertTrue(folded in 40..52, "접힌 띠는 입력창 한 줄 높이 안(40~52dp): $folded")

            click(scene, 100f, folded / 2f) // 접힌 줄을 한 번 누른다
            scene.render()
            assertEquals(limit, height, "펼친 띠는 높이 한도까지만 — 넘는 행은 그 안에서 스크롤")

            // 첫 행(머리 줄 바로 아래)을 누르면 접힌 메모가 열리는 게 아니라 그 티켓으로 바로 간다 — 높이도 그대로
            click(scene, 150f, folded + 4f + 20f)
            scene.render()
            assertEquals(listOf("UP-14"), opened)
            assertEquals(limit, height)

            // 행 하나 = 번호·담당 한 줄 + 제목 두 줄까지(아주 긴 제목도 셋째 줄로 넘지 않고 말줄임)
            val one = json.decodeFromString<JsonObject>(row("LEADER-586", long.repeat(3), dot, "구축"))
            var rowHeight = 0
            val s2 = ImageComposeScene(WIDTH * DENSITY, 200 * DENSITY, Density(DENSITY.toFloat())) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    Box(Modifier.fillMaxWidth().onSizeChanged { rowHeight = it.height / DENSITY }) { UiNode(one, scope(), Modifier.fillMaxWidth()) }
                }
            }
            s2.render()
            s2.close()
            assertTrue(rowHeight in 56..72, "행은 번호·담당 한 줄 + 제목 두 줄(56~72dp): $rowHeight")
            println("tf 띠 높이(dp): 접힘 $folded · 펼침 한도 $limit · 행 하나 $rowHeight")
        } finally {
            scene.close()
        }
    }

    @Test
    fun foldStateIsRememberedWhenTheChatOpensAgain() {
        val folds = FoldStore(PropertiesSettings(Properties()))
        val limit = 260
        var height = 0
        val first = bandScene(folds, limit, { height = it })
        try {
            first.render()
            click(first, 100f, height / 2f)
            first.render()
            assertEquals(limit, height)
        } finally {
            first.close()
        }
        // 대화를 다시 연다(새 화면) — 펼친 채로
        val again = bandScene(folds, limit, { height = it })
        try {
            again.render()
            assertEquals(limit, height, "펼친 상태를 기억한다")
            click(again, 100f, 22f) // 다시 접는다
            again.render()
        } finally {
            again.close()
        }
        val third = bandScene(folds, limit, { height = it })
        try {
            third.render()
            assertTrue(height in 40..52, "접은 상태도 기억한다: $height")
        } finally {
            third.close()
        }
    }

    /**
     * 버블은 대화 위에 떠 있다: 대화는 버블 위 끝 28dp 위에서부터 바탕색으로 옅어지며 버블 뒤로 들어가고, 버블 둘레·입력창 아래는 바탕색이다(LEADER-862).
     * 맨 아래에서 마지막 메시지(빨간 띠)는 버블 위에서 끝나고, 위로 올렸을 때 뜨는 '맨 아래로'는 버블 위에 있다(누르면 마지막 메시지로).
     */
    @Test
    fun bubbleFloatsOverConversationAndLastMessageEndsAboveIt() {
        val body = (1..24).joinToString(",") { """{"type":"text","text":"$it. 용량을 비우셨는데도 배포가 안 나간 건, 실패 직후에 걸어 둔 고정 대기 타이머 때문이에요."}""" } +
            """,{"type":"box","bg":"danger","height":24,"width":"fill"}"""
        val dock = """{"type":"column","spacing":"xs","children":[{"type":"box","bg":"info","height":6,"width":"fill"},
            ${row("LEADER-590", "진행 띠를 버블로", dot, "구축")}]}"""
        val screen = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,"body":[$body],"dock":$dock,
               "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
        )
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope(), LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        val danger = LightMoonletColors.danger.toArgb()
        val info = LightMoonletColors.info.toArgb()
        fun rows(b: Bitmap, color: Int) = (0 until HEIGHT * DENSITY).filter { y -> (0 until WIDTH * DENSITY step 4).any { b.getColor(it, y) == color } }
        try {
            var t = 0L
            fun frames() = repeat(30) { scene.render(t); t += 16_000_000L }
            frames()
            val atBottom = Bitmap.makeFromImage(scene.render(t))
            val bubbleTop = rows(atBottom, info).first()
            val lastEnd = rows(atBottom, danger).last()
            assertTrue(lastEnd < bubbleTop, "마지막 메시지($lastEnd)가 버블 위 끝($bubbleTop) 위에서 끝난다")

            val mid = Offset(WIDTH * DENSITY / 2f, HEIGHT * DENSITY / 3f)
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(6) { scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, -10f)); frames() }
            val scrolledImage = scene.render(t)
            System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { dir ->
                java.io.File(dir, "png").apply { mkdirs() }.resolve("tf-dock-scrolled.phone.png")
                    .writeBytes(scrolledImage.encodeToData(org.jetbrains.skia.EncodedImageFormat.PNG)!!.bytes)
            }
            val scrolled = Bitmap.makeFromImage(scrolledImage)
            assertEquals(bubbleTop, rows(scrolled, info).first(), "버블은 대화와 함께 움직이지 않는다")
            fun changed(ys: IntRange) = ys.sumOf { y -> (0 until WIDTH * DENSITY step 3).count { x -> atBottom.getColor(x, y) != scrolled.getColor(x, y) } }
            val solidFrom = bubbleTop + (BottomFadeBand - BottomFadeAbove).value.toInt() * DENSITY
            assertEquals(0, changed(solidFrom until HEIGHT * DENSITY), "버블 위 끝 + 12dp 아래는 바탕색 — 버블 둘레·입력창 아래로 대화가 비치지 않는다(LEADER-862)")
            assertTrue(changed(0 until bubbleTop - BottomFadeAbove.value.toInt() * DENSITY) > 0, "fade 위로는 대화가 그대로 움직인다(덮는 고정 칸이 아니다)")

            // '맨 아래로'(40dp)는 버블 위 끝에서 8dp 위 — 거기를 누르면 마지막 메시지로 돌아간다
            click(scene, WIDTH / 2f, bubbleTop / DENSITY.toFloat() - 8f - 20f)
            frames()
            val back = Bitmap.makeFromImage(scene.render(t))
            assertEquals(lastEnd, rows(back, danger).last(), "'맨 아래로'가 버블 위에서 눌린다")
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
