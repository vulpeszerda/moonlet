package com.stellaforge.moonlet.ui.shell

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
import com.stellaforge.moonlet.ui.feature.FeatureScreen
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

    val scope = rememberCoroutineScope()
    val signOut: () -> Unit = { scope.launch { core.session.signOut() } }

    BoxWithConstraints(Modifier.fillMaxSize()) {
        if (maxWidth >= WideLayoutBreakpoint) {
            PermanentNavigationDrawer(
                drawerContent = {
                    PermanentDrawerSheet(Modifier.width(260.dp)) {
                        DrawerContent(me, selected?.key, onSelect = { selectedKey = it }, onSignOut = signOut)
                    }
                },
            ) {
                Destination(core, me, selected)
            }
        } else {
            val drawerState = rememberDrawerState(DrawerValue.Closed)
            ModalNavigationDrawer(
                drawerState = drawerState,
                drawerContent = {
                    ModalDrawerSheet(Modifier.width(280.dp)) {
                        DrawerContent(
                            me,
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
                            title = { Text("Moonlet", color = MaterialTheme.colorScheme.primary) },
                            navigationIcon = {
                                IconButton(onClick = { scope.launch { drawerState.open() } }) {
                                    Icon(MoonletIcons.Menu, contentDescription = "메뉴")
                                }
                            },
                        )
                    },
                ) { padding ->
                    Column(Modifier.padding(padding)) { Destination(core, me, selected) }
                }
            }
        }
    }
}

/** 메뉴 키 → 화면. 모르는 키는 범용 기능 화면으로 처리해 서버에서 메뉴를 추가해도 깨지지 않는다. */
@Composable
private fun Destination(core: MoonletCore, me: Me, menu: Menu?) {
    when (menu?.key) {
        null -> Text("사용할 수 있는 메뉴가 없습니다. 관리자에게 권한을 요청하세요.", Modifier.padding(24.dp))
        Menu.ADMIN_MEMBERS -> MembersScreen(core, me)
        Menu.ADMIN_ROLES -> RolesScreen(core)
        else -> FeatureScreen(core, menu)
    }
}

@Composable
private fun DrawerContent(me: Me, selectedKey: String?, onSelect: (String) -> Unit, onSignOut: () -> Unit) {
    Column(Modifier.fillMaxHeight().verticalScroll(rememberScrollState()).padding(12.dp)) {
        Text("Moonlet", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(12.dp))
        Column(Modifier.padding(horizontal = 12.dp)) {
            Text(me.user.label, style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.padding(2.dp))
            Badge(me.user.role.name)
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
private fun MenuItem(menu: Menu, selected: Boolean, onSelect: (String) -> Unit) {
    NavigationDrawerItem(label = { Text(menu.title) }, selected = selected, onClick = { onSelect(menu.key) })
}
