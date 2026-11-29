package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.graphics.Color
import kotlinx.serialization.json.JsonPrimitive
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.TextScale
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.DEFAULT_SKELETON
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.core.ui.skeletonOf
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.ReadingText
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
 *   <dir>/png/<이름>.ime.phone.png  — 입력 칸이 있는 화면만, 키보드가 열렸을 때 보이는 위쪽(라이트)
 *   <dir>/png/<이름>.dark.tall.png  — 대화 화면(composer)만, 360×1300dp 다크(긴 답 전체)
 *   <dir>/png/<이름>.skeleton.phone.png — 이 화면을 받기 전에 보이는 뼈대(라이트)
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
            // 입력 칸이 있는 화면은 키보드가 열렸을 때 보이는 만큼도 그린다(#217 — 본문 끝 버튼이 키보드에 가렸다).
            // 맨 아래 입력창(composer, 렌더러 8)은 키보드 바로 위 = 줄인 화면의 맨 아래에 와야 한다.
            if (screen.composer != null || "\"text_field\"" in file.readText()) File(out, "$name.ime.phone.png").writeBytes(png(draw(screen, IME_HEIGHT)))
            // 대화 화면(composer)은 입력창이 맨 아래에 붙어 full.png가 내용으로 잘리지 않으므로, 긴 답 전체를 보게 키 큰 다크 그림을 더한다(DV-411).
            if (screen.composer != null) File(out, "$name.dark.tall.png").writeBytes(png(draw(screen, TALL_HEIGHT, ThemeMode.DARK)))
            // 서버 응답 전 뼈대(AR-15): 이 화면을 한 번 받은 뒤 저장되는 모양 그대로.
            File(out, "$name.skeleton.phone.png").writeBytes(png(draw(null, PHONE_HEIGHT, skeleton = skeletonOf(screen))))
            // 예약 작업 화면·폭을 준 폼 화면(max_width, 렌더러 26)은 데스크톱 폭으로도(LEADER-701 — 폰·데스크톱 둘 다 보고 고친다): <이름>.desktop.png
            if (name.startsWith("admin-cc-schedule") || screen.maxWidth != null) File(out, "$name.desktop.png").writeBytes(png(draw(screen, DESKTOP_HEIGHT, widthDp = DESKTOP_WIDTH)))
            // 브리핑 ⋮ 시트와 기사 모음 AI(UX-322): 화면·시트 본문을 데스크톱 폭으로, 라이트·다크
            if (name.startsWith("news-pick") || name == "news-menusheet") {
                for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
                    File(out, "$name.${suffix}desktop.png").writeBytes(png(draw(screen, DESKTOP_HEIGHT, mode, widthDp = DESKTOP_WIDTH)))
                }
            }
            // 브리핑 목록 넓은 창(UX-351 — 카드 여러 열 grid): 1600×881 창의 본문 칸 1340dp · 1100dp 창의 본문 칸 840dp,
            // 라이트·다크: <이름>.w1340.[dark.]desktop.png · <이름>.w840.[dark.]desktop.png (높이 881 = 집주인 창)
            if (name == "news" || name == "news-ai") {
                for (w in listOf(NEWS_WIDE, NEWS_MID)) for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
                    File(out, "$name.w$w.${suffix}desktop.png").writeBytes(png(draw(screen, NEWS_HEIGHT, mode, widthDp = w)))
                }
            }
            drawGriffin(out, name, screen, element)
            drawSearch(out, name, screen, element)
        }
        File(out, "_skeleton.dark.phone.png").writeBytes(png(draw(null, PHONE_HEIGHT, ThemeMode.DARK, skeleton = DEFAULT_SKELETON)))
    }

    /**
     * 렌더러 12 그리핀 장면(DV-432) — 다크, 폰 높이:
     *   <이름>.plus.dark.phone.png  — 카드 입력창의 [+] 바텀시트(사진 찍기·동영상 찍기·사진·동영상·파일 타일 + menu). 라이트는 <이름>.plus.phone.png
     *   <이름>.model.dark.phone.png — 입력창 모델 칩의 바텀시트
     *   <이름>.sheet.dark.phone.png — 화면에서 처음 나오는 다른 sheet 명령(세션 메뉴 등). 라이트는 <이름>.sheet.phone.png
     *   <이름>.attach.dark.phone.png — 입력창에 사진 1 · 파일 1 · 올리는 중 1 · 동영상 2(올리는 중 42% · 다 올림)를 붙인 모습
     *   <이름>.open.dark.tall.png   — 접힌 도구 줄을 모두 펼친 대화
     *   <이름>.focus.[dark.]phone.png — 떠 있는 입력창을 눌러 펼친 모습(키보드 열림 높이, LEADER-523)
     *   <이름>.desktop.[focus.][dark.]png — 같은 화면을 데스크톱 폭 900dp로(접힘·펼침)
     */
    private fun drawGriffin(out: File, name: String, screen: UiScreen, element: JsonElement) {
        val composer = screen.composer
        val card = composer?.str("style") == "card"
        if (card) {
            val menu = composer!!.objects("menu")
            for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {  // 라이트도(DV-455 — 집주인 기준 그림이 라이트)
                File(out, "$name.plus.${suffix}phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, mode, overlay = "세션에 추가" to { scope ->
                    PlusSheetContent(PlusTiles({}, {}, {}, {}), menu, scope)
                })))
            }
            composer.objects("tools").firstOrNull()?.obj("action")?.takeIf { it.type == "sheet" }?.let { sheet ->
                File(out, "$name.model.dark.phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, ThemeMode.DARK, overlay = sheetOverlay(sheet))))
            }
            // 둘째 칩부터의 바텀시트(브랜치 칩, DV-608)와 그 안에서 처음 여는 시트(다른 브랜치로 전환): <이름>.tool<n>[.sub].[dark.]phone.png
            composer.objects("tools").drop(1).forEachIndexed { i, tool ->
                val sheet = tool.obj("action")?.takeIf { it.type == "sheet" } ?: return@forEachIndexed
                val sub = sheet["body"]?.let { firstSheet(it) }
                for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
                    File(out, "$name.tool${i + 1}.${suffix}phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, mode, overlay = sheetOverlay(sheet))))
                    sub?.let { File(out, "$name.tool${i + 1}.sub.${suffix}phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, mode, overlay = sheetOverlay(it)))) }
                }
            }
            val files = JsonArray(listOf(
                attachment("화면.png", "image/png", fileId = "st_1-화면.png", data = SAMPLE_PNG),
                attachment("VID_1106.mp4", "video/mp4", uploading = true, progress = 42),  // 나눠 올리는 동영상(LEADER-549)
                attachment("VID_1105.mp4", "video/mp4", fileId = "st_3-VID_1105.mp4"),
                attachment("11월 견적서.pdf", "application/pdf", fileId = "st_2-11월 견적서.pdf"),
                attachment("로그.zip", "application/zip", uploading = true),
            ))
            File(out, "$name.attach.dark.phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, ThemeMode.DARK, form = mapOf("files" to files))))
            // 떠 있는 입력창의 펼친 모습(LEADER-523): 폰(키보드 열림 = 줄인 높이)과 데스크톱 폭, 라이트·다크
            for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
                File(out, "$name.focus.${suffix}phone.png").writeBytes(png(draw(screen, IME_HEIGHT, mode, focus = true)))
                File(out, "$name.desktop.${suffix}png").writeBytes(png(draw(screen, DESKTOP_HEIGHT, mode, widthDp = DESKTOP_WIDTH)))
                File(out, "$name.desktop.focus.${suffix}png").writeBytes(png(draw(screen, DESKTOP_HEIGHT, mode, focus = true, widthDp = DESKTOP_WIDTH)))
            }
            // 칩이 둘 이상이면 칩 줄을 조금 민 모습과 끝까지 민 모습(LEADER-625 — 마지막 칩도 보내기와 8dp 떨어진다,
            // LEADER-864 — 밀어 볼 것이 남은 쪽 끝이 흐리다): <이름>.focus.mid.[dark.]phone.png · <이름>.focus.end.[dark.]phone.png
            if (composer.objects("tools").size >= 2) {
                for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
                    File(out, "$name.focus.mid.${suffix}phone.png").writeBytes(png(draw(screen, IME_HEIGHT, mode, focus = true, scrollChips = 0.5f)))
                    File(out, "$name.focus.end.${suffix}phone.png").writeBytes(png(draw(screen, IME_HEIGHT, mode, focus = true, scrollChips = 1000f)))
                }
            }
        }
        val other = (screen.actions.orEmpty() + screen.body).firstNotNullOfOrNull { firstSheet(it) }
        other?.let {
            for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {  // ⋮ 메뉴도 라이트(LEADER-505·506)
                File(out, "$name.sheet.${suffix}phone.png").writeBytes(png(draw(screen, PHONE_HEIGHT, mode, overlay = sheetOverlay(it))))
            }
        }
        if ("\"disclosure\"" in element.toString()) {
            val opened = json.decodeFromJsonElement<UiScreen>(openDisclosures(element))
            File(out, "$name.open.dark.tall.png").writeBytes(png(draw(opened, TALL_HEIGHT, ThemeMode.DARK)))
        }
    }

    /**
     * 화면 search(렌더러 15, DV-570) — 거르기 칸을 연 모습(키보드 열림 높이). 찾는 말은 첫 filter 글의 첫 낱말:
     *   <이름>.search.[dark.]phone.png · <이름>.search.desktop.png(데스크톱 폭) · <이름>.search.none.phone.png(맞는 것 없음)
     *   · <이름>.list.desktop.png(거르기 전 목록을 데스크톱 폭으로)
     */
    private fun drawSearch(out: File, name: String, screen: UiScreen, element: JsonElement) {
        if (screen.search == null) return
        val query = firstFilter(element)?.split(' ')?.firstOrNull().orEmpty()
        for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
            File(out, "$name.search.${suffix}phone.png").writeBytes(png(draw(screen, IME_HEIGHT, mode, search = ScreenSearchState(true, query))))
        }
        File(out, "$name.search.desktop.png").writeBytes(png(draw(screen, DESKTOP_HEIGHT, search = ScreenSearchState(true, query), widthDp = DESKTOP_WIDTH)))
        File(out, "$name.list.desktop.png").writeBytes(png(draw(screen, DESKTOP_HEIGHT, widthDp = DESKTOP_WIDTH)))  // 거르기 전 목록(LEADER-581)
        File(out, "$name.search.none.phone.png").writeBytes(png(draw(screen, IME_HEIGHT, search = ScreenSearchState(true, "없는말"))))
        // 렌더러 16(DV-577): 제목에 없는 말이라도 서버가 대화에서 찾은 세션(마지막 search_key)은 남고, 맞은 글 조각을 칠해 보인다
        //   <이름>.search.content.[dark.]phone.png
        val key = searchKeys(element).lastOrNull() ?: return
        val hits = SearchHits(listOf("가이드"), mapOf(key to "…README 첫 줄은 ‘# Moonlet — 작업 가이드’예요. 그 아래는 설치 방법과 실행 순서가 이어져요"))
        for ((suffix, mode) in listOf("dark." to ThemeMode.DARK, "" to ThemeMode.LIGHT)) {
            File(out, "$name.search.content.${suffix}phone.png")
                .writeBytes(png(draw(screen, IME_HEIGHT, mode, search = ScreenSearchState(true, "가이드", hits))))
        }
    }

    private fun searchKeys(node: JsonElement): List<String> = when (node) {
        is JsonObject -> listOfNotNull(node.str("search_key")) + node.values.flatMap { searchKeys(it) }
        is JsonArray -> node.flatMap { searchKeys(it) }
        else -> emptyList()
    }

    private fun firstFilter(node: JsonElement): String? = when (node) {
        is JsonObject -> node.str("filter") ?: node.values.firstNotNullOfOrNull { firstFilter(it) }
        is JsonArray -> node.firstNotNullOfOrNull { firstFilter(it) }
        else -> null
    }

    private fun sheetOverlay(sheet: JsonObject): Pair<String, @Composable (RenderScope) -> Unit> =
        sheet.str("title").orEmpty() to { scope -> SheetBody(sheet, scope) }

    private fun firstSheet(node: JsonElement): JsonObject? = when (node) {
        is JsonObject -> if (node.type == "sheet") node else node.values.firstNotNullOfOrNull { firstSheet(it) }
        is JsonArray -> node.firstNotNullOfOrNull { firstSheet(it) }
        else -> null
    }

    private fun openDisclosures(node: JsonElement): JsonElement = when (node) {
        is JsonObject -> JsonObject(node.mapValues { openDisclosures(it.value) } + if (node.type == "disclosure") mapOf("open" to JsonPrimitive(true)) else emptyMap())
        is JsonArray -> JsonArray(node.map(::openDisclosures))
        else -> node
    }

    private fun attachment(name: String, mime: String, fileId: String? = null, data: String? = null, uploading: Boolean = false, progress: Int? = null) = JsonObject(buildMap {
        put("name", JsonPrimitive(name)); put("mime", JsonPrimitive(mime)); put("key", JsonPrimitive(name))
        fileId?.let { put("file_id", JsonPrimitive(it)) }
        data?.let { put("data", JsonPrimitive(it)) }
        if (uploading) put("uploading", JsonPrimitive(true))
        progress?.let { put("progress", JsonPrimitive(it)) }
    })

    private fun draw(
        screen: UiScreen?,
        heightDp: Int,
        mode: ThemeMode = ThemeMode.LIGHT,
        textScale: Float = 1f,
        skeleton: List<String> = emptyList(),
        overlay: Pair<String, @Composable (RenderScope) -> Unit>? = null,
        form: Map<String, JsonElement> = emptyMap(),
        focus: Boolean = false,
        widthDp: Int = WIDTH,
        search: ScreenSearchState? = null,
        scrollChips: Float = 0f,
    ): Image {
        val scene = ImageComposeScene(widthDp * DENSITY, heightDp * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(mode, textScale) { Phone(screen, skeleton, overlay, form, search) }
        }
        try {
            // 상단 바 제목은 첫 프레임의 효과(DisposableEffect)로 채워지니 한 번 더 그린다.
            // 상단 바 색은 화면 바탕(bg_grouped)을 받은 뒤 바뀌며 움직인다(#181) — 프레임을 이어 그려 다 바뀐 뒤를 본다.
            for (frame in 0 until 60) scene.render(frame * FRAME_NANOS)
            if (focus) {
                // 떠 있는 카드 입력창(LEADER-523)은 누르면 펼친다 — 접힌 알약 가운데(아래 여백 8 + 알약 반 29)를 누른다.
                val at = Offset(widthDp / 2f * DENSITY, (heightDp - 8 - 29f) * DENSITY)
                scene.sendPointerEvent(PointerEventType.Press, at)
                scene.sendPointerEvent(PointerEventType.Release, at)
                for (frame in 60 until 90) scene.render(frame * FRAME_NANOS)
                if (scrollChips > 0f) {
                    // 펼친 카드 아랫줄(아래 여백 8 · 안쪽 8 · 칩 반 20)의 칩 줄을 가로로 scrollChips만큼 민다(데스크톱 가로 휠과 같은 길)
                    val row = Offset(widthDp / 3f * DENSITY, (heightDp - 8 - 8 - 20f) * DENSITY)
                    scene.sendPointerEvent(PointerEventType.Scroll, row, scrollDelta = Offset(scrollChips, 0f))
                    for (frame in 90 until 120) scene.render(frame * FRAME_NANOS)
                    return scene.render(120 * FRAME_NANOS)
                }
                return scene.render(90 * FRAME_NANOS)
            }
            return scene.render(60 * FRAME_NANOS)
        } finally {
            scene.close()
        }
    }

    /** 앱 Shell의 폰 배치: 상단 바(뒤로 가기·제목) 아래에 실제 화면과 같은 ServerScreenContent. */
    @Composable
    private fun Phone(
        screen: UiScreen?,
        skeleton: List<String>,
        overlay: Pair<String, @Composable (RenderScope) -> Unit>? = null,
        form: Map<String, JsonElement> = emptyMap(),
        search: ScreenSearchState? = null,
    ) {
        val route = screen?.route ?: "skeleton/sample"
        val entry = remember {
            UiEntry(route, screen?.params.orEmpty(), skeleton).also { e -> screen?.let { e.show(it, keepEdits = false) }; e.form.putAll(form) }
        }
        val topBar = remember { TopBarState() }
        val scope = remember { RenderScope(baseUrl = "", form = entry.form, onCommands = {}, onEdit = { _, _ -> }) }
        val sub = "/" in route
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            Column {
                MoonletTopBar(topBar)
                CompositionLocalProvider(LocalTopBar provides topBar) {
                    ServerScreenContent(
                        screen = screen,
                        title = screen?.title.orEmpty(),
                        skeleton = entry.skeleton,
                        scope = scope,
                        listState = remember { LazyListState() },
                        loading = false,
                        error = null,
                        onBack = if (sub) ({}) else null,
                        search = search ?: entry.search,
                    )
                }
            }
            // 바텀시트(렌더러 12): 실제는 모달 창이라 장면에 안 잡히므로, 같은 면(SheetFrame)을 어두운 막 위 맨 아래에 그린다.
            overlay?.let { (title, content) ->
                Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.5f)), contentAlignment = Alignment.BottomCenter) {
                    ReadingText(screen.isChat) {  // 실제처럼 그리핀 대화 위 시트는 대화 글 크기로(색은 테마 그대로, LEADER-505)
                        Surface(shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp), color = sheetSurfaceColor()) {
                            Column { SheetHandle(); SheetFrame(title, {}) { content(scope) } }
                        }
                    }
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
        const val TALL_HEIGHT = 1300

        /** 키보드(약 300dp)를 뺀 폰 높이. 키보드가 올라와 있는 동안 탭 바는 치워진다(DV-404). */
        const val IME_HEIGHT = PHONE_HEIGHT - 300
        const val TOP_BAR = 64

        /** 데스크톱 창 크기 쯤(대화 본문 칸). */
        const val DESKTOP_WIDTH = 900
        const val DESKTOP_HEIGHT = 640

        /** 브리핑 목록 넓은 창(UX-351): 1600×881 창의 본문 칸 · 1100dp 창의 본문 칸 · 창 높이. */
        const val NEWS_WIDE = 1340
        const val NEWS_MID = 840
        const val NEWS_HEIGHT = 881
        const val DENSITY = 2
        const val MARGIN = 24
        const val FRAME_NANOS = 16_000_000L

        /** 첨부 칩 장면의 사진(8×8 보라 PNG). */
        val SAMPLE_PNG: String = run {
            val s = SkSurface.makeRasterN32Premul(8, 8)
            s.canvas.clear(0xFF7550B8.toInt())
            kotlin.io.encoding.Base64.encode(s.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes)
        }
    }
}
