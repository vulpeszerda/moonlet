package com.stellaforge.moonlet.ui.claude

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.claude.ClaudeAuthRepository
import com.stellaforge.moonlet.core.claude.ClaudeAuthStatus
import com.stellaforge.moonlet.core.claude.ClaudeQuota
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.StatusStyle
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.keepWords
import com.stellaforge.moonlet.ui.theme.moonletButtonColors
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel

internal class ClaudeViewModel(private val claude: ClaudeAuthRepository) : ScreenViewModel() {
    var status by mutableStateOf<ClaudeAuthStatus?>(null)
        private set
    var notice by mutableStateOf<String?>(null)
        private set

    fun load() = launch { status = claude.status() }

    /** 맥에서 로그인을 새로 띄우고, 받은 승인 URL을 [open]으로 연다. */
    fun start(open: (String) -> Unit) = launch {
        notice = null
        val pending = claude.startLogin()
        status = status?.copy(pending = pending) ?: claude.status()
        runCatching { open(pending.url) }
    }

    fun submit(code: String) = launch {
        val result = claude.submitCode(code)
        // 로그인 응답에는 사용량이 없어 보던 값을 둔다
        status = result.status.copy(quota = result.status.quota ?: status?.quota)
        if (result.ok) notice = "로그인했어요. ${result.message}" else error = result.message
    }

    fun cancel() = launch {
        claude.cancelLogin()
        notice = null
        status = claude.status()
    }
}

/**
 * 맥의 Claude Code 인증이 만료됐을 때 휴대폰에서 다시 로그인한다(집주인 전용). 옛 서버의 'Claude' 메뉴와
 * 'AI 사용량' 메뉴 스택 안 화면([ClaudeLoginKind] — 제목 "Claude 로그인", 뒤로 가면 'AI 사용량', UP-262)이 같이 쓴다.
 */
@Composable
internal fun ClaudeScreen(core: MoonletCore, title: String = "Claude", onBack: (() -> Unit)? = null, key: String? = null) {
    val vm = viewModel(key = key) { ClaudeViewModel(core.claude) }
    val uriHandler = LocalUriHandler.current
    // 열 때마다 새로 받는다(인증 상태·사용량) — 새로고침 버튼이 없다(LEADER-600).
    LaunchedEffect(vm) { vm.load() }

    // 회색 바탕 + 흰 카드(moonlet #181 안 D, #204) — 상태색 글자가 흰 카드 위에서 대비 4.5:1을 넘는다.
    ScreenScaffold(title, vm.loading, vm.error, onBack = onBack, background = MoonletTheme.colors.bgGrouped) {
        ClaudeContent(
            status = vm.status,
            notice = vm.notice,
            busy = vm.loading,
            onStart = { vm.start(uriHandler::openUri) },
            onOpen = { url -> runCatching { uriHandler.openUri(url) } },
            onSubmit = vm::submit,
            onCancel = vm::cancel,
        )
    }
}

/** Claude 화면 본문. 한국어 글은 띄어쓰기 자리에서만 줄바꿈한다(keepWords, LEADER-310 · moonlet #151·#207). */
@Composable
internal fun ClaudeContent(
    status: ClaudeAuthStatus?,
    notice: String?,
    busy: Boolean,
    onStart: () -> Unit,
    onOpen: (String) -> Unit,
    onSubmit: (String) -> Unit,
    onCancel: () -> Unit,
) {
    val pending = status?.pending
    Column(Modifier.verticalScroll(rememberScrollState()).padding(ScreenContentPadding), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (status != null) StatusCard(status)
        status?.quota?.let { QuotaCard(it) }
        notice?.let { Text(it.keepWords(), color = MoonletTheme.colors.success, style = MaterialTheme.typography.bodyMedium) }
        if (pending == null) {
            Button(onClick = onStart, enabled = !busy, colors = moonletButtonColors()) {
                Text((if (status?.loggedIn == true) "다시 로그인" else "Claude 로그인 시작").keepWords())
            }
            Text(
                "맥에서 로그인을 준비하고 승인 페이지를 열어요. 승인한 뒤 화면에 나온 코드를 여기에 붙이면 끝나요.".keepWords(),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else {
            CodeCard(
                url = pending.url,
                busy = busy,
                onOpen = { onOpen(pending.url) },
                onSubmit = onSubmit,
                onCancel = onCancel,
            )
        }
        Text(
            "이미 떠 있던 Claude 세션이 계속 로그인 오류를 내면 그 세션만 다시 시작해 주세요.".keepWords(),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun StatusCard(status: ClaudeAuthStatus) {
    MoonletCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("맥의 Claude Code".keepWords(), style = MaterialTheme.typography.titleSmall)
                if (status.loggedIn) {
                    StatusIndicator("로그인됨", "live")
                } else {
                    StatusIndicator("로그아웃", "blocked")
                }
            }
            status.email?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            status.subscription?.let { Text("플랜: $it".keepWords(), style = MaterialTheme.typography.bodySmall) }
            status.error?.let { Text(it.keepWords(), color = MoonletTheme.colors.danger, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

/** 사용량 두 줄(5시간 세션·이번 주, LEADER-402 — 쓴 %, LEADER-916). 글·톤은 서버가 tf 홈과 같은 계산으로 준다. */
@Composable
internal fun QuotaCard(quota: ClaudeQuota) {
    if (quota.lines.isEmpty()) return
    MoonletCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("사용량".keepWords(), style = MaterialTheme.typography.titleSmall)
            quota.lines.forEach { line ->
                val colors = MoonletTheme.colors.status(line.tone)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    StatusIndicator("", line.tone, StatusStyle.DOT)
                    Text(
                        line.label.keepWords(),
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (line.tone == "idle" || colors == null) MaterialTheme.colorScheme.onSurfaceVariant else colors.text,
                    )
                }
            }
        }
    }
}

@Composable
private fun CodeCard(url: String, busy: Boolean, onOpen: () -> Unit, onSubmit: (String) -> Unit, onCancel: () -> Unit) {
    var code by rememberSaveable { mutableStateOf("") }
    MoonletCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("로그인 대기 중".keepWords(), style = MaterialTheme.typography.titleSmall)
            Text(
                (
                    "1. 승인 페이지에서 Claude 계정으로 로그인하고 허용을 눌러요.\n" +
                        "2. 화면에 나온 코드를 복사해요.\n" +
                        "3. 아래에 붙이고 보내요. 10분이 지나면 다시 시작해야 해요."
                    ).keepWords(),
                style = MaterialTheme.typography.bodySmall,
            )
            OutlinedButton(onClick = onOpen) { Text("승인 페이지 열기".keepWords()) }
            SelectionContainer {
                Text(url, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 3)
            }
            OutlinedTextField(code, { code = it }, label = { Text("인증 코드") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = {
                        onSubmit(code)
                        code = ""
                    },
                    enabled = code.isNotBlank() && !busy,
                    colors = moonletButtonColors(),
                ) { Text("코드 보내기".keepWords()) }
                TextButton(onClick = onCancel, enabled = !busy) { Text("취소".keepWords()) }
            }
        }
    }
}
