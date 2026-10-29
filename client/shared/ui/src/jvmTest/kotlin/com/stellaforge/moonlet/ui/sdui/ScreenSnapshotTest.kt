package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.TextScale
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import org.jetbrains.skia.Rect
import org.jetbrains.skia.Surface as SkSurface
import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 서버 테스트(test_ui_snapshot.py)가 쓴 화면 JSON마다 폰 화면 그림을 만든다. scripts/ui-snapshot.sh가 부른다.
 * MOONLET_UI_SNAPSHOT_DIR이 없으면 아무것도 하지 않는다(평소 테스트에 영향 없음).
 *   <dir>/png/<이름>.phone.png      — 360×780dp 폰 첫 화면, 라이트(맨 위 64dp는 상단 바)
 *   <dir>/png/<이름>.dark.phone.png — 같은 화면, 다크
 *   <dir>/png/<이름>.x130.phone.png — 라이트, 글자 1.3배('나' 화면의 '아주 크게')
 *   <dir>/png/<이름>.full.png       — 360dp 폭, 내용 끝까지(라이트)
 */
class ScreenSnapshotTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun drawScreens() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val files = File(dir, "json").listFiles { f -> f.extension == "json" }.orEmpty().sortedBy { it.name }
        assertTrue(files.isNotEmpty(), "화면 JSON이 없어요: $dir/json")
        val out = File(dir, "png").apply { mkdirs() }
        for (file in files) {
            val element = withoutImageUrls(json.parseToJsonElement(file.readText()))
            val screen = json.decodeFromJsonElement<UiScreen>(element)
            val name = file.nameWithoutExtension
            File(out, "$name.phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT)))
            File(out, "$name.dark.phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, ThemeMode.DARK)))
            File(out, "$name.x130.phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, textScale = TextScale.XLARGE.factor)))
            File(out, "$name.full.png").writeBytes(png(cropToContent(draw(screen, FULL_HEIGHT))))
        }
        // 서버 응답 전 뼈대(AR-15): 저장된 모양 하나를 밝은·어두운 테마로.
        File(out, "_skeleton.phone.png").writeBytes(png(draw(null, PHONE_HEIGHT, skeleton = SKELETON_SAMPLE)))
        File(out, "_skeleton.dark.phone.png").writeBytes(png(draw(null, PHONE_HEIGHT, ThemeMode.DARK, skeleton = SKELETON_SAMPLE)))
    }

    private fun draw(
        screen: UiScreen?,
        heightDp: Int,
        mode: ThemeMode = ThemeMode.LIGHT,
        textScale: Float = 1f,
        skeleton: List<String> = emptyList(),
    ): Image {
        val scene = ImageComposeScene(WIDTH * DENSITY, heightDp * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(mode, textScale) { Phone(screen, skeleton) }
        }
        try {
            // 상단 바 제목은 첫 프레임의 효과(DisposableEffect)로 채워지니 한 번 더 그린다.
            scene.render(0)
            return scene.render(FRAME_NANOS)
        } finally {
            scene.close()
        }
    }

    /** 앱 Shell의 폰 배치: 상단 바(뒤로 가기·제목) 아래에 실제 화면과 같은 ServerScreenContent. */
    @Composable
    private fun Phone(screen: UiScreen?, skeleton: List<String>) {
        val route = screen?.route ?: "skeleton/sample"
        val entry = remember { UiEntry(route, screen?.params.orEmpty(), skeleton).also { e -> screen?.let { e.show(it, keepEdits = false) } } }
        val topBar = remember { TopBarState() }
        val scope = remember { RenderScope(baseUrl = "", form = entry.form, onCommands = {}, onEdit = { _, _ -> }) }
        val sub = "/" in route
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            Column {
                Surface(Modifier.fillMaxWidth().height(TOP_BAR.dp), color = MaterialTheme.colorScheme.surface) {
                    Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(if (sub) MoonletIcons.Back else MoonletIcons.Menu, contentDescription = null)
                        val title = topBar.title
                        Text(
                            title ?: "Moonlet",
                            color = if (title == null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                            style = MaterialTheme.typography.titleLarge,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.padding(start = 16.dp),
                        )
                    }
                }
                CompositionLocalProvider(LocalTopBar provides topBar) {
                    ServerScreenContent(
                        screen = screen,
                        title = screen?.title.orEmpty(),
                        skeleton = entry.skeleton,
                        scope = scope,
                        listState = remember { LazyListState() },
                        loading = false,
                        error = null,
                        onRefresh = {},
                        onBack = if (sub) ({}) else null,
                    )
                }
            }
        }
    }

    /** image 노드는 네트워크 없이 빈 자리로 그린다. */
    private fun withoutImageUrls(element: JsonElement): JsonElement = when (element) {
        is JsonObject -> JsonObject(
            element.filterKeys { !(element.type == "image" && it == "url") }.mapValues { withoutImageUrls(it.value) },
        )
        is JsonArray -> JsonArray(element.map(::withoutImageUrls))
        else -> element
    }

    /** 아래쪽 빈 배경을 잘라 낸다(맨 아래 줄과 색이 다른 마지막 줄 + 여백까지). */
    private fun cropToContent(image: Image): Image {
        val bitmap = Bitmap.makeFromImage(image)
        val pixels = bitmap.readPixels() ?: return image
        val row = image.width * 4
        val background = pixels.copyOfRange(pixels.size - row, pixels.size)
        var bottom = image.height - 1
        while (bottom > 0 && pixels.copyOfRange(bottom * row, (bottom + 1) * row).contentEquals(background)) bottom--
        val height = minOf(image.height, bottom + 1 + MARGIN * DENSITY)
        val surface = SkSurface.makeRasterN32Premul(image.width, height)
        surface.canvas.drawImageRect(image, Rect.makeWH(image.width.toFloat(), height.toFloat()), Rect.makeWH(image.width.toFloat(), height.toFloat()))
        return surface.makeImageSnapshot()
    }

    private fun png(image: Image): ByteArray = image.encodeToData(EncodedImageFormat.PNG)!!.bytes

    private companion object {
        const val WIDTH = 360
        const val PHONE_HEIGHT = 780
        const val FULL_HEIGHT = 6000
        const val TOP_BAR = 64
        const val DENSITY = 2
        const val MARGIN = 24
        const val FRAME_NANOS = 16_000_000L
        val SKELETON_SAMPLE = listOf("s", "l", "l", "l", "c2", "s", "L", "L", "b")
    }
}
