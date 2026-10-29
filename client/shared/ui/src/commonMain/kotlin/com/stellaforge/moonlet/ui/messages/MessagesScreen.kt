package com.stellaforge.moonlet.ui.messages

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.MessageCenter
import com.stellaforge.moonlet.core.messaging.Recipient
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.DateDivider
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.MessageRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Radius
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.TouchTarget

internal class MessagesViewModel(private val center: MessageCenter) : ScreenViewModel() {
    var recipients by mutableStateOf<List<Recipient>>(emptyList())
        private set
    var lastSent by mutableStateOf<String?>(null)
        private set

    init {
        load()
    }

    fun load() = launch {
        recipients = center.recipients()
        center.refreshInbox()
    }

    fun send(to: Recipient, title: String, body: String) = launch {
        center.send(to.id, title, body)
        lastSent = "${to.label}에게 보냈어요"
    }
}

/**
 * 메시지(모양만 바꿈 — 사람 결정 UP-58). 받은 메시지를 행으로, 오래된 것이 위·새 것이 아래, 날짜 구분선.
 * 아래에 고정된 한 줄 입력줄을 누르면 보내기 칸(받는 사람·제목·내용)이 펼쳐진다.
 */
@Composable
internal fun MessagesScreen(core: MoonletCore, me: Me) {
    val vm = viewModel { MessagesViewModel(core.messages) }
    val inbox by core.messages.inbox.collectAsState()

    ScreenScaffold("메시지", vm.loading, vm.error, onRefresh = vm::load) {
        MessagesContent(inbox, vm.recipients.filter { it.id != me.user.id }, vm.lastSent, onSend = vm::send)
    }
}

/** 화면 본문(스냅샷 시험도 이것을 그린다). */
@Composable
internal fun MessagesContent(inbox: List<InboxMessage>, recipients: List<Recipient>, lastSent: String?, onSend: (Recipient, String, String) -> Unit) {
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (inbox.isEmpty()) EmptyState("아직 받은 메시지가 없어요", icon = MoonletIcons.Chat)
            else MessageList(inbox)
        }
        Composer(recipients, lastSent, onSend)
    }
}

/** 받은편지함은 새 것이 앞이다. reverseLayout으로 새 것이 아래에 오고, 날짜가 바뀌는 곳(위쪽)에 구분선을 넣는다. */
@Composable
private fun MessageList(inbox: List<InboxMessage>) {
    val today = MessageTime.today()
    LazyColumn(Modifier.fillMaxSize(), reverseLayout = true) {
        inbox.forEachIndexed { i, m ->
            item(key = m.id) {
                MessageRow(m.senderName, m.senderId, MessageTime.clock(m.createdAt), m.subject, m.body)
            }
            val day = MessageTime.day(m.createdAt)
            val olderDay = inbox.getOrNull(i + 1)?.let { MessageTime.day(it.createdAt) }
            if (day != null && day != olderDay) item(key = "day-$day-${m.id}") { DateDivider(MessageTime.dayLabel(day, today)) }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Composer(recipients: List<Recipient>, lastSent: String?, onSend: (Recipient, String, String) -> Unit) {
    val c = MoonletTheme.colors
    var open by rememberSaveable { mutableStateOf(false) }
    var to by rememberSaveable { mutableStateOf<Int?>(null) }
    var title by rememberSaveable { mutableStateOf("") }
    var body by rememberSaveable { mutableStateOf("") }
    val ready = to != null && title.isNotBlank() && body.isNotBlank()
    val send = {
        recipients.firstOrNull { it.id == to }?.let { onSend(it, title, body) }
        title = ""
        body = ""
        open = false
    }

    Column(Modifier.fillMaxWidth().padding(top = Space.SM), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
        lastSent?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = c.success) }
        if (open) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                recipients.forEach { r -> FilterChip(selected = to == r.id, onClick = { to = r.id }, label = { Text(r.label) }) }
            }
            OutlinedTextField(title, { title = it }, label = { Text("제목") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(body, { body = it }, label = { Text("내용") }, modifier = Modifier.fillMaxWidth())
            // 보내기 버튼은 늘 같은 자리, 다 채우기 전에는 흐리게(배치 규칙)
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM), modifier = Modifier.align(Alignment.End)) {
                MoonletButton("접기", onClick = { open = false }, variant = ButtonVariant.TEXT)
                MoonletButton("보내기", onClick = send, icon = MoonletIcons.Send, enabled = ready)
            }
        } else {
            // 한 줄 입력줄(48dp). 누르면 보내기 칸이 펼쳐진다.
            Row(
                Modifier.fillMaxWidth().heightIn(min = TouchTarget)
                    .background(c.track, RoundedCornerShape(Radius.LG))
                    .clickable { open = true }
                    .padding(start = Space.LG),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("메시지 보내기…", style = MaterialTheme.typography.bodyMedium, color = c.textMuted, modifier = Modifier.weight(1f))
                IconButton(onClick = { open = true }) { Icon(MoonletIcons.Send, contentDescription = "보내기 칸 열기", tint = c.accent) }
            }
        }
    }
}
