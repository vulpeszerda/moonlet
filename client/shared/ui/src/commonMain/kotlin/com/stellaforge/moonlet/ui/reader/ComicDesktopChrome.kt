package com.stellaforge.moonlet.ui.reader

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.foundation.hoverable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsHoveredAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LocalMinimumInteractiveComponentSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.appSafeInsets
import com.stellaforge.moonlet.ui.components.MoonletDropdownMenu
import com.stellaforge.moonlet.ui.components.MoonletSwitch
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.ReaderColors
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.roundToInt

/*
 * 데스크톱 만화 뷰어의 틀(집주인 지시 LEADER-1337, 화면 UX-416): 휴대폰식 두꺼운 막대·바텀시트 대신
 * 얇은 위 도구 막대(40dp) · 아래 쪽 이동 막대(32dp) · 자동 숨김(1.5초) · 우클릭 메뉴(= 위 [⋮]) · [⚙] 설정 팝오버.
 * 휴대폰·웹(LocalDesktopViewer 없음)은 이 파일을 쓰지 않는다 — ComicReader.kt의 ComicBars·ComicSheet 그대로.
 */

/** 마지막 마우스 움직임 뒤 막대를 숨기기까지(E). */
internal const val BAR_HIDE_MS = 1500L

/** 막대 바탕 = 앱 바와 같은 반투명(92%). */
internal val COMIC_BAR_92 = ReaderColors.COMIC_BAR.copy(alpha = 0.92f)

/** 이 창 폭(본문)보다 좁으면 위 막대의 보기·방향·맞춤을 숨긴다(모두 메뉴에 있다). */
internal val CHROME_WIDE = 720.dp

/** 데스크톱 틀의 열고 닫힌 상태. 하나라도 열려 있거나(메뉴·팝오버·드롭다운) 막대 위에 마우스가 있거나 슬라이더를 끄는 동안은 막대를 숨기지 않는다. */
@Stable
internal class ComicChromeState(settings: Boolean = false, menuAt: Offset? = null) {
    /** 우클릭 메뉴 자리(뷰어 안 px). null이면 닫힘. */
    var menuAt by mutableStateOf(menuAt)
    /** 위 막대 [⋮] 메뉴. */
    var more by mutableStateOf(false)
    /** [⚙] 설정 팝오버. */
    var settings by mutableStateOf(settings)
    /** 맞춤 드롭다운. */
    var fit by mutableStateOf(false)
    var hover by mutableStateOf(false)
    var seeking by mutableStateOf(false)
    /** 마우스가 움직일 때마다 1 늘린다 — 숨김 타이머를 다시 센다. */
    var poke by mutableStateOf(0)

    val anyMenu: Boolean get() = menuAt != null || more || settings || fit
    val hold: Boolean get() = anyMenu || hover || seeking

    /** 열린 메뉴·팝오버·드롭다운을 닫는다. 닫은 것이 있었으면 true(Esc 첫 단계). */
    fun closeMenus(): Boolean {
        val was = anyMenu
        menuAt = null; more = false; settings = false; fit = false
        return was
    }
}

/** 막대·메뉴가 부르는 일 — ComicReader가 채운다. */
internal class ComicActions(
    val close: () -> Unit,
    /** "single" · "two" · "vertical". */
    val mode: (String) -> Unit,
    val rtl: (Boolean) -> Unit,
    val fit: (String) -> Unit,
    val cover: (Boolean) -> Unit,
    val gap: (Int) -> Unit,
    val fullscreen: () -> Unit,
    val first: () -> Unit,
    val info: () -> Unit,
    val seek: (Int) -> Unit,
    val nova: (() -> Unit)?,
)

internal fun comicMode(prefs: ComicPrefs): String = when { prefs.vertical -> "vertical"; prefs.twoPage -> "two"; else -> "single" }

private val FIT_SHORT = listOf(ComicPrefs.FIT_SCREEN to "화면 맞춤", ComicPrefs.FIT_WIDTH to "폭 맞춤", ComicPrefs.FIT_HEIGHT to "높이 맞춤", ComicPrefs.FIT_ORIGINAL to "원본 크기")
private val FIT_LONG = listOf(ComicPrefs.FIT_SCREEN to "화면에 맞춤", ComicPrefs.FIT_WIDTH to "폭에 맞춤", ComicPrefs.FIT_HEIGHT to "높이에 맞춤", ComicPrefs.FIT_ORIGINAL to "원본 크기")
private val AT_END = listOf(ComicPrefs.AT_END_STOP to "멈춤", ComicPrefs.AT_END_ASK to "물어보기", ComicPrefs.AT_END_FIRST to "처음으로", ComicPrefs.AT_END_NEXT to "다음 권")
private const val DIM = 0.38f

/**
 * 위·아래 막대와 우클릭 메뉴(만화 위에 겹쳐 뜬다 — 나타나고 숨어도 만화 크기·위치는 그대로).
 * 앱 테마와 상관없이 다크(만화 바탕이 늘 검정). 막대 안 컨트롤은 마우스용이라 48dp 터치 칸을 강제하지 않는다.
 */
@Composable
internal fun DesktopComicChrome(
    name: String, label: String, index: Int, n: Int, rtl: Boolean, recRtl: Boolean, prefs: ComicPrefs,
    fullscreen: Boolean, explorer: ExplorerMenu?, bars: Boolean, ui: ComicChromeState, act: ComicActions,
) = MoonletTheme(ThemeMode.DARK) {
    CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides 0.dp) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val winH = maxHeight
            val wide = maxWidth >= CHROME_WIDE
            val topHover = remember { MutableInteractionSource() }
            val bottomHover = remember { MutableInteractionSource() }
            val overTop by topHover.collectIsHoveredAsState()
            val overBottom by bottomHover.collectIsHoveredAsState()
            LaunchedEffect(overTop, overBottom) { ui.hover = overTop || overBottom }
            AnimatedVisibility(bars, Modifier.align(Alignment.TopCenter), enter = fadeIn(tween(150)), exit = fadeOut(tween(150))) {
                TopBar(name, label, recRtl, prefs, fullscreen, explorer, wide, winH, ui, act, Modifier.hoverable(topHover))
            }
            AnimatedVisibility(bars, Modifier.align(Alignment.BottomCenter), enter = fadeIn(tween(150)), exit = fadeOut(tween(150))) {
                BottomBar(index, n, rtl, ui, act, Modifier.hoverable(bottomHover))
            }
            // 우클릭 메뉴: 커서 자리의 0 크기 닻 아래에 연다(창 끝에 닿으면 Material 기본대로 안쪽으로 뒤집힌다). 막대가 숨어 있어도 연다
            ui.menuAt?.let { at ->
                Box(Modifier.offset { IntOffset(at.x.roundToInt(), at.y.roundToInt()) }.size(0.dp)) {
                    MoonletDropdownMenu(true, { ui.menuAt = null }, Modifier.testTag("comic-context-menu")) {
                        EscCloses(ui)
                        ComicMenu(prefs, recRtl, fullscreen, act) { ui.menuAt = null }
                    }
                }
            }
        }
    }
}

@Composable
private fun TopBar(name: String, label: String, recRtl: Boolean, prefs: ComicPrefs, fullscreen: Boolean, explorer: ExplorerMenu?, wide: Boolean, winH: Dp,
                   ui: ComicChromeState, act: ComicActions, modifier: Modifier) {
    val type = MaterialTheme.typography
    val fg = ReaderColors.COMIC_BAR_TEXT
    val vertical = prefs.vertical
    // 바탕은 창 위끝까지, 버튼은 데스크톱 제목 줄 아래로(Windows OS 창 버튼 밑에 [⋮]이 깔리지 않게, DV-9976). 전체화면이면 inset이 없어 40dp만
    Row(modifier.fillMaxWidth().background(COMIC_BAR_92).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
        .height(40.dp).padding(horizontal = Space.XS).testTag("comic-topbar"), verticalAlignment = Alignment.CenterVertically) {
        BarIcon(MoonletIcons.Back, "닫기", fg, "reader-back", act.close)
        Text(name, style = type.titleSmall, color = fg, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(start = Space.XS))
        if (wide) Row(Modifier.padding(horizontal = Space.MD), horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalAlignment = Alignment.CenterVertically) {
            Segmented(listOf("single" to "한 장", "two" to "두 장", "vertical" to "세로"), comicMode(prefs), act.mode, Modifier.testTag("comic-mode"), small = true)
            Segmented(listOf("ltr" to "왼→오", "rtl" to "오→왼"), if (recRtl) "rtl" else "ltr", { if (!vertical) act.rtl(it == "rtl") },
                Modifier.alpha(if (vertical) DIM else 1f).testTag("comic-dir"), small = true)
            Box {
                TextButton({ if (!vertical) ui.fit = true }, Modifier.height(28.dp).alpha(if (vertical) DIM else 1f).testTag("comic-fit"),
                    contentPadding = PaddingValues(horizontal = Space.SM)) {
                    Text(FIT_SHORT.firstOrNull { it.first == prefs.fit }?.second ?: "화면 맞춤", style = type.labelMedium, color = fg)
                    Icon(MoonletIcons.ExpandMore, contentDescription = null, tint = fg, modifier = Modifier.size(16.dp))
                }
                MoonletDropdownMenu(ui.fit, { ui.fit = false }) {
                    EscCloses(ui)
                    FIT_LONG.forEach { (v, t) -> MenuRow(t, prefs.fit == v, null, "comic-fit-$v") { ui.fit = false; act.fit(v) } }
                }
            }
        }
        Text(label, style = type.labelMedium, color = ReaderColors.COMIC_TEXT, maxLines = 1, modifier = Modifier.padding(horizontal = Space.SM).testTag("comic-label"))
        // [노바]는 [⚙] 바로 왼쪽(DS 노바 · UX-397)
        act.nova?.let { f -> com.stellaforge.moonlet.ui.components.NovaButton(com.stellaforge.moonlet.ui.files.LIBRARY_NOVA, { _, _ -> f() }) }
        Box {
            BarIcon(MoonletIcons.Settings, "보기 설정", if (ui.settings) MoonletTheme.colors.accent else fg, "comic-settings") { ui.settings = !ui.settings }
            MoonletDropdownMenu(ui.settings, { ui.settings = false }, Modifier.width(320.dp).heightIn(max = (winH - 80.dp).coerceAtLeast(120.dp)).testTag("comic-settings-pop")) {
                EscCloses(ui)
                SettingsBody(prefs, explorer)
            }
        }
        Box {
            BarIcon(MoonletIcons.MoreVert, "더 보기", fg, "reader-more") { ui.more = true }
            MoonletDropdownMenu(ui.more, { ui.more = false }, Modifier.testTag("comic-more-menu")) {
                EscCloses(ui)
                ComicMenu(prefs, recRtl, fullscreen, act) { ui.more = false }
            }
        }
    }
}

/**
 * 열린 메뉴·팝오버 안의 Esc(F 첫 단계). 메뉴 popup이 키 포커스를 가져가 Esc가 뷰어까지 오지 않고, popup도 스스로 닫지 않았다(시험에서 확인) —
 * 메뉴 맨 위 0 크기 칸이 포커스를 잡고 Esc면 열린 것을 모두 닫는다. 닫히면 ComicReader가 포커스를 뷰어로 돌린다.
 */
@Composable
private fun EscCloses(ui: ComicChromeState) {
    val f = remember { FocusRequester() }
    Box(Modifier.size(0.dp).focusRequester(f).focusable().onPreviewKeyEvent { e ->
        (e.type == KeyEventType.KeyDown && e.key == Key.Escape).also { if (it) ui.closeMenus() }
    })
    LaunchedEffect(Unit) { runCatching { f.requestFocus() } }
}

@Composable
private fun BarIcon(icon: ImageVector, desc: String, tint: androidx.compose.ui.graphics.Color, tag: String, onClick: () -> Unit) {
    IconButton(onClick, Modifier.size(40.dp).testTag(tag)) { Icon(icon, contentDescription = desc, tint = tint, modifier = Modifier.size(20.dp)) }
}

/** 아래 쪽 이동 막대(D): 슬라이더 하나. 오→왼이면 거꾸로(오른쪽 끝이 처음), 놓으면 그 장이 든 짝으로. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun BottomBar(index: Int, n: Int, rtl: Boolean, ui: ComicChromeState, act: ComicActions, modifier: Modifier) {
    val accent = MoonletTheme.colors.accent
    var drag by remember { mutableStateOf<Float?>(null) }
    Box(modifier.fillMaxWidth().background(COMIC_BAR_92).height(32.dp).padding(horizontal = Space.SM).testTag("comic-bottombar"),
        contentAlignment = Alignment.Center) {
        CompositionLocalProvider(LocalLayoutDirection provides if (rtl) LayoutDirection.Rtl else LayoutDirection.Ltr) {
            Slider(drag ?: index.toFloat(), { drag = it; ui.seeking = true }, Modifier.fillMaxWidth().testTag("comic-seek"),
                onValueChangeFinished = { drag?.let { act.seek(it.toInt().coerceIn(0, n - 1)) }; drag = null; ui.seeking = false },
                valueRange = 0f..(n - 1).coerceAtLeast(1).toFloat(),
                thumb = { Box(Modifier.size(14.dp).background(accent, CircleShape)) },
                track = { s ->
                    val span = (s.valueRange.endInclusive - s.valueRange.start).takeIf { it > 0f } ?: 1f
                    val f = ((s.value - s.valueRange.start) / span).coerceIn(0f, 1f)
                    Box(Modifier.fillMaxWidth().height(4.dp).background(ReaderColors.COMIC_TEXT.copy(alpha = 0.4f), CircleShape)) {
                        Box(Modifier.fillMaxWidth(f).fillMaxHeight().background(accent, CircleShape))
                    }
                })
        }
    }
}

/**
 * 우클릭 메뉴 = 위 막대 [⋮](B). 묶음 보기 · 방향 · 맞춤 · 두 장 · 그 밖. 줄을 누르면 닫고 실행한다.
 * 맞춤 줄에는 키를 적지 않는다 — 9·8·0은 "한 장"으로도 바꿔서 두 장 보기 중에는 메뉴와 다른 일을 한다.
 */
@Composable
private fun ComicMenu(prefs: ComicPrefs, recRtl: Boolean, fullscreen: Boolean, act: ComicActions, close: () -> Unit) {
    val mode = comicMode(prefs)
    val vertical = prefs.vertical
    val two = mode == "two"
    fun pick(f: () -> Unit): () -> Unit = { close(); f() }
    MenuRow("한 장씩", mode == "single", "1", "comic-menu-single", onClick = pick { act.mode("single") })
    MenuRow("두 장씩", two, "7 · 6", "comic-menu-two", onClick = pick { act.mode("two") })
    MenuRow("세로로 이어서", vertical, "5", "comic-menu-vertical", onClick = pick { act.mode("vertical") })
    HorizontalDivider()
    MenuRow("오른쪽→왼쪽으로 넘기기", recRtl, "2", "comic-menu-rtl", enabled = !vertical, onClick = pick { act.rtl(!recRtl) })
    HorizontalDivider()
    FIT_LONG.forEach { (v, t) -> MenuRow(t, prefs.fit == v, null, "comic-menu-fit-$v", enabled = !vertical, onClick = pick { act.fit(v) }) }
    HorizontalDivider()
    MenuRow("첫 장은 표지로 따로", prefs.cover, "Shift+S", "comic-cover", enabled = two, onClick = pick { act.cover(!prefs.cover) })
    listOf("간격 없음", "간격 좁게", "간격 넓게").forEachIndexed { g, t ->
        MenuRow(t, prefs.gap == g, null, "comic-gap-$g", enabled = two, onClick = pick { act.gap(g) })
    }
    HorizontalDivider()
    MenuRow(if (fullscreen) "전체화면 나가기" else "전체화면", false, "F11", "comic-fullscreen", onClick = pick(act.fullscreen))
    MenuRow("처음부터", false, "Home", "comic-first", onClick = pick(act.first))
    MenuRow("파일 정보", false, null, "comic-info", onClick = pick(act.info))
}

/** 메뉴 한 줄: 32dp · 앞 ✓ 자리 20dp · 오른쪽 단축키. 흐린 줄(enabled=false)은 눌러도 그대로. */
@Composable
private fun MenuRow(text: String, checked: Boolean, key: String?, tag: String, enabled: Boolean = true, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    DropdownMenuItem(
        text = { Text(text, style = MaterialTheme.typography.bodyMedium, maxLines = 1) },
        onClick = onClick,
        enabled = enabled,
        leadingIcon = { Box(Modifier.size(20.dp)) { if (checked) Icon(MoonletIcons.Check, contentDescription = "선택됨", modifier = Modifier.size(20.dp)) } },
        trailingIcon = key?.let { k -> { Text(k, style = MaterialTheme.typography.labelMedium, color = c.textMuted) } },
        modifier = modifier.height(32.dp).testTag(tag),
    )
}

@Composable
private fun Header(text: String) {
    Text(text, style = MaterialTheme.typography.labelMedium, color = MoonletTheme.colors.textMuted,
        modifier = Modifier.padding(start = 12.dp, end = 12.dp, top = Space.SM, bottom = Space.XS))
}

/** [⚙] 설정 팝오버(C): 묶음 끝에서 · (Windows 설치본만) 탐색기 스위치 · 단축키 목록. 묶음 끝 줄을 눌러도 팝오버는 열어 둔다. */
@Composable
private fun SettingsBody(prefs: ComicPrefs, explorer: ExplorerMenu?) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    Header("묶음 끝에서")
    AT_END.forEach { (v, t) -> MenuRow(t, prefs.atEnd == v, null, "comic-atend-$v", modifier = Modifier.fillMaxWidth()) { prefs.atEnd(v) } }
    if (explorer != null) {
        HorizontalDivider(Modifier.padding(top = Space.XS))
        Header("Windows")
        var on by remember(explorer) { mutableStateOf<Boolean?>(null) }
        val scope = rememberCoroutineScope()
        LaunchedEffect(explorer) { on = withContext(Dispatchers.Default) { explorer.isOn() } }
        Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            // 한 줄에 들어가게 "zip·cbz"는 아래 도움말로 옮김(UX 명세 DV-13244, 팝오버 폭 320dp 그대로)
            Text("탐색기 우클릭에 'Moonlet으로 보기'", color = c.text, style = type.bodyMedium, modifier = Modifier.weight(1f))
            MoonletSwitch(on == true, { want ->
                on = want
                scope.launch { on = withContext(Dispatchers.Default) { explorer.set(want); explorer.isOn() } }
            }, Modifier.testTag("comic-explorer"), enabled = on != null)
        }
        // 한 문장으로 이으면 낱말 가운데서 끊기니 두 줄로 나눈다
        Text("zip·cbz 파일에 생겨요\nWindows 11은 '더 많은 옵션 표시' 안에 있어요", style = type.bodySmall, color = c.textMuted,
            modifier = Modifier.padding(start = 12.dp, end = 12.dp, top = Space.XS))
    }
    HorizontalDivider(Modifier.padding(top = Space.SM))
    Header("단축키")
    Column(Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, bottom = Space.SM).testTag("comic-keys"), verticalArrangement = Arrangement.spacedBy(Space.XS)) {
        COMIC_SHORTCUTS.forEach { (k, what) ->
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text(k, style = type.labelMedium, color = c.text, modifier = Modifier.weight(1f))
                Text(what, style = type.labelMedium, color = c.textMuted, modifier = Modifier.weight(1f))
            }
        }
    }
}
