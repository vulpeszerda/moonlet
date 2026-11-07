package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.LocalKeyboardInsets
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.shell.PhoneFrame
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 키보드가 열리면 입력창·거르기 칸이 키보드 바로 위에 붙는다(DV-593, 집주인 지시 LEADER-589).
 * Android 0.1.58에서 둘 다 키보드 높이만큼 더 떠올랐다 — 화면 틀(PhoneFrame)이 아래 여백을 safeDrawing(키보드 포함)으로 세어,
 * 앱 뿌리가 이미 뺀 키보드 높이가 한 번 더 들었다(#366). 예전 시험은 키보드가 열리면 아래 몫을 0으로 넣어 이 길을 못 봤다.
 * 여기서는 Android처럼 깐다: 화면 전체 높이 · 상태 표시줄·내비게이션 바 · 키보드(아래 몫 = max(내비게이션 바, 키보드)) ·
 * 앱 뿌리(MoonletApp)와 같은 키보드 여백.
 * [MOONLET_UI_SNAPSHOT_DIR]이 있으면 `keyboard-chat.phone.png`·`keyboard-filter.dark.phone.png`(키보드 자리는 회색)를 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class KeyboardInsetTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 그리핀 대화(서버 cc.session 모양): 대화 · 입력창 위 tf 진행 띠(dock) · 입력창
    private val chat = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,
           "body":[${(1..30).joinToString(",") { """{"type":"text","text":"$it. 용량을 비우셨는데도 배포가 안 나간 건, 실패 직후에 걸어 둔 고정 대기 타이머 때문이에요."}""" }}],
           "dock":{"type":"column","spacing":"xs","children":[${listOf("LEADER-589" to "키보드 여백 고치기", "LEADER-590" to "진행 띠를 버블로").joinToString(",") { (id, title) ->
               """{"type":"column","spacing":"none","width":"fill","padding":["xs","none"],"click":{"type":"open_menu","key":"tf"},"children":[
                   {"type":"row","align":"center","spacing":"sm","children":[{"type":"status","label":"","tone":"live","style":"dot"},
                     {"type":"text","text":"$id","style":"label_small","color":"text_muted"},{"type":"text","text":"$title","style":"body_medium","max_lines":1,"weight":1}]},
                   {"type":"text","text":"구축 · DV-59x — 처리 중","style":"body_small","color":"text_muted","max_lines":1}]}""" }}]},
           "composer":{"id":"msg","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    // 세션 목록(서버 cc.repo_sessions 모양): 세션 줄 · [+ 새 세션] · 거르기
    private val sessions = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/repo","title":"moonlet","search":{"placeholder":"세션 필터링"},
            "fab":{"type":"button","label":"새 세션","action":{"type":"navigate","route":"admin.cc/new","params":{"r":"1"}}},
            "body":[{"type":"card","variant":"list","children":[${(1..12).joinToString(",") { """{"type":"list_item","headline":"세션 $it","filter":"세션 $it",
               "action":{"type":"navigate","route":"admin.cc/session","params":{"s":"$it"}}}""" }}]}]}""",
    )

    private fun scene(screen: UiScreen, dark: Boolean, keyboard: Int, onSend: () -> Unit = {}): ImageComposeScene {
        val form = mutableStateMapOf<String, JsonElement>("msg" to JsonPrimitive("안녕"))
        val scope = RenderScope(baseUrl = "", form = form, onCommands = { c -> if (c.any { it["name"]?.jsonPrimitive?.content == "send" }) onSend() },
                                onEdit = { id, v -> form[id] = v })
        val chrome = ChromeVisibility(maxHidePx = 64f * DENSITY)
        val topBar = TopBarState()
        // Android: safeDrawing 아래 몫 = max(내비게이션 바, 키보드). 키보드 높이는 따로도 알려 준다.
        val bars = WindowInsets(top = STATUS.dp, bottom = maxOf(NAV, keyboard).dp)
        val ime = WindowInsets(bottom = keyboard.dp)
        return ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalExtraInsets provides bars, LocalKeyboardInsets provides ime) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        // 앱 뿌리(MoonletApp)와 같은 키보드 여백
                        Box(Modifier.windowInsetsPadding(keyboardInsets)) {
                            PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = { Box(Modifier.fillMaxWidth().height(BAR.dp)) }, chrome = chrome) {
                                CompositionLocalProvider(LocalChromeVisibility provides chrome, LocalTopBar provides topBar) {
                                    ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onRefresh = {}, onBack = {})
                                }
                            }
                        }
                        // 보고용 그림에서 키보드 자리를 알게 회색으로 덮는다(본문은 그 위에서 끝나므로 아무것도 가리지 않는다)
                        if (keyboard > 0) Box(Modifier.fillMaxSize()) {
                            Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(keyboard.dp).background(Color(0xFF9E9E9E))) {
                                Text("키보드", Modifier.align(Alignment.Center), color = Color.White)
                            }
                        }
                    }
                }
            }
        }
    }

    private fun frames(scene: ImageComposeScene): Image {
        for (f in 0 until 30) scene.render(f * FRAME)
        return scene.render(30 * FRAME)
    }

    private fun tap(scene: ImageComposeScene, x: Float, y: Float) {
        val at = Offset(x * DENSITY, y * DENSITY)
        scene.sendPointerEvent(PointerEventType.Move, at)
        scene.sendPointerEvent(PointerEventType.Press, at)
        scene.sendPointerEvent(PointerEventType.Release, at)
    }

    /** 입력창(48dp 알약, 아래 8dp)의 보내기 버튼은 키보드 위 끝에서 8 + 24dp 위에서 눌린다 — 키보드 높이만큼 더 떠 있으면 못 누른다. */
    @Test
    fun composerSitsRightAboveKeyboard() {
        for (keyboard in listOf(0, KEYBOARD)) {
            var sent = 0
            val s = scene(chat, dark = false, keyboard = keyboard) { sent++ }
            try {
                frames(s)
                val top = HEIGHT - maxOf(keyboard, NAV)  // 키보드가 없으면 내비게이션 바 위
                tap(s, WIDTH - 44f, top - 8f - 24f)
                frames(s)
                assertEquals(1, sent, "키보드 ${keyboard}dp: 보내기 버튼이 키보드(또는 내비게이션 바) 바로 위")
            } finally {
                s.close()
            }
        }
    }

    /** 거르기 버튼(56dp)은 키보드가 열리면 키보드 위 끝에서 8dp 위 — 그 줄에 거르기 면 색이 있고, 키보드 높이만큼 위에는 없다. */
    @Test
    fun filterSitsRightAboveKeyboard() {
        val s = scene(sessions, dark = true, keyboard = KEYBOARD)
        try {
            val bitmap = Bitmap.makeFromImage(frames(s))
            val face = DarkMoonletColors.surfaceRaised.toArgb()
            fun faceAt(yDp: Int) = (0 until WIDTH * DENSITY / 2).count { bitmap.getColor(it, yDp * DENSITY) == face }
            val kbTop = HEIGHT - KEYBOARD
            assertTrue(faceAt(kbTop - 8 - 28) > 20, "거르기 버튼이 키보드 바로 위: ${faceAt(kbTop - 8 - 28)}px")
            assertEquals(0, faceAt(kbTop - KEYBOARD - 8 - 28), "키보드 높이만큼 더 떠오르지 않는다")
        } finally {
            s.close()
        }
    }

    @Test
    fun framesForReport() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return
        File(dir, "png").mkdirs()
        for ((name, screen, dark) in listOf(Triple("keyboard-chat.phone", chat, false), Triple("keyboard-filter.dark.phone", sessions, true))) {
            val s = scene(screen, dark, KEYBOARD)
            try {
                frames(s)
                // 거르기는 펼친 칸으로 그린다(돋보기 버튼: 키보드 위 끝에서 8 + 28dp 위, 화면 옆 여백 16 + 28dp)
                if (screen === sessions) tap(s, 16f + 28f, HEIGHT - KEYBOARD - 8f - 28f)
                File(dir, "png/$name.png").writeBytes(frames(s).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            } finally {
                s.close()
            }
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 780
        const val DENSITY = 2
        const val STATUS = 24
        const val NAV = 24
        const val KEYBOARD = 300
        const val BAR = 76
        const val FRAME = 16_000_000L
    }
}
