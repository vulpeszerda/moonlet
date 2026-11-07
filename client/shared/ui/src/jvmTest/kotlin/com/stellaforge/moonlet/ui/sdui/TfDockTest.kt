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
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 그리핀 입력창 위 tf 진행 띠(LEADER-587): 화면 dock(렌더러 18) + disclosure head·scroll.
 * 기본은 접힌 한 줄(입력창 한 줄 높이 안), 누르면 한 줄짜리 행, 행을 누르면 진행 메모. 펼친 목록은 높이 한도 안에서 스크롤.
 * dock은 대화와 함께 스크롤되지 않는다(입력창·"맨 아래로"와 겹치지 않음).
 */
@OptIn(ExperimentalComposeUiApi::class)
class TfDockTest {
    private val json = Json { ignoreUnknownKeys = true }

    private fun row(id: String, title: String, mark: String, memo: String) = """
        {"type":"disclosure","title":"$id $title","head":{"type":"row","align":"center","spacing":"sm","children":[
            $mark,{"type":"text","text":"$id","style":"label_small","color":"text_muted"},
            {"type":"text","text":"$title","style":"body_medium","max_lines":1,"weight":1}]},
         "children":[{"type":"text","text":"$memo","style":"body_small","color":"text_muted","max_lines":3},
                     {"type":"button","label":"tf에서 보기","variant":"text","action":{"type":"open_menu","key":"tf"}}]}"""

    // 서버 cc.tf_band 모양(집주인 스크린샷의 지시 셋 + 내 답 기다림 하나, 행 여덟 개로 높이 한도를 넘긴다)
    private val band = json.decodeFromString<JsonObject>(
        """{"type":"disclosure","title":"tf 진행 중 8 · 답 기다림 1","scroll":true,
            "head":{"type":"row","align":"center","spacing":"sm","children":[
              {"type":"text","text":"tf 진행 중 8","style":"label_medium","color":"text_muted"},
              {"type":"status","label":"답 기다림 1","tone":"human","style":"pill"}]},
            "children":[${row("LEADER-583", "세션 목록 검색 넓히기", """{"type":"status","label":"내 답","tone":"human","style":"pill"}""", "구축 · DV-583 — 머지 요청 대기")},
              ${(4..10).joinToString(",") { row("LEADER-58$it", "세션 목록 '진행 중' 아이콘을 새로고침 화살표에서 돌아가는 원형 스피너로 바꾸기", """{"type":"status","label":"","tone":"live","style":"dot"}""", "구축 · DV-585 — PR #364 머지 대기 후 시작") }}]}""",
    )

    private fun scope() = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })

    private fun click(scene: ImageComposeScene, at: Offset) {
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
    }

    @Test
    fun foldedLineOpensToOneLineRowsAndRowOpensMemoWithinHeightLimit() {
        var height = 0
        val limit = 260 // dp — 폰 본문 자리(약 700dp)의 30% + 머리 줄 48dp 남짓
        val scene = ImageComposeScene(WIDTH * DENSITY, 800 * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Box(Modifier.fillMaxWidth().heightIn(max = limit.dp).onSizeChanged { height = it.height / DENSITY }) {
                    UiNode(band, scope(), Modifier.fillMaxWidth())
                }
            }
        }
        try {
            scene.render()
            val folded = height
            assertTrue(folded in 40..52, "접힌 띠는 입력창 한 줄 높이 안(40~52dp): $folded")

            click(scene, Offset(100f * DENSITY, folded / 2f * DENSITY)) // 접힌 줄을 누른다
            scene.render()
            val open = height
            assertEquals(limit, open, "펼친 띠는 높이 한도까지만 — 넘는 행은 그 안에서 스크롤")

            // 첫 행(머리 줄 아래 한 줄, 약 48dp)을 누르면 진행 메모가 펼쳐진다 — 높이는 그대로(한도 안에서 스크롤)
            click(scene, Offset(150f * DENSITY, (folded + 4 + 22f) * DENSITY))
            scene.render()
            assertEquals(limit, height)

            // 행 하나 높이: 한 줄짜리(제목이 꺾이지 않는다)
            val one = json.decodeFromString<JsonObject>(row("LEADER-586", "세션 목록 '진행 중' 아이콘을 새로고침 화살표에서 돌아가는 원형 스피너로 바꾸기",
                """{"type":"status","label":"","tone":"live","style":"dot"}""", "메모"))
            var rowHeight = 0
            val s2 = ImageComposeScene(WIDTH * DENSITY, 200 * DENSITY, Density(DENSITY.toFloat())) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    Box(Modifier.fillMaxWidth().onSizeChanged { rowHeight = it.height / DENSITY }) { UiNode(one, scope(), Modifier.fillMaxWidth()) }
                }
            }
            s2.render()
            s2.close()
            assertTrue(rowHeight in 40..52, "긴 제목도 행은 한 줄(40~52dp): $rowHeight")
            println("tf 띠 높이(dp): 접힘 $folded · 펼침 한도 $open · 행 하나 $rowHeight")
        } finally {
            scene.close()
        }
    }

    @Test
    fun dockStaysAboveComposerWhileConversationScrolls() {
        val body = (1..24).joinToString(",") { """{"type":"text","text":"$it. 용량을 비우셨는데도 배포가 안 나간 건, 실패 직후에 걸어 둔 고정 대기 타이머 때문이에요."}""" }
        val screen = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,"body":[$body],
               "dock":$band,
               "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
        )
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope(), LazyListState(), loading = false, error = null, onRefresh = {}, onBack = {})
                    }
                }
            }
        }
        try {
            var t = 0L
            fun frames() = repeat(30) { scene.render(t); t += 16_000_000L }
            frames()
            val before = Bitmap.makeFromImage(scene.render(t))
            val mid = Offset(WIDTH * DENSITY / 2f, HEIGHT * DENSITY / 3f)
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(6) { scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, -10f)); frames() }
            val afterImage = scene.render(t)
            System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { dir ->
                java.io.File(dir, "png").apply { mkdirs() }.resolve("tf-dock-scrolled.phone.png")
                    .writeBytes(afterImage.encodeToData(org.jetbrains.skia.EncodedImageFormat.PNG)!!.bytes)
            }
            val after = Bitmap.makeFromImage(afterImage)
            // 입력창 카드와 그 위 접힌 띠 자리(아래 110dp — 띠 위 선은 약 117dp)는 대화를 올려도 그대로:
            // 대화가 비치지 않고, "맨 아래로" 버튼도 그 위에 뜬다
            val top = (HEIGHT - 110) * DENSITY
            val bottom = HEIGHT * DENSITY
            var changed = 0
            for (y in top until bottom) for (x in 0 until WIDTH * DENSITY step 3) if (before.getColor(x, y) != after.getColor(x, y)) changed++
            assertEquals(0, changed, "접힌 띠 자리는 대화 스크롤에 움직이지 않는다")
            // 대화 쪽은 실제로 움직였다(시험이 헛돌지 않게)
            var moved = 0
            for (y in 200 * DENSITY until 300 * DENSITY step 2) if (before.getColor(WIDTH, y) != after.getColor(WIDTH, y)) moved++
            assertTrue(moved > 0, "대화는 올라갔다")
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
