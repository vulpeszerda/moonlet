package com.stellaforge.moonlet.ui.shell

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.PlainTooltip
import androidx.compose.material3.TooltipAnchorPosition
import androidx.compose.material3.TooltipBox
import androidx.compose.material3.TooltipDefaults
import androidx.compose.material3.rememberTooltipState
import androidx.compose.ui.draw.clip
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.NavigationEventTransitionState
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.core.compute.ComputeStatus
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.pinned
import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.update.ReleaseNotes
import com.stellaforge.moonlet.core.update.UpdateState
import com.stellaforge.moonlet.ui.admin.MembersScreen
import com.stellaforge.moonlet.ui.admin.RolesScreen
import com.stellaforge.moonlet.ui.claude.ClaudeScreen
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.FrameBackground
import com.stellaforge.moonlet.ui.common.FrameSnackbar
import com.stellaforge.moonlet.ui.common.LocalFrameBackground
import com.stellaforge.moonlet.ui.common.CoveringAlpha
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.NoTopBarInset
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.common.appSafeInsets
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.common.safeBottom
import com.stellaforge.moonlet.ui.common.snackbarBottom
import com.stellaforge.moonlet.ui.common.rememberChromeVisibility
import com.stellaforge.moonlet.ui.common.TrackScreen
import com.stellaforge.moonlet.ui.components.Avatar
import com.stellaforge.moonlet.ui.components.AvatarSize
import com.stellaforge.moonlet.ui.components.CountBadge
import com.stellaforge.moonlet.ui.components.NewMarkBadge
import com.stellaforge.moonlet.ui.components.floatingEdge
import com.stellaforge.moonlet.ui.components.overlaySurfaceColor
import com.stellaforge.moonlet.ui.me.MeScreen
import com.stellaforge.moonlet.ui.me.sidebarMeLine
import com.stellaforge.moonlet.ui.messages.MessagesScreen
import com.stellaforge.moonlet.ui.sdui.LocalFoldStore
import com.stellaforge.moonlet.ui.sdui.LocalMenuStacks
import com.stellaforge.moonlet.ui.sdui.MenuStacks
import com.stellaforge.moonlet.ui.sdui.ServerScreen
import com.stellaforge.moonlet.ui.sdui.rememberPathIcon
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.update.ReleaseNotesDialog
import com.stellaforge.moonlet.ui.update.UpdateBanner
import com.stellaforge.moonlet.ui.vpn.VpnScreen
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch

private val WideLayoutBreakpoint = 840.dp

/** '나'는 서버 메뉴가 아니라 앱 화면이다(모양·글자 크기·로그아웃). */
internal const val ME = "me"

/** 서버 정의 화면이 아니라 앱이 직접 그리는 메뉴(아래 Destination). 이용 기록의 머문 시간을 메뉴 키로 잰다. */
private val NATIVE_MENUS = setOf(Menu.ADMIN_MEMBERS, Menu.ADMIN_ROLES, Menu.ADMIN_CLAUDE, Menu.MESSAGES, Menu.VPN)

/** 폰 막대 맨 끝 '전체' 칸이 여는 서버 화면(모든 메뉴 목록). 권한은 앞부분(home)으로 검사한다. */
internal const val ALL = "home/all"

/** 업데이트 기록 화면(서버 releases.py). 업데이트 뒤 팝업의 [업데이트 기록 보기]가 연다. */
internal const val RELEASES_ROUTE = "home/releases"

/** 막대는 홈 + 막대 메뉴 + '전체'로 5칸까지다. 막대 메뉴가 더 있으면 pin 앞쪽 것만 둔다. */
private const val MAX_TABS = 5

/**
 * 하단 막대 칸. 아이콘은 서버가 준 경로 데이터로 그린다 — 고른 칸은 채운 모양(iconPath), 안 고른 칸은 윤곽 모양
 * (iconPathOutlined, 없으면 iconPath). 앱이 정한 칸('전체')만 icon을 쓴다. badge = 숫자 뱃지(0이면 숨김).
 * mark = 숫자 대신 "N" 표시(브리핑 새 기사, LEADER-1033 · 결정 UP-299 A) — badge가 있으면 badge가 먼저.
 */
internal data class Tab(
    val key: String,
    val label: String,
    val iconPath: String?,
    val icon: ImageVector? = null,
    val badge: Int = 0,
    val iconPathOutlined: String? = null,
    val mark: Boolean = false,
)

/** 칸 뱃지: 수가 있으면 숫자 알약, 없고 [Tab.mark]면 "N" 알약(UX-298 — 숫자가 먼저). */
@Composable
private fun TabBadge(tab: Tab) {
    if (tab.badge > 0) CountBadge(tab.badge) else if (tab.mark) NewMarkBadge()
}

/**
 * 폰 하단 막대(메뉴 3안 UP-63): 맨 왼쪽 홈 + pin 순 메뉴 + 맨 끝 늘 '전체'(모든 메뉴 목록).
 * 홈 칸의 이름·아이콘은 서버 메뉴(home)를 그대로 쓴다. home 권한이 없으면 홈 칸은 없고 '전체'가 '나'를 연다(로그아웃은 늘 닿아야 한다).
 * 뱃지는 서버가 메뉴 키로 준 수([badges])를 그대로 쓰고, '전체'에는 막대에 없는 메뉴의 수를 더해 단다.
 * [quiet]는 접힌 사이드바만 넘긴다(칸 자기 수로만, '전체' 합에는 안 더함 — LEADER-1000). 폰 하단 막대는 넘기지 않는다.
 * [marks]("N" 표시를 켤 메뉴 키, LEADER-1033)는 막대·접힌 사이드바 둘 다 넘긴다 — 그 칸에만 달고 '전체' 합에는 더하지 않는다(N은 수가 아니다).
 */
internal fun phoneTabs(
    me: Me,
    badges: Map<String, Int> = emptyMap(),
    quiet: Map<String, Int> = emptyMap(),
    marks: Set<String> = emptySet(),
): List<Tab> {
    val home = me.menus.firstOrNull { it.key == Menu.HOME }
    val pinned = me.menus.pinned().take(MAX_TABS - 2)
    val onBar = pinned.map { it.key }.toSet() + Menu.HOME
    val rest = me.menus.filter { it.key !in onBar }.sumOf { badges[it.key] ?: 0 }
    fun tab(m: Menu) = Tab(
        m.key, m.title, m.iconPath, badge = sidebarCount(m.key, badges, quiet), iconPathOutlined = m.iconPathOutlined, mark = m.key in marks,
    )
    return listOfNotNull(home?.let(::tab)) + pinned.map(::tab) +
        Tab(if (home != null) ALL else ME, "전체", null, MoonletIcons.Menu, badge = rest)
}

/** 막대에 없는 메뉴(VPN·관리·나 등)는 '전체' 칸이 선택된 채 그 위에 쌓인 화면으로 본다. */
internal fun activeTab(tabs: List<Tab>, selectedKey: String): String =
    if (tabs.any { it.key == selectedKey }) selectedKey else tabs.last().key

/**
 * 하단 탭 바는 탭의 홈(첫 화면)에서만 보인다(집주인 지시 LEADER-580). 막대에 있는 메뉴([inTab])이고 화면 스택 맨 아래
 * (상단 바에 뒤로 가기가 없음, [hasBack] 아님)일 때만이다 — 세션 대화·티켓 상세 같은 하위 화면과, '전체'에서 연
 * 메뉴(VPN·관리·나 등)에서는 숨는다. 뒤로 가서 홈으로 돌아오면 다시 보인다.
 */
internal fun tabBarShown(inTab: Boolean, hasBack: Boolean): Boolean = inTab && !hasBack

/** 탭 바가 숨거나 나오는 시간. 화면 전환(SCREEN_ENTER_MS)과 비슷하게 짧게. */
private const val TabBarMillis = 200

/** 앱을 열면 처음 보는 화면 = 막대 맨 왼쪽 칸: 홈, 없으면 첫 막대 메뉴, 그것도 없으면 첫 메뉴. */
internal fun startKey(me: Me): String? =
    me.menus.firstOrNull { it.key == Menu.HOME }?.key ?: me.menus.pinned().firstOrNull()?.key ?: me.menus.firstOrNull()?.key

/** 선택한 키의 메뉴. '전체'는 서버 메뉴가 아니라 홈 권한으로 여는 화면이라 여기서 만든다. */
internal fun selectedMenu(me: Me, key: String): Menu? =
    if (key == ALL) me.menus.firstOrNull { it.key == Menu.HOME }?.let { Menu(ALL, "전체", it.group, it.order) }
    else me.menus.firstOrNull { it.key == key }

/**
 * [key]가 앱이 든 메뉴 목록([me])에 없는가 — 그러면 메뉴 목록(/api/me)을 서버에서 다시 받아 본다.
 * 메뉴 목록은 로그인·앱 시작 때 받으므로, 앱이 떠 있는 동안 서버에 생긴 메뉴는 여기 없다(LEADER-1355).
 */
internal fun needsMenuRefresh(me: Me, key: String): Boolean = key != ME && selectedMenu(me, key) == null

/** 떠 있는 탭 바(안 D, moonlet #181 · UP-166): 높이, 화면 좌우·아래와 떨어진 거리. */
internal val PhoneBarHeight = 64.dp
private val PhoneBarSide = 16.dp
private val PhoneBarBottom = 12.dp

/**
 * 폰 하단 탭 바. 화면 끝에 붙지 않고 좌우 16·아래 12dp 떨어져 떠 있는 알약(안 D, moonlet #181 · UP-166).
 * 라이트는 surface_raised 면 + 그림자, 다크는 그림자가 안 보여 surface_raised + 1dp line 테두리로 띄운다.
 * 칸 모양은 #180(UP-165) 그대로: 고른 칸 = 채운 아이콘 + 굵은 글자(`text`), 안 고른 칸 = 윤곽 아이콘 + 보통 글자(`text_muted`),
 * 칸 알약(indicator)은 없다 — 파랑은 주 버튼·링크 몫이다. 칸 구성은 UP-63 그대로.
 */
@Composable
internal fun PhoneBar(tabs: List<Tab>, activeTab: String, onSelect: (String) -> Unit) {
    val c = MoonletTheme.colors
    Box(
        Modifier.fillMaxWidth()
            .windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom))
            .padding(start = PhoneBarSide, end = PhoneBarSide, bottom = PhoneBarBottom),
    ) {
        Surface(
            Modifier.fillMaxWidth().height(PhoneBarHeight),
            shape = RoundedCornerShape(percent = 50),
            color = c.surfaceRaised,
            contentColor = c.text,
            shadowElevation = if (c.isDark) 0.dp else 6.dp,
            border = if (c.isDark) BorderStroke(1.dp, c.line) else null,
        ) {
            // 칸 사이·양끝 여백 없이 나눠 이름이 덜 잘리게(알약이 화면보다 32dp 좁다)
            Row(Modifier.fillMaxSize().selectableGroup(), verticalAlignment = Alignment.CenterVertically) {
                tabs.forEach { tab -> PhoneTab(tab, tab.key == activeTab) { onSelect(tab.key) } }
            }
        }
    }
}

/** 탭 한 칸: 아이콘(고르면 채운 모양, 아니면 윤곽) + 이름. */
@Composable
private fun RowScope.PhoneTab(tab: Tab, selected: Boolean, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    val color = if (selected) c.text else c.textMuted
    Column(
        Modifier.weight(1f).fillMaxHeight().selectable(selected, onClick = onClick, role = Role.Tab),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        BadgedBox(badge = { TabBadge(tab) }) {
            val path = if (selected) tab.iconPath else tab.iconPathOutlined ?: tab.iconPath
            Icon(tab.icon ?: rememberPathIcon(path) ?: MoonletIcons.Home, contentDescription = null, tint = color, modifier = Modifier.size(IconSize.L))
        }
        // 5칸이면 칸이 좁아 "미디어 스튜디오"가 "미디어 스…"로 잘린다 — 넘치면 첫 단어만 보인다(LEADER-455).
        var short by remember(tab.label) { mutableStateOf(false) }
        Text(
            if (short) tab.label.substringBefore(' ') else tab.label,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
            color = color,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            onTextLayout = { if (!short && it.hasVisualOverflow && ' ' in tab.label) short = true },
            modifier = Modifier.padding(top = Space.XS),
        )
    }
}

/**
 * 폰 화면 틀: 상단 바 · 본문 · 떠 있는 탭 바. 본문은 위로는 상태 표시줄·상단 바 뒤(화면 맨 위)까지, 아래로는 탭 바·내비게이션 바
 * 뒤(화면 끝)까지 이어진다(edge-to-edge, DV-494). 상단 바가 가리는 높이는 [LocalTopBarInset]으로 넘기고,
 * 탭 바가 가리는 높이는 [LocalBottomBarInset]으로 넘겨 목록 끝·떠 있는 버튼을 그 위로 올린다(moonlet #181).
 * [chrome]이 있으면(폰) 본문 스크롤에 따라 상단 바·탭 바를 숨기고 보인다(moonlet #224, Gmail처럼) — 상단 바는 위로
 * 밀려나며 본문이 그 자리를 메우고(칸이 넓어짐), 탭 바는 이미 떠 있는 오버레이라 아래로 밀려날 뿐 본문은 그대로 이어진다.
 * 스낵바([snackbar])도 이 틀이 한 곳에 둔다: 탭 바 바로 위에 뜨고 탭 바가 숨는 만큼 같이 내려오며, 대화 화면은 입력창 위(DV-444).
 * 앱(PhoneShell)과 화면 그림(ShellSnapshotTest)이 같이 쓴다.
 */
@Composable
internal fun PhoneFrame(
    topBar: @Composable () -> Unit,
    bottomBar: @Composable () -> Unit,
    snackbar: SnackbarSpot = remember { SnackbarSpot() },
    chrome: ChromeVisibility? = null,
    keyboardUp: Boolean = keyboardInsets.getBottom(LocalDensity.current) > 0,
    // 화면 바탕(TopBarState.background, 카드 화면은 bg_grouped). 상단 바가 다 숨으면 상태 표시줄 자리에 이 색이 보인다 —
    // bg로 두면 회색 화면 위에 흰 띠가 남는다(DV-489).
    background: Color? = null,
    // 탭의 홈(첫 화면)인가. 아니면(하위 화면·'전체'에서 연 메뉴) 탭 바를 치운다(집주인 지시 LEADER-580, [tabBarShown]).
    tabHome: Boolean = true,
    content: @Composable () -> Unit,
) {
    // 키보드가 올라와 있으면 탭 바를 치운다 — 앱 뿌리가 본문을 키보드 위에서 끝내므로, 두면 키보드 바로 위에 탭 바가
    // 끼어 입력창을 밀어 올린다(DV-404). 키보드가 내려가면 다시 보인다.
    // 대화 화면(맨 아래 입력창, chrome.chatScreen)도 치운다 — 입력창과 탭 바가 겹쳐 대화 칸이 좁아진다(DV-411).
    // 탭의 홈이 아닌 화면도 치운다(LEADER-580). 뒤로 가기는 상단 바·시스템 뒤로로 한다.
    val chatScreen = chrome?.chatScreen == true
    val barWanted = !keyboardUp && tabHome && !chatScreen
    // 화면을 오갈 때는 툭 튀지 않게 짧게 아래로 밀려 들어가고 올라온다. 키보드·대화 화면은 예전처럼 그 자리에서 바로 치운다
    // (DV-404·DV-411) — 대화 화면은 입력창이 탭 바 높이를 따라 움직이는데, 그동안 맨 아래 따라가기(stick_bottom)가
    // 배치 도중 스크롤을 다시 걸어 멈춘다(DV-579, ComposerTest.chatScreenHidesTabBarOthersKeepIt). 대화 화면은 화면 전환 애니메이션이 가린다.
    val barShown by animateFloatAsState(if (barWanted) 1f else 0f, if (keyboardUp || chatScreen) snap() else tween(TabBarMillis), label = "tab-bar")
    // 탭 바 높이(내비게이션 바 포함). 본문 아래 여백은 Scaffold padding이 아니라 이 높이 × 보이는 정도로 넘긴다 —
    // 탭 바가 밀려 내려가는 동안 여백도 같이 줄고, 다 숨으면 내비게이션 바 높이만 남는다.
    var barHeight by remember { mutableStateOf(0.dp) }
    val density = LocalDensity.current
    Scaffold(
        topBar = {
            Box(Modifier.graphicsLayer { translationY = -size.height * (chrome?.hidden ?: 0f) }) { topBar() }
        },
        bottomBar = {
            if (barShown > 0f) {
                Box(
                    Modifier.onSizeChanged { barHeight = with(density) { it.height.toDp() } }
                        .graphicsLayer { translationY = size.height * maxOf(chrome?.hidden ?: 0f, 1f - barShown) },
                ) { bottomBar() }
            }
        },
        containerColor = background ?: MoonletTheme.colors.bg,
        // 탭 바가 없을 때(키보드·대화 화면) 본문 아래 여백 = 내비게이션 바·홈 인디케이터(DV-481).
        contentWindowInsets = appSafeInsets,
    ) { padding ->
        // 탭 바가 다 숨으면 내비게이션 바 높이만 남는다. 키보드 높이는 빼고 센다(safeBottom) — 앱 뿌리가 이미 본문을 키보드 위에서
        // 끝내므로, appSafeInsets의 아래 몫(키보드 포함)을 그대로 쓰면 입력창·거르기 칸이 키보드 높이만큼 더 떠오른다(DV-593, LEADER-589).
        val barInset = maxOf(barHeight * barShown, safeBottom)
        val statusInset = appSafeInsets.only(WindowInsetsSides.Top).asPaddingValues().calculateTopPadding()
        // 본문은 화면 맨 위(상태 표시줄·상단 바 뒤)부터 그린다(DV-494). 상단 바가 가리는 높이(숨는 만큼 줄고, 다 숨어도
        // 상태 표시줄만큼은 남음)는 LocalTopBarInset으로 넘겨 스크롤 목록의 위 여백(ScreenContentPadding)이 된다.
        // 예전에는 이 높이를 본문 바깥 padding으로 먹어, 반투명 상단 바 뒤에 비칠 내용이 아예 없었다(DV-481의 빈틈).
        // 숨는 정도(chrome.hidden)는 스크롤 중 매 프레임 바뀌니 여기서 읽지 않고 읽는 함수로 넘긴다 — 본문은 다시 구성하지 않고
        // 다시 배치만 한다(#601). 가림막·스낵바도 각자 작은 자리에서 읽는다.
        val barTop = padding.calculateTopPadding()
        val topInset: () -> Dp = remember(chrome, barTop, statusInset) {
            { maxOf(barTop * (1f - (chrome?.hidden ?: 0f)), statusInset) }
        }
        CompositionLocalProvider(LocalBottomBarInset provides barInset, LocalTopBarInset provides topInset, LocalSnackbar provides snackbar) {
            Box(
                Modifier.fillMaxSize()
                    .windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Horizontal))
                    .let { if (chrome != null) it.nestedScroll(chrome.connection) else it },
            ) {
                content()
                // Scaffold의 스낵바 자리는 탭 바가 숨어도(graphicsLayer로 밀 뿐이라) 그대로라, 본문 위에 직접 둔다.
                PhoneSnackbar(snackbar, chrome, barInset, Modifier.align(Alignment.BottomCenter))
            }
            StatusCover(chrome, barTop, statusInset, background ?: MoonletTheme.colors.bg)
        }
    }
}

/** 폰 스낵바: 탭 바가 숨는 만큼 같이 내려온다. 숨는 정도는 여기서만 읽는다(#601). 떠 있는 🔍·[+]가 있으면 그 위(UX-447). */
@Composable
private fun PhoneSnackbar(snackbar: SnackbarSpot, chrome: ChromeVisibility?, barInset: Dp, modifier: Modifier) {
    FrameSnackbar(snackbar, maxOf(snackbarBottom(barInset, chrome?.hidden ?: 0f, snackbar.composerHeight, snackbar.floatingTop), safeBottom), modifier)
}

/**
 * 상태 표시줄 가림막: 상단 바가 밀려 올라가 비운 상태 표시줄 자리에만 반투명 바탕을 깔아 시각·아이콘이 읽히게 한다.
 * 상단 바가 덮고 있는 곳에 겹치면 반투명이 두 겹이 되어 뒤의 내용이 거의 안 비친다. 숨는 정도는 여기서만 읽는다(#601).
 */
@Composable
private fun StatusCover(chrome: ChromeVisibility?, barTop: Dp, statusInset: Dp, background: Color) {
    val barBottom = barTop * (1f - (chrome?.hidden ?: 0f))
    if (statusInset > barBottom) {
        Box(Modifier.padding(top = barBottom).fillMaxWidth().height(statusInset - barBottom).background(background.copy(alpha = CoveringAlpha)))
    }
}

/**
 * 로그인 후 화면 틀('섞은 A', 메뉴 3안 AR-13). 서버가 내려준 메뉴(=권한)만 보여 준다.
 * - 폰(< 840dp): 하단 막대 = 맨 왼쪽 홈 + 서버가 pin으로 정한 메뉴(최대 3개, 집주인은 그리핀·TF·미디어) + 맨 끝 늘 '전체'. 막대에 없는 메뉴(VPN·관리·나)는
 *   '전체' 화면에서 열고, '전체' 칸이 선택된 채 쌓인다. 위 막대의 뒤로 가기나 '전체'를 다시 누르면 '전체'로 돌아온다.
 * - 넓은 화면: 고정 사이드바(nav 색)에 메뉴 목록, '관리' 묶음, 맨 아래 내 이름 + '나'.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun Shell(core: MoonletCore, me: Me) {
    var selectedKey by rememberSaveable { mutableStateOf(startKey(me) ?: Menu.HOME) }
    // 세션의 지금 메뉴 목록 — 방금 다시 받았으면 이 화면이 받은 [me]보다 새롭다.
    val latestMe = { (core.session.state.value as? SessionState.SignedIn)?.me ?: me }
    // 권한이 바뀌어 현재 메뉴가 사라지면 처음 화면으로 돌아간다(방금 다시 받은 목록에 있으면 그 목록이 곧 내려오니 기다린다).
    val selected = selectedMenu(me, selectedKey)
    LaunchedEffect(selected, selectedKey) {
        if (selected == null && needsMenuRefresh(latestMe(), selectedKey)) startKey(me)?.let { selectedKey = it }
    }

    val scope = rememberCoroutineScope()
    val signOut: () -> Unit = { scope.launch { core.session.signOut() } }

    // 메뉴로 옮기는 모든 길(탭·사이드바·'전체'의 메뉴 줄·알림·링크)이 지난다. 앱이 든 메뉴 목록에 없는 키면 — 앱이 떠 있는 동안
    // 서버에 새로 생긴 메뉴(요리·생일·기념일, LEADER-1355) — 목록을 한 번 다시 받은 뒤 옮긴다. 다시 받아도 없으면(권한이 빠짐)
    // 위 효과가 전처럼 처음 화면으로 돌린다. 아는 키는 지금처럼 바로 옮긴다.
    val go: (String, () -> Unit) -> Unit = { key, before ->
        if (!needsMenuRefresh(latestMe(), key)) {
            before()
            selectedKey = key
        } else scope.launch {
            core.session.refresh()
            before()
            selectedKey = key
        }
    }
    // 알림 등에서 화면을 열어 달라고 하면 그 메뉴로 옮긴다(화면은 그 메뉴의 ServerScreen이 쌓는다).
    LaunchedEffect(core) { core.openRequests.collect { link -> link?.let { go(it.menu) {} } } }

    // 앱을 보고 있는 동안 새 메시지가 오면 화면 아래에 잠깐 띄운다(중복은 MessageCenter가 이미 걸렀다).
    // 화면(서버 정의 화면의 알림·되돌리기)도 같은 스낵바를 쓴다 — 자리는 화면 틀이 정한다(DV-444).
    val snackbar = remember { SnackbarSpot() }
    LaunchedEffect(core) {
        core.messages.incoming.collect { snackbar.host.showSnackbar("${it.title}  ${it.body}", withDismissAction = true) }
    }
    val open: (String) -> Unit = { go(it) {} }
    // 사람이 탭·사이드바를 누르면 그 메뉴의 첫 화면으로 간다 — 쌓였던 하위 화면은 되살리지 않는다(집주인 지시 LEADER-575).
    // 알림(openRequests)과 메뉴 줄(route 없는 open_menu)은 open을 써서 그 메뉴로 옮긴다.
    // 화면 안 링크(route가 있는 open_menu·moonlet://)는 여기 오지 않고 지금 탭 스택에 쌓인다(LEADER-594, docs/design-system.md "화면 이동 규칙").
    // 메뉴마다 쌓인 하위 화면도 선택 메뉴처럼 저장한다 — Android가 프로세스를 끝냈다 다시 만들어도 보던 화면으로 돌아온다(#596)
    val menuStacks = rememberSaveable(saver = MenuStacks.Saver) { MenuStacks() }
    val tap: (String) -> Unit = { go(it) { menuStacks.toRoot(it) } }
    // 뒤로 가기 맨 마지막 단계: 앱 닫기 전 한 번 안내(Android, LEADER-1353). 폰·넓은 화면 틀의 다른 뒤로 가기 핸들러보다
    // 먼저 구성해야 우선순위가 가장 낮다 — 이 줄을 틀(PhoneShell·WideFrame)이나 화면 아래로 옮기지 않는다.
    // 탭·메뉴를 옮기거나 스택 맨 위 화면이 바뀌면 2초 창을 지운다.
    ExitConfirmBackHandler(snackbar, place = { selectedKey to menuStacks.top(selectedKey) })
    // 데스크톱 탐색기 우클릭 "Moonlet으로 보기"(UX-410 B4): '서재' 홈으로 간다 — 책은 서재 화면이 받아 연다
    val desktop = com.stellaforge.moonlet.ui.reader.LocalDesktopViewer.current
    if (desktop != null) LaunchedEffect(desktop) {
        desktop.openBook.collect { book ->
            val library = com.stellaforge.moonlet.ui.files.LIBRARY_MENU
            if (book != null && selectedMenu(me, library) != null) tap(library)
        }
    }

    // 업데이트 뒤 첫 실행 때 바뀐 점 팝업(LEADER-1159, 안 A LEADER-1160) — 받은 업데이트. 받을 업데이트 띠(UpdateBanner)는 그대로 둔다.
    // 무엇으로 닫든 이 버전은 본 것으로 기록한다. [업데이트 기록 보기]는 홈 탭 위에 업데이트 기록을 쌓는다(알림과 같은 길).
    var releaseNotes by remember { mutableStateOf<ReleaseNotes?>(null) }
    LaunchedEffect(core) { releaseNotes = core.releaseNotes.load() }
    releaseNotes?.let { notes ->
        val close = {
            core.releaseNotes.dismiss()
            releaseNotes = null
        }
        ReleaseNotesDialog(notes, onDismiss = close, onOpenHistory = {
            close()
            core.openRequests.value = ScreenLink(Menu.HOME, RELEASES_ROUTE, emptyMap())
        })
    }

    // 그리핀 화면 보기(LEADER-1029): 집주인 계정이면 화면 틀 전체를 레이어로 그려 두고 찍는다. 아니면 null — 그리기는 지금 그대로.
    val grab = rememberScreenGrab(core, me, selectedKey, menuStacks)

    CompositionLocalProvider(LocalMenuStacks provides menuStacks) {
        BoxWithConstraints(Modifier.fillMaxSize().let { m -> grab?.run { m.grab() } ?: m }) {
            if (maxWidth >= WideLayoutBreakpoint) {
                // 사이드바를 아이콘 줄로 접은 것은 기기에 남겨 앱을 다시 켜도 그대로(LEADER-692).
                var railed by remember { mutableStateOf(core.layout.sidebarCollapsed) }
                val toggle = {
                    railed = !railed
                    core.layout.sidebarCollapsed = railed
                }
                val badges by core.badges.collectAsState()
                val quiet by core.quietBadges.collectAsState()
                val marks by core.newMarks.collectAsState()
                // 계산 나눠 주기 상태(LEADER-1480, UX 명세 DV-22200) — 실행기가 없는 플랫폼은 늘 꺼짐.
                val compute by remember(core) { core.compute?.status ?: MutableStateFlow<ComputeStatus>(ComputeStatus.Off) }.collectAsState()
                // 폰처럼 메뉴를 옮길 때마다 새로 받는다 — 브리핑을 열고 다른 메뉴로 가면 "N"이 꺼져 보인다(LEADER-1033).
                LaunchedEffect(selectedKey) { core.refreshBadges() }
                WideFrame(sidebar = { Sidebar(me, selectedKey, railed, toggle, badges, quiet, marks, compute, onSelect = tap) }, snackbar = snackbar) {
                    UpdateBanner(core.updates)
                    Destination(core, me, selectedKey, selected, onOpenMenu = open, onSignOut = signOut)
                }
            } else {
                PhoneShell(core, me, selectedKey, selected, snackbar, onSelect = open, onTab = tap, onSignOut = signOut)
            }
        }
    }
}

/**
 * 넓은 화면 틀: 고정 사이드바 · 본문. 탭 바가 없어 스낵바는 본문 아래에 뜨고, 대화 화면이면 입력창 위에 뜬다(DV-444).
 * 앱(Shell)과 화면 그림(ShellSnapshotTest)이 같이 쓴다.
 */
@Composable
internal fun WideFrame(sidebar: @Composable () -> Unit, snackbar: SnackbarSpot, content: @Composable () -> Unit) {
    Row(Modifier.fillMaxSize()) {
        sidebar()
        // 사이드바가 왼쪽 안전 영역을 맡으니 본문은 위·아래·오른쪽만 들인다(DV-481).
        val frameBackground = remember { FrameBackground() }
        Scaffold(
            containerColor = frameBackground.color ?: MoonletTheme.colors.bg,
            contentWindowInsets = appSafeInsets.only(WindowInsetsSides.Vertical + WindowInsetsSides.End),
        ) { padding ->
            // 위는 고정된 화면 머리 줄이 있어 들이고, 아래(태블릿 내비게이션 바)는 본문이 그 뒤까지 이어지게 목록 아래 여백으로 넘긴다(DV-494).
            val bottom = padding.calculateBottomPadding()
            Box(Modifier.padding(top = padding.calculateTopPadding()).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.End))) {
                CompositionLocalProvider(LocalSnackbar provides snackbar, LocalFrameBackground provides frameBackground, LocalBottomBarInset provides bottom) { Column { content() } }
                FrameSnackbar(snackbar, snackbarBottom(bottom, 0f, snackbar.composerHeight, snackbar.floatingTop), Modifier.align(Alignment.BottomCenter))
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PhoneShell(
    core: MoonletCore,
    me: Me,
    selectedKey: String,
    selected: Menu?,
    snackbar: SnackbarSpot,
    onSelect: (String) -> Unit,
    onTab: (String) -> Unit,
    onSignOut: () -> Unit,
) {
    val badges by core.badges.collectAsState()
    val marks by core.newMarks.collectAsState()
    // 화면을 옮길 때마다 새로 받는다(할 일을 끝내고 다른 칸으로 가면 줄어든 수가 보이게).
    LaunchedEffect(selectedKey) { core.refreshBadges() }
    // 탭을 바꾸면 숨어 있던 상단 바·탭 바가 숨은 채로 남지 않게 새 화면은 늘 보이는 채로 시작한다(moonlet #224).
    val chrome = rememberChromeVisibility(PhoneBarHeight)
    LaunchedEffect(selectedKey) { chrome.show() }
    // 브리핑 칸 "N"(LEADER-1033) — 수가 아니라 '전체' 합에는 안 더한다
    val tabs = phoneTabs(me, badges, marks = marks)
    val allKey = tabs.last().key
    val activeTab = activeTab(tabs, selectedKey)
    val inTab = activeTab == selectedKey
    val topBar = remember { TopBarState() }
    val backToAll: (() -> Unit)? = if (!inTab) ({ onSelect(allKey) }) else null
    // 화면 스택의 뒤로 가기가 먼저고, 스택 맨 아래에서 한 번 더 누르면 '전체'로.
    NavigationBackHandler(
        state = rememberNavigationEventState(NavigationEventInfo.None),
        isBackEnabled = backToAll != null && topBar.onBack == null,
        onBackCompleted = { onSelect(allKey) },
    )
    // 그다음(탭 첫 화면): 바가 숨어 있으면 먼저 바를 보이고, 다 보인 뒤에야 앱이 나간다(DV-1639).
    BarsBackHandler(chrome, inTab = inTab, hasBack = topBar.onBack != null)

    PhoneFrame(
        topBar = {
            // 화면이 제목을 올리지 않는 경우('나' 등)에는 메뉴 이름을 쓴다.
            MoonletTopBar(topBar, fallbackTitle = selected?.title ?: "나".takeIf { selectedKey == ME }, fallbackBack = backToAll)
        },
        bottomBar = { PhoneBar(tabs, activeTab, onTab) },
        snackbar = snackbar,
        chrome = chrome,
        background = topBar.background,
        tabHome = tabBarShown(inTab, topBar.onBack != null),
    ) {
        // 업데이트 안내는 스크롤되지 않는 고정 줄이라 상단 바 아래에 두고, 그때 화면은 상단 바 몫을 다시 띄우지 않는다(DV-494).
        val update by core.updates.state.collectAsState()
        val bannerShown = update != UpdateState.None
        val barTop = LocalTopBarInset.current
        Column {
            if (bannerShown) Box(Modifier.padding(insetPadding(barTop))) { UpdateBanner(core.updates) }
            CompositionLocalProvider(LocalTopBar provides topBar, LocalChromeVisibility provides chrome, LocalTopBarInset provides if (bannerShown) NoTopBarInset else barTop) {
                Destination(core, me, selectedKey, selected, onOpenMenu = onSelect, onSignOut = onSignOut)
            }
        }
    }
}

/**
 * 폰 뒤로 가기의 '바 보이기' 단계가 켜지는가(DV-1639, 집주인 지시 LEADER-1017). 탭 첫 화면([inTab], 스택 맨 아래 — ![hasBack])이고
 * 대화 화면이 아니며([chatScreen] — 탭 바를 치운 화면이라 탭 바가 엉뚱하게 나오면 안 됨), 바가 조금이라도 숨어 있을 때.
 * 제스처 도중([gesture])에는 바가 다 나와도 꺼지지 않는다 — 취소·완료를 받아야 한다.
 * 이 단계는 화면 안 핸들러(스택·시트)와 '전체'로 가기(![inTab]) 뒤, 앱 종료 앞이다.
 */
internal fun revealBarsOnBack(inTab: Boolean, hasBack: Boolean, chatScreen: Boolean, barsHidden: Boolean, gesture: Boolean): Boolean =
    inTab && !hasBack && !chatScreen && (barsHidden || gesture)

/**
 * 탭 첫 화면에서 숨은 상단 바·탭 바를 뒤로 가기로 먼저 보인다(DV-1639). 뒤로 제스처(predictive back)를 끄는 동안 바가 손을 따라
 * 나오고(숨김 = 시작 값 × (1 − 진행도)), 되돌리면 시작 값으로, 끝까지 하면(또는 버튼 뒤로) 다 보인다 — 앱은 안 나간다.
 * 바가 다 보이면 꺼져, 한 번 더 뒤로 가면 지금처럼 앱이 나간다. 숨는 정도는 문턱(0 초과)만 읽어 스크롤마다 다시 구성하지 않는다(#601).
 */
@Composable
internal fun BarsBackHandler(chrome: ChromeVisibility, inTab: Boolean, hasBack: Boolean) {
    val state = rememberNavigationEventState(NavigationEventInfo.None)
    val scope = rememberCoroutineScope()
    // 제스처가 시작될 때의 숨김 정도. null이면 제스처 중이 아니다.
    var start by remember { mutableStateOf<Float?>(null) }
    var settling by remember { mutableStateOf<Job?>(null) }
    val barsHidden by remember(chrome) { derivedStateOf { chrome.hidden > 0f } }
    val settle: (Float) -> Unit = { target ->
        settling?.cancel()
        settling = scope.launch { chrome.animateTo(target) }
    }
    LaunchedEffect(state, chrome) {
        snapshotFlow { state.transitionState }.collect { t ->
            if (t is NavigationEventTransitionState.InProgress) {
                settling?.cancel()
                val s = start ?: chrome.hidden.also { start = it }
                chrome.backProgress(s, t.latestEvent.progress)
            }
        }
    }
    NavigationBackHandler(
        state = state,
        isBackEnabled = revealBarsOnBack(inTab, hasBack, chrome.chatScreen, barsHidden, start != null),
        onBackCancelled = {
            val s = start
            start = null
            if (s != null) settle(s)
        },
        onBackCompleted = {
            start = null
            settle(0f)
        },
    )
}

/**
 * 메뉴 키 → 화면. 전용 화면이 없는 키(홈 포함)는 서버 정의 화면(SDUI)으로 그리므로
 * 서버에서 메뉴·화면을 추가하거나 고쳐도 앱 배포가 필요 없다.
 */
@Composable
private fun Destination(core: MoonletCore, me: Me, key: String, menu: Menu?, onOpenMenu: (String) -> Unit, onSignOut: () -> Unit) {
    // 네이티브 화면만 메뉴 키로 잰다. 서버 정의 화면은 ServerScreen이 route로 재므로 겹치지 않게 뺀다.
    if (key == ME || menu?.key in NATIVE_MENUS) TrackScreen(core.usage, key)
    when {
        key == ME -> MeScreen(core, me, onSignOut)
        menu == null -> Text("사용할 수 있는 메뉴가 없습니다. 관리자에게 권한을 요청하세요.", Modifier.padding(Space.XL))
        menu.key == Menu.ADMIN_MEMBERS -> MembersScreen(core, me)
        menu.key == Menu.ADMIN_ROLES -> RolesScreen(core)
        menu.key == Menu.ADMIN_CLAUDE -> ClaudeScreen(core)
        menu.key == Menu.MESSAGES -> MessagesScreen(core, me, onOpenMenu)
        menu.key == Menu.VPN -> VpnScreen(core)
        // 메뉴 키마다 화면 스택을 따로 둔다(key가 바뀌면 다른 ViewModel).
        else -> CompositionLocalProvider(LocalFoldStore provides core.folds) { ServerScreen(core, menu, onOpenMenu) }
    }
}

/** 넓은 화면 사이드바 폭: 펼침, 아이콘 줄로 접힘(집주인 지시 LEADER-692). */
internal val SidebarWidth = 260.dp
internal val SidebarRailWidth = 72.dp

/**
 * 넓은 화면의 고정 사이드바. 메뉴 줄 오른쪽 끝에 서버가 준 숫자 알약 — [badges](폰 하단 막대와 같은 수) 없으면
 * [quiet](사이드바에만 붙이는 수, 브리핑 안 읽은 새 소식). 색은 폰 '전체' 화면 줄과 같다(LEADER-1000, UX-278).
 * [onToggle]이 있으면 맨 위 줄 오른쪽(접힘이면 그 자리 가운데)의 버튼으로 아이콘 줄([collapsed])로 접고 편다(LEADER-692).
 */
@Composable
internal fun Sidebar(
    me: Me,
    selectedKey: String,
    collapsed: Boolean = false,
    onToggle: (() -> Unit)? = null,
    badges: Map<String, Int> = emptyMap(),
    quiet: Map<String, Int> = emptyMap(),
    marks: Set<String> = emptySet(),
    /** 계산 나눠 주기 상태 — 작업 중이면 맨 아래 '나' 줄 둘째 줄에 진행 %(LEADER-1480, UX 명세 DV-22200). 접힌 줄에는 없다. */
    compute: ComputeStatus? = null,
    onSelect: (String) -> Unit,
) {
    if (collapsed) return SidebarRail(me, selectedKey, onToggle, badges, quiet, marks, onSelect)
    val c = MoonletTheme.colors
    // 사이드바 색은 상태 표시줄·신호등 줄 밑까지 칠하고, 글은 그 아래로(DV-481).
    Column(
        Modifier.fillMaxHeight().background(c.nav)
            .windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Vertical + WindowInsetsSides.Start))
            .width(SidebarWidth).padding(Space.MD),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Moonlet",
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
                color = c.onAccent,
                modifier = Modifier.weight(1f).padding(horizontal = Space.MD, vertical = Space.LG),
            )
            onToggle?.let {
                IconButton(onClick = it) { Icon(MoonletIcons.PanelClose, contentDescription = "메뉴 접기", tint = c.onNav) }
            }
        }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
            me.menus.forEachIndexed { i, menu ->
                sidebarHeader(me.menus, i)?.let { title ->
                    Text(
                        title,
                        style = MaterialTheme.typography.labelMedium,
                        color = c.onNav,
                        modifier = Modifier.padding(start = Space.MD, top = Space.LG, bottom = Space.XS),
                    )
                }
                SidebarItem(menu.title, menu.key == selectedKey, sidebarCount(menu.key, badges, quiet), countTone(menu.key), menu.key in marks) {
                    onSelect(menu.key)
                }
            }
        }
        Row(
            Modifier.clip(RoundedCornerShape(Radius.MD))
                .background(if (selectedKey == ME) c.onNav.copy(alpha = 0.16f) else c.nav)
                .clickable { onSelect(ME) }
                .padding(Space.MD),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Avatar(me.user.label, me.user.id, AvatarSize.M)
            Column(Modifier.padding(start = Space.MD).weight(1f)) {
                Text(me.user.label, color = c.onAccent, style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(sidebarMeLine(compute), color = c.onNav, style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

/**
 * 아이콘 줄로 접은 사이드바(LEADER-692 · 집주인 지시 LEADER-693): 맨 위 펼치기 버튼 + 폰 떠 있는 탭 바와 같은 칸만.
 * 칸 목록과 고른 칸은 탭 바와 같은 함수([phoneTabs]·[activeTab])로 정한다 — 탭 바 칸(서버 pin)이 바뀌면 이 줄도 따라 바뀐다.
 * 탭 바에 없는 메뉴(관리·VPN·나 등)를 보고 있으면 탭 바처럼 맨 끝 '전체' 칸이 고른 칸이다.
 * 아이콘에 마우스를 올리면 칸 이름이 툴팁으로 뜬다. 숫자 뱃지는 탭 바처럼 아이콘 위에 — 칸의 수는 [badges] 없으면 [quiet],
 * '전체' 칸은 탭 바와 같이 [badges]만 더한다(LEADER-1000).
 */
@Composable
private fun SidebarRail(
    me: Me,
    selectedKey: String,
    onToggle: (() -> Unit)?,
    badges: Map<String, Int>,
    quiet: Map<String, Int>,
    marks: Set<String>,
    onSelect: (String) -> Unit,
) {
    val c = MoonletTheme.colors
    val tabs = phoneTabs(me, badges, quiet, marks)
    val active = activeTab(tabs, selectedKey)
    Column(
        Modifier.fillMaxHeight().background(c.nav)
            .windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Vertical + WindowInsetsSides.Start))
            .width(SidebarRailWidth).padding(vertical = Space.MD),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // 펼친 사이드바의 제목 줄과 같은 맨 위 줄에 둔다.
        Box(Modifier.padding(vertical = Space.SM), contentAlignment = Alignment.Center) {
            onToggle?.let {
                IconButton(onClick = it) { Icon(MoonletIcons.PanelOpen, contentDescription = "메뉴 펼치기", tint = c.onNav) }
            }
        }
        HorizontalDivider(Modifier.width(32.dp).padding(bottom = Space.SM), color = c.onNav.copy(alpha = 0.3f))
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), horizontalAlignment = Alignment.CenterHorizontally) {
            tabs.forEach { tab ->
                val selected = tab.key == active
                RailItem(tab.label, selected, { onSelect(tab.key) }) {
                    // 탭 바 칸과 같은 모양: 고르면 채운 아이콘, 아니면 윤곽
                    val path = if (selected) tab.iconPath else tab.iconPathOutlined ?: tab.iconPath
                    BadgedBox(badge = { TabBadge(tab) }) {
                        Icon(
                            tab.icon ?: rememberPathIcon(path) ?: MoonletIcons.Home,
                            contentDescription = tab.label,
                            tint = if (selected) c.onAccent else c.onNav,
                            modifier = Modifier.size(IconSize.L),
                        )
                    }
                }
            }
        }
    }
}

/** 아이콘 줄 한 칸: 48dp 칸, 고르면 옅은 바탕. 마우스를 올리면 [title] 툴팁. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun RailItem(title: String, selected: Boolean, onClick: () -> Unit, icon: @Composable () -> Unit) {
    val c = MoonletTheme.colors
    TooltipBox(
        positionProvider = TooltipDefaults.rememberTooltipPositionProvider(TooltipAnchorPosition.Right),
        tooltip = {
            // 다크는 스낵바와 같은 6dp 높이 색 + floatingEdge(LEADER-802), 라이트는 Material 기본 그대로
            val raised = overlaySurfaceColor()
            if (raised == null) PlainTooltip { Text(title) }
            else PlainTooltip(Modifier.border(floatingEdge(c), TooltipDefaults.plainTooltipContainerShape), containerColor = raised) { Text(title) }
        },
        state = rememberTooltipState(),
        focusable = false,
    ) {
        Box(
            Modifier.padding(vertical = 2.dp).size(48.dp).clip(RoundedCornerShape(Radius.MD))
                .background(if (selected) c.onNav.copy(alpha = 0.16f) else c.nav)
                .clickable(onClickLabel = title, onClick = onClick),
            contentAlignment = Alignment.Center,
        ) { icon() }
    }
}

/**
 * 사이드바에서 [i]번째 메뉴 위에 둘 묶음 제목. 묶음·순서는 서버가 보낸 메뉴 순서 그대로라 폰 '전체' 화면과 같다
 * (catalog.GROUPS, 집주인 지시 LEADER-650). 묶음이 바뀌는 곳에만, 제목 없는 묶음(홈)은 null.
 */
internal fun sidebarHeader(menus: List<Menu>, i: Int): String? =
    menus[i].groupTitle.takeIf { it.isNotEmpty() && menus[i].group != menus.getOrNull(i - 1)?.group }

/** 사이드바 메뉴 [key]의 숫자: 폰 하단 막대와 같은 수([badges]) 없으면 사이드바에만 붙이는 수([quiet]). 0이면 알약 없음. */
internal fun sidebarCount(key: String, badges: Map<String, Int>, quiet: Map<String, Int>): Int = badges[key] ?: quiet[key] ?: 0

/** 숫자 알약 색 — 폰 '전체' 화면 줄(서버 home._menu_row)과 같다: TF·그리핀은 사람 차례(노랑), 나머지는 개수(파랑). */
internal fun countTone(key: String): String = if (key == "tf" || key == Menu.GRIFFIN) "human" else "accent"

@Composable
internal fun SidebarItem(title: String, selected: Boolean, count: Int, tone: String, mark: Boolean, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    Row(
        Modifier.fillMaxWidth()
            .padding(vertical = 1.dp)
            .clip(RoundedCornerShape(Radius.MD))
            .background(if (selected) c.onNav.copy(alpha = 0.16f) else c.nav)
            .clickable(onClick = onClick)
            .padding(horizontal = Space.MD, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            title,
            style = MaterialTheme.typography.bodyLarge,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
            color = if (selected) c.onAccent else c.onNav,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        if (count > 0) CountBadge(count, tone, Modifier.padding(start = Space.SM))
        else if (mark) NewMarkBadge(Modifier.padding(start = Space.SM))  // 수가 먼저, 없으면 "N"(LEADER-1033)
    }
}
