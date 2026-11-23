package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.jetbrains.skia.EncodedImageFormat

/**
 * 대화 답 안 UI 블록(렌더러 35, UX-286 — 집주인 결정 UP-292·293). 답 데이터는 서버 markdown.doc()가 실제로 낸 것
 * (resources/griffin/chat-ui-doc.json — server tests/test_chat_ui.py가 씀): 템플릿 다섯 개(stats 4칸 · steps · card · actions · gallery 8장)와
 * 흘러오는 중 블록(ui_wait). 360dp 폭에 그려 build/chat-ui/에 남기고(MOONLET_UI_SNAPSHOT_DIR가 있으면 png/native-chat-ui*.png도),
 * 사람이 누르는 버튼·사진을 실제로 눌러 대화 화면 동작(복사·링크·앱 안 화면·큰 사진 보기)으로 이어지는지 본다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ChatUiTest {
    private val out = File("build/chat-ui").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val fixture = json.parseToJsonElement(javaClass.getResource("/griffin/chat-ui-doc.json")!!.readText()).jsonObject
    private val done = json.decodeFromJsonElement(ListSerializer(DocBlock.serializer()), fixture.getValue("done"))
    private val live = json.decodeFromJsonElement(ListSerializer(DocBlock.serializer()), fixture.getValue("live"))

    @Test
    fun serverBlocksDecode() {
        assertEquals(listOf("p", "ui", "ui", "p", "ui", "ui", "ui"), done.map { it.t })
        done.filter { it.t == "ui" }.forEach { assertNotNull(it.node, "ui 블록에 노드"); assertTrue(it.runs.isNotEmpty(), "대체 글") }
        assertEquals("ui_wait", live.last().t)
    }

    /** 찾기(ChatFind)·답 복사(ChatBubble)는 plainText를 쓴다 — ui 블록은 대체 글(runs), ui_wait는 뺀다. */
    @Test
    fun findAndCopyUseFallbackText() {
        val text = done.plainText()
        assertTrue("트럭 부르기" in text && "택배 도착" in text && "지도 열기" in text, text)
        assertTrue("그리는 중" !in live.plainText())
        assertTrue("트럭" in ChatItem("ev:1", "answer", doc = done).findText())
    }

    @Test
    fun drawAt360() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png").apply { mkdirs() } }
        for ((name, blocks, mode) in listOf(
            Triple("native-chat-ui", done, ThemeMode.LIGHT),
            Triple("native-chat-ui.dark", done, ThemeMode.DARK),
            Triple("native-chat-ui-live", live, ThemeMode.LIGHT),
        )) {
            val png = draw(mode, 1500) { DocView(blocks, {}, { _, _ -> }) }
            File(out, "$name.phone.png").writeBytes(png)
            dir?.let { File(it, "$name.phone.png").writeBytes(png) }
        }
    }

    /**
     * tf 티켓 본문·결과 폭(304dp = 360 − 화면 여백 16×2 − 묶음 안쪽 md 12×2, screens/tf.py) — issue #797:
     * stats 4칸이 2×2, gallery 8장이 3·3·2로, 상한 길이 그대로의 label(10자)·caption(16자)이 잘리지 않고 보여야 한다.
     */
    @Test
    fun drawAt304() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png").apply { mkdirs() } }
        for ((name, mode) in listOf("native-chat-ui.w304" to ThemeMode.LIGHT, "native-chat-ui.w304.dark" to ThemeMode.DARK)) {
            val png = draw(mode, 1500, horizontal = 28) { DocView(done, {}, { _, _ -> }) }
            File(out, "$name.phone.png").writeBytes(png)
            dir?.let { File(it, "$name.phone.png").writeBytes(png) }
        }
    }

    // ── 누르기: 블록 하나를 왼쪽 위에 그리고 첫 버튼·사진 자리(20dp, 20dp)를 누른다 ──

    private fun block(node: String) = DocBlock("ui", node = json.parseToJsonElement(node).jsonObject)

    private fun button(action: String) = block("""{"type":"button","label":"눌러요","variant":"tonal","action":$action}""")

    @Test
    fun copyGoesToChatCopy() {
        val got = tap(button("""{"type":"copy","text":"서울시 어딘가 1","message":"주소를 복사했어요"}"""))
        assertEquals(listOf("copy:서울시 어딘가 1:주소를 복사했어요"), got)
    }

    @Test
    fun openUrlAndNavigateGoToChatLinks() {
        assertEquals(listOf("open:https://maps.example.com"), tap(button("""{"type":"open_url","url":"https://maps.example.com"}""")))
        assertEquals(listOf("open:moonlet://griffin/12"), tap(button("""{"type":"navigate","route":"griffin/12","params":{}}""")))
        assertEquals(listOf("open:moonlet://tf/LEADER-1?x=1"), tap(button("""{"type":"navigate","route":"tf/LEADER-1","params":{"x":"1"}}""")))
    }

    /** gallery 사진(누르면 open_url로 자기 사진)은 브라우저가 아니라 앱 안 큰 사진 보기로 연다. */
    @Test
    fun galleryPhotoOpensInAppViewer() {
        val photo = block("""{"type":"image","url":"https://example.com/0.jpg","aspect":1,"width":104,"bg":"track",
            "click":{"type":"open_url","url":"https://example.com/0.jpg"}}""")
        val got = mutableListOf<String>()
        val png = scene({ got += "open:$it" }, { _, _ -> }, photo) { s -> tapAt(s, Offset(20f, 20f)) }
        File(out, "gallery-viewer.phone.png").writeBytes(png)
        assertEquals(emptyList(), got, "브라우저로 열지 않는다")
    }

    @Test
    fun sheetOpensBottomSheet() {
        val b = button("""{"type":"sheet","title":"자세히","body":[{"type":"text","text":"시트 안 글"}]}""")
        val png = scene({}, { _, _ -> }, b) { s -> tapAt(s, Offset(20f, 20f)) }
        File(out, "sheet.phone.png").writeBytes(png)
    }

    private fun tap(b: DocBlock): List<String> {
        val got = mutableListOf<String>()
        scene({ got += "open:$it" }, { t, m -> got += "copy:$t:$m" }, b) { s -> tapAt(s, Offset(20f, 20f)) }
        return got
    }

    private fun tapAt(s: ImageComposeScene, dp: Offset) {
        val at = Offset(dp.x * 2, dp.y * 2)
        s.sendPointerEvent(PointerEventType.Move, at)
        s.sendPointerEvent(PointerEventType.Press, at)
        s.sendPointerEvent(PointerEventType.Release, at)
    }

    private fun scene(open: OpenLink, copy: (String, String) -> Unit, b: DocBlock, act: (ImageComposeScene) -> Unit): ByteArray {
        val scene = ImageComposeScene(360 * 2, 780 * 2, Density(2f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    CompositionLocalProvider(LocalChatBase provides "https://moonlet.example") { DocView(listOf(b), open, copy) }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(16_000_000L)
            act(scene)
            scene.render(400_000_000L)
            return scene.render(1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
        } finally {
            scene.close()
        }
    }

    private fun draw(mode: ThemeMode, heightDp: Int, horizontal: Int = 16, content: @Composable () -> Unit): ByteArray {
        val scene = ImageComposeScene(360 * 2, heightDp * 2, Density(2f)) {
            MoonletTheme(mode, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    // 대화 답은 화면 좌우 16dp 안에 그려진다(tf 티켓 본문은 28dp)
                    Box(Modifier.padding(horizontal = horizontal.dp, vertical = 16.dp)) { content() }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(16_000_000L)
            return scene.render(1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
        } finally {
            scene.close()
        }
    }
}
