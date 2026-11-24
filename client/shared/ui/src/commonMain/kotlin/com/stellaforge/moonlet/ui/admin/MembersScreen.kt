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
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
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
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionManager
import com.stellaforge.moonlet.core.data.AdminRepository
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Role
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.MoonletSwitch
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.TextPill
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel
import com.stellaforge.moonlet.ui.common.scrolledState
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import kotlinx.coroutines.launch

internal class MembersViewModel(
    private val repo: AdminRepository,
    private val session: SessionManager,
) : ScreenViewModel() {
    var members by mutableStateOf<List<Member>>(emptyList())
        private set
    var roles by mutableStateOf<List<Role>>(emptyList())
        private set

    fun load() = launch {
        members = repo.members()
        roles = repo.roles()
    }

    fun invite(email: String, roleKey: String) = launch {
        repo.invite(email, roleKey)
        members = repo.members()
    }

    fun changeRole(member: Member, roleKey: String) = mutate { repo.changeRole(member, roleKey) }

    fun setEnabled(member: Member, enabled: Boolean) = mutate { repo.setEnabled(member, enabled) }

    fun remove(member: Member) = launch {
        repo.remove(member)
        members = members - member
    }

    /** 그 사람의 모든 기기 로그아웃(#822). 상태·역할은 안 바뀌어 목록을 다시 받지 않는다. */
    fun logoutAll(member: Member, onDone: () -> Unit) = launch {
        repo.logoutAll(member)
        onDone()
    }

    /** 내 모든 기기 로그아웃 — 이 기기도 곧바로 로그인 화면으로(401을 기다리지 않는다). */
    fun logoutSelf(me: Member) = launch { session.signOutEverywhere { repo.logoutAll(me) } }

    private fun mutate(block: suspend () -> Member) = launch {
        val updated = block()
        members = members.map { if (it.id == updated.id) updated else it }
        session.refresh()
    }
}

@Composable
internal fun MembersScreen(core: MoonletCore, me: Me) {
    val vm = viewModel { MembersViewModel(core.admin, core.session) }
    // 열 때마다 새로 받는다 — 새로고침 버튼이 없다(LEADER-600).
    LaunchedEffect(vm) { vm.load() }
    var inviting by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<Member?>(null) }

    MembersContent(
        members = vm.members,
        meId = me.user.id,
        loading = vm.loading,
        error = vm.error,
        onInvite = { inviting = true },
        onEdit = { editing = it },
    )

    if (inviting) {
        InviteDialog(vm.roles, onDismiss = { inviting = false }, onInvite = { email, role ->
            vm.invite(email, role)
            inviting = false
        })
    }
    // 확인 창을 거친 '모든 기기 로그아웃' 대상(#822). 누르면 확인 창부터 — 바로 끊지 않는다.
    var confirmLogout by remember { mutableStateOf<Member?>(null) }
    val snackbar = LocalSnackbar.current?.host
    val scope = rememberCoroutineScope()
    editing?.let { target ->
        // 목록이 갱신되면 최신 값으로 다이얼로그를 그린다.
        val current = vm.members.firstOrNull { it.id == target.id }
        if (current == null) {
            editing = null
        } else if (current.id == me.user.id) {
            SelfDialog(member = current, onDismiss = { editing = null }, onLogoutAll = { confirmLogout = current })
        } else {
            MemberDialog(
                member = current,
                roles = vm.roles,
                onDismiss = { editing = null },
                onRole = { vm.changeRole(current, it) },
                onEnabled = { vm.setEnabled(current, it) },
                onRemove = {
                    vm.remove(current)
                    editing = null
                },
                onLogoutAll = if (canLogoutAll(current, me.user)) ({ confirmLogout = current }) else null,
            )
        }
    }
    confirmLogout?.let { target ->
        val self = target.id == me.user.id
        LogoutAllConfirmDialog(
            member = target,
            self = self,
            onDismiss = { confirmLogout = null },
            onConfirm = {
                confirmLogout = null
                editing = null
                if (self) {
                    vm.logoutSelf(target)
                } else {
                    vm.logoutAll(target) {
                        scope.launch { snackbar?.showSnackbar("${target.label}님의 모든 기기를 로그아웃했어요", withDismissAction = true) }
                    }
                }
            },
        )
    }
}

/**
 * 남에게 '모든 기기 로그아웃'을 보일지(#822) — 서버 `logout_member_everywhere`와 같은 규칙:
 * 집주인 계정은 집주인만, Captain 계정은 Captain만(그 밖은 403이라 줄을 숨긴다).
 */
internal fun canLogoutAll(member: Member, me: Member): Boolean {
    if (member.id == me.id) return true
    if (member.isOwner && !me.isOwner) return false
    if (member.role.key == CAPTAIN_ROLE && me.role.key != CAPTAIN_ROLE) return false
    return true
}

/** 서버 catalog.CAPTAIN. */
private const val CAPTAIN_ROLE = "captain"

/** 구성원 목록 화면(상태 없음 — 스냅샷에서도 그린다). 남인 집주인은 못 누른다. 내 줄은 '내 대화상자'(로그아웃만, #822). */
@Composable
internal fun MembersContent(
    members: List<Member>,
    meId: Int,
    loading: Boolean,
    error: String?,
    onInvite: () -> Unit,
    onEdit: (Member) -> Unit,
) {
    val list = rememberLazyListState()
    ScreenScaffold(
        title = "구성원",
        loading = loading,
        error = error,
        actions = { IconButton(onClick = onInvite) { Icon(MoonletIcons.Add, contentDescription = "초대") } },
        // 회색 바탕 + 흰 카드(#181 안 D, UP-166) — 다른 화면과 같은 층 나누기.
        background = MoonletTheme.colors.bgGrouped,
        scrolled = list.scrolledState(),
    ) {
        LazyColumn(state = list, verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = ScreenContentPadding) {
            items(members, key = { it.id }) { member ->
                val clickable = member.id == meId || !member.isOwner
                // 줄 key + animateItem(UX-161): 초대·빼기 때 그 줄만 나타나고 사라지며 나머지는 밀린다
                Box(Modifier.animateItem()) { MemberRow(member, onClick = if (clickable) ({ onEdit(member) }) else null) }
            }
        }
    }
}

@Composable
internal fun MemberRow(member: Member, onClick: (() -> Unit)?) {
    MoonletCard(Modifier.fillMaxWidth(), onClick = onClick) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(member.label, style = MaterialTheme.typography.titleSmall)
                if (member.displayName != null) {
                    Text(member.email, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                if (member.isOwner) StatusIndicator("집주인", "human")
                TextPill(member.role.name, MoonletTheme.colors.statusIdleBg)
                StatusBadge(member.status)
            }
        }
    }
}

@Composable
private fun StatusBadge(status: UserStatus) = when (status) {
    UserStatus.ACTIVE -> Unit
    UserStatus.INVITED -> TextPill("초대됨", MoonletTheme.colors.accentSoft, MoonletTheme.colors.onAccentSoft)
    UserStatus.DISABLED -> StatusIndicator("비활성", "blocked")
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RolePicker(roles: List<Role>, selected: String?, onSelect: (String) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        roles.forEach { role ->
            MoonletChip(selected = role.key == selected, onClick = { onSelect(role.key) }, label = role.name)
        }
    }
}

@Composable
private fun InviteDialog(roles: List<Role>, onDismiss: () -> Unit, onInvite: (String, String) -> Unit) {
    var email by remember { mutableStateOf("") }
    var role by remember { mutableStateOf(roles.firstOrNull { it.key == "crew" }?.key) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("가족 초대") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("초대한 Google 계정으로 로그인하면 바로 탑승할 수 있어요.", style = MaterialTheme.typography.bodySmall)
                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it },
                    label = { Text("Google 이메일") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                    modifier = Modifier.fillMaxWidth(),
                )
                RolePicker(roles, role) { role = it }
            }
        },
        confirmButton = {
            TextButton(onClick = { onInvite(email, role!!) }, enabled = email.contains('@') && role != null) { Text("초대") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
        containerColor = dialogContainer(),
    )
}

@Composable
internal fun MemberDialog(
    member: Member,
    roles: List<Role>,
    onDismiss: () -> Unit,
    onRole: (String) -> Unit,
    onEnabled: (Boolean) -> Unit,
    onRemove: () -> Unit,
    /** null이면 '모든 기기 로그아웃' 줄을 숨긴다(권한 없음 — 서버가 403을 줄 대상, #822). */
    onLogoutAll: (() -> Unit)? = null,
) {
    var confirmRemove by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(member.label) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(member.email, style = MaterialTheme.typography.bodySmall)
                Text("역할", style = MaterialTheme.typography.labelLarge)
                RolePicker(roles, member.role.key, onRole)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("사용 허용", Modifier.weight(1f))
                    MoonletSwitch(checked = member.status != UserStatus.DISABLED, onCheckedChange = onEnabled)
                }
                if (onLogoutAll != null) LogoutAllRow(member, onLogoutAll)
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
        dismissButton = {
            TextButton(onClick = { if (confirmRemove) onRemove() else confirmRemove = true }) {
                Text(if (confirmRemove) "정말 삭제" else "삭제", color = MaterialTheme.colorScheme.error)
            }
        },
        containerColor = dialogContainer(),
    )
}

/** 내 줄을 눌렀을 때(#822). 서버가 자기 역할·상태 변경을 막으므로 로그아웃 줄만 보인다. */
@Composable
internal fun SelfDialog(member: Member, onDismiss: () -> Unit, onLogoutAll: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(member.label) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(member.email, style = MaterialTheme.typography.bodySmall)
                LogoutAllRow(member, onLogoutAll)
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("닫기") } },
        containerColor = dialogContainer(),
    )
}

/** '모든 기기 로그아웃' 줄. 위험 동작이라 채운 버튼 없이 빨간 글자 버튼. 초대됨(로그인 전)이면 흐리게. */
@Composable
private fun LogoutAllRow(member: Member, onClick: () -> Unit) {
    val invited = member.status == UserStatus.INVITED
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text("모든 기기 로그아웃")
            Text(
                if (invited) "아직 로그인한 기기가 없어요" else "기기를 잃어버렸을 때 써요",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        TextButton(onClick = onClick, enabled = !invited) {
            // enabled=false면 TextButton이 글자색을 흐린 색으로 바꾸도록 색은 켜졌을 때만 준다
            Text("로그아웃", color = if (invited) Color.Unspecified else MaterialTheme.colorScheme.error)
        }
    }
}

/** 누른 뒤 확인 창(#822) — 지금 기기도 끊기는지 알려야 해서 글자만 바꾸지 않고 창을 띄운다. */
@Composable
internal fun LogoutAllConfirmDialog(member: Member, self: Boolean, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (self) "내 모든 기기를 로그아웃할까요?" else "${member.label}님의 모든 기기를 로그아웃할까요?") },
        text = {
            if (self) {
                Text(
                    buildAnnotatedString {
                        withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("지금 쓰는 이 기기도") }
                        append(" 로그아웃돼요. 다른 기기도 모두 로그아웃되고, 다시 Google로 로그인하면 그대로 쓸 수 있어요.")
                    },
                )
            } else {
                Text("휴대폰·컴퓨터 등 로그인한 모든 기기에서 바로 로그아웃돼요. 계정과 역할은 그대로라, 다시 로그인하면 계속 쓸 수 있어요.")
            }
        },
        confirmButton = { TextButton(onClick = onConfirm) { Text("로그아웃", color = MaterialTheme.colorScheme.error) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

/**
 * 멤버 대화상자 바탕. 라이트: surface — 기본 바탕(surfaceContainerHigh = 라이트 track)은 안 고른 칩 면과 같아 칩이 안 보인다(moonlet #190).
 * 다크: surface_raised — 다른 대화상자(기본 surfaceContainerHigh)와 같은 단계. surface면 바탕 위 카드와 같아 한 단계 어둡다(LEADER-850).
 */
@Composable
private fun dialogContainer() = MoonletTheme.colors.let { if (it.isDark) it.surfaceRaised else it.surface }
