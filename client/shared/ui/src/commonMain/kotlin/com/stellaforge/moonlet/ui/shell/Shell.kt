package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.ui.claude.ClaudeScreen
import com.stellaforge.moonlet.ui.messages.MessagesScreen
import com.stellaforge.moonlet.ui.update.UpdateBanner
import com.stellaforge.moonlet.ui.vpn.VpnScreen
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.PermanentDrawerSheet
import androidx.compose.material3.PermanentNavigationDrawer
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.text.style.TextOverflow
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.ui.admin.MembersScreen
import com.stellaforge.moonlet.ui.admin.RolesScreen
import com.stellaforge.moonlet.ui.common.Badge
import com.stellaforge.moonlet.ui.sdui.ServerScreen
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import kotlinx.coroutines.launch

private val WideLayoutBreakpoint = 840.dp

/**
 * 로그인 후 화면 틀. 서버가 내려준 메뉴(=권한)만 보여주며,
 * 넓은 화면(데스크톱·웹·태블릿)은 고정 사이드바, 좁은 화면(폰)은 서랍 메뉴를 쓴다.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun Shell(core: MoonletCore, me: Me) {
    var selectedKey by rememberSaveable { mutableStateOf(Menu.HOME) }
    // 권한이 바뀌어 현재 메뉴가 사라지면 첫 메뉴로 돌아간다.
    val selected = me.menus.firstOrNull { it.key == selectedKey } ?: me.menus.firstOrNull()
    LaunchedEffect(selected?.key) { selected?.let { selectedKey = it.key } }
    // 알림 등에서 화면을 열어 달라고 하면 그 메뉴로 옮긴다(화면은 그 메뉴의 ServerScreen이 쌓는다).
    LaunchedEffect(core) { core.openRequests.collect { link -> link?.let { selectedKey = it.menu } } }

    val scope = rememberCoroutineScope()
    val signOut: () -> Unit = { scope.launch { core.session.signOut() } }
    val connection by core.realtime.state.collectAsState()

    // 앱을 보고 있는 동안 새 메시지가 오면 화면 아래에 잠깐 띄운다(중복은 MessageCenter가 이미 걸렀다).
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(core) {
        core.messages.incoming.collect { snackbar.showSnackbar("${it.title}  ${it.body}", withDismissAction = true) }
    }

    BoxWithConstraints(Modifier.fillMaxSize()) {
        if (maxWidth >= WideLayoutBreakpoint) {
            PermanentNavigationDrawer(
                drawerContent = {
                    PermanentDrawerSheet(Modifier.width(260.dp)) {
                        DrawerContent(me, connection, selected?.key, onSelect = { selectedKey = it }, onSignOut = signOut)
                    }
                },
            ) {
                Column {
                    UpdateBanner(core.updates)
                    Destination(core, me, selected, onOpenMenu = { selectedKey = it })
                }
            }
        } else {
            val drawerState = rememberDrawerState(DrawerValue.Closed)
            val topBar = remember { TopBarState() }
            ModalNavigationDrawer(
                drawerState = drawerState,
                drawerContent = {
                    ModalDrawerSheet(Modifier.width(280.dp)) {
                        DrawerContent(
                            me,
                            connection,
                            selected?.key,
                            onSelect = {
                                selectedKey = it
                                scope.launch { drawerState.close() }
                            },
                            onSignOut = signOut,
                        )
                    }
                },
            ) {
                Scaffold(
                    topBar = {
                        TopAppBar(
                            // 화면 제목은 각 화면이 그리므로 상단 바에는 앱 이름만 둔다.
                            // 하위 화면이면 뒤로 가기 + 화면 제목, 아니면 메뉴 + 앱 이름.
                            title = {
                                val sub = topBar.title
                                if (sub != null) Text(sub, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                else Text("Moonlet", color = MaterialTheme.colorScheme.primary)
                            },
                            navigationIcon = {
                                val back = topBar.onBack
                                if (back != null) {
                                    IconButton(onClick = back) { Icon(MoonletIcons.Back, contentDescription = "뒤로") }
                                } else {
                                    IconButton(onClick = { scope.launch { drawerState.open() } }) {
                                        Icon(MoonletIcons.Menu, contentDescription = "메뉴")
                                    }
                                }
                            },
                            actions = {
                                topBar.onRefresh?.let { refresh ->
                                    if (topBar.loading) CircularProgressIndicator(Modifier.padding(8.dp).size(20.dp), strokeWidth = 2.dp)
                                    IconButton(onClick = refresh) { Icon(MoonletIcons.Refresh, contentDescription = "새로고침") }
                                }
                            },
                        )
                    },
                ) { padding ->
                    Column(Modifier.padding(padding)) {
                        UpdateBanner(core.updates)
                        CompositionLocalProvider(LocalTopBar provides topBar) {
                            Destination(core, me, selected, onOpenMenu = { selectedKey = it })
                        }
                    }
                }
            }
        }
        SnackbarHost(snackbar, Modifier.align(Alignment.BottomCenter).padding(16.dp))
    }
}

/**
 * 메뉴 키 → 화면. 전용 화면이 없는 키(홈 포함)는 서버 정의 화면(SDUI)으로 그리므로
 * 서버에서 메뉴·화면을 추가하거나 고쳐도 앱 배포가 필요 없다.
 */
@Composable
private fun Destination(core: MoonletCore, me: Me, menu: Menu?, onOpenMenu: (String) -> Unit) {
    when (menu?.key) {
        null -> Text("사용할 수 있는 메뉴가 없습니다. 관리자에게 권한을 요청하세요.", Modifier.padding(24.dp))
        Menu.ADMIN_MEMBERS -> MembersScreen(core, me)
        Menu.ADMIN_ROLES -> RolesScreen(core)
        Menu.ADMIN_CLAUDE -> ClaudeScreen(core)
        Menu.MESSAGES -> MessagesScreen(core)
        Menu.VPN -> VpnScreen(core)
        // 메뉴 키마다 화면 스택을 따로 둔다(key가 바뀌면 다른 ViewModel).
        else -> ServerScreen(core, menu, onOpenMenu)
    }
}

@Composable
private fun DrawerContent(me: Me, connection: ConnectionState, selectedKey: String?, onSelect: (String) -> Unit, onSignOut: () -> Unit) {
    Column(Modifier.fillMaxHeight().verticalScroll(rememberScrollState()).padding(12.dp)) {
        Text("Moonlet", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(12.dp))
        Column(Modifier.padding(horizontal = 12.dp)) {
            Text(me.user.label, style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.padding(2.dp))
            Badge(me.user.role.name)
            ConnectionIndicator(connection)
        }
        Spacer(Modifier.padding(8.dp))

        val (admin, main) = me.menus.partition { it.isAdmin }
        main.forEach { MenuItem(it, it.key == selectedKey, onSelect) }
        if (admin.isNotEmpty()) {
            HorizontalDivider(Modifier.padding(vertical = 8.dp))
            Text("관리", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(12.dp))
            admin.forEach { MenuItem(it, it.key == selectedKey, onSelect) }
        }

        Spacer(Modifier.weight(1f))
        HorizontalDivider(Modifier.padding(vertical = 8.dp))
        TextButton(onClick = onSignOut) { Text("로그아웃") }
    }
}

@Composable
private fun ConnectionIndicator(state: ConnectionState) {
    val (label, color) = when (state) {
        ConnectionState.Connected -> "실시간 연결됨" to MaterialTheme.colorScheme.secondary
        ConnectionState.Connecting -> "연결 중" to MaterialTheme.colorScheme.tertiary
        ConnectionState.Disconnected -> "연결 끊김 · 재시도 중" to MaterialTheme.colorScheme.error
    }
    Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp).background(color, CircleShape))
        Text(label, style = MaterialTheme.typography.labelSmall, color = color, modifier = Modifier.padding(start = 6.dp))
    }
}

@Composable
private fun MenuItem(menu: Menu, selected: Boolean, onSelect: (String) -> Unit) {
    NavigationDrawerItem(label = { Text(menu.title) }, selected = selected, onClick = { onSelect(menu.key) })
}
