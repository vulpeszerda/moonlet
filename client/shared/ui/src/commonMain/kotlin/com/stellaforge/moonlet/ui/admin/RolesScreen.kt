package com.stellaforge.moonlet.ui.admin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionManager
import com.stellaforge.moonlet.core.data.AdminRepository
import com.stellaforge.moonlet.core.model.Permission
import com.stellaforge.moonlet.core.model.Role
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.TextPill
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel
import com.stellaforge.moonlet.ui.theme.MoonletIcons

internal class RolesViewModel(
    private val repo: AdminRepository,
    private val session: SessionManager,
) : ScreenViewModel() {
    var roles by mutableStateOf<List<Role>>(emptyList())
        private set
    var permissions by mutableStateOf<List<Permission>>(emptyList())
        private set

    fun load() = launch {
        permissions = repo.permissions()
        roles = repo.roles()
    }

    fun toggle(role: Role, permission: String) = launch {
        val next = role.permissions.toSet().let { if (permission in it) it - permission else it + permission }
        replace(repo.setPermissions(role, next))
        session.refresh() // 내 역할의 권한이 바뀌었으면 메뉴에 바로 반영
    }

    fun create(key: String, name: String) = launch {
        repo.createRole(key, name, emptySet())
        roles = repo.roles()
    }

    fun delete(role: Role) = launch {
        repo.deleteRole(role)
        roles = roles - role
    }

    private fun replace(updated: Role) {
        roles = roles.map { if (it.key == updated.key) updated else it }
    }
}

@Composable
internal fun RolesScreen(core: MoonletCore) {
    val vm = viewModel { RolesViewModel(core.admin, core.session) }
    // 열 때마다 새로 받는다 — 새로고침 버튼이 없다(LEADER-600).
    LaunchedEffect(vm) { vm.load() }
    var creating by remember { mutableStateOf(false) }

    ScreenScaffold(
        title = "역할과 권한",
        loading = vm.loading,
        error = vm.error,
        actions = { IconButton(onClick = { creating = true }) { Icon(MoonletIcons.Add, contentDescription = "역할 추가") } },
    ) {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = ScreenContentPadding) {
            items(vm.roles, key = { it.key }) { role ->
                // 줄 key + animateItem(UX-161): 역할을 더하고 지울 때 그 줄만 움직인다
                Box(Modifier.animateItem()) { RoleCard(role, vm.permissions, onToggle = { vm.toggle(role, it) }, onDelete = { vm.delete(role) }) }
            }
        }
    }

    if (creating) {
        CreateRoleDialog(onDismiss = { creating = false }, onCreate = { key, name ->
            vm.create(key, name)
            creating = false
        })
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RoleCard(role: Role, permissions: List<Permission>, onToggle: (String) -> Unit, onDelete: () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(role.name, style = MaterialTheme.typography.titleMedium)
                Text(role.key, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (role.isSystem) TextPill("기본", MoonletTheme.colors.statusIdleBg)
                Text("${role.memberCount}명", style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                if (!role.isSystem) {
                    TextButton(onClick = onDelete, enabled = role.memberCount == 0) {
                        Text("삭제", color = MoonletTheme.colors.danger)
                    }
                }
            }
            if (!role.editable) {
                Text("Captain은 항상 모든 권한을 가집니다.", style = MaterialTheme.typography.bodySmall, color = MoonletTheme.colors.statusHumanText)
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                permissions.forEach { p ->
                    MoonletChip(
                        selected = p.key in role.permissions,
                        onClick = { onToggle(p.key) },
                        enabled = role.editable,
                        label = p.title,
                    )
                }
            }
        }
    }
}

@Composable
private fun CreateRoleDialog(onDismiss: () -> Unit, onCreate: (String, String) -> Unit) {
    var key by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    val keyValid = Regex("^[a-z][a-z0-9_-]{1,31}$").matches(key)
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("역할 추가") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(name, { name = it }, label = { Text("이름 (예: Grandparents)") }, singleLine = true)
                OutlinedTextField(
                    key,
                    { key = it.lowercase() },
                    label = { Text("키 (영문 소문자, 예: grandparents)") },
                    singleLine = true,
                    isError = key.isNotEmpty() && !keyValid,
                )
                Text("권한은 만든 뒤 목록에서 켜면 돼요.", style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = { TextButton(onClick = { onCreate(key, name) }, enabled = keyValid && name.isNotBlank()) { Text("추가") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}
