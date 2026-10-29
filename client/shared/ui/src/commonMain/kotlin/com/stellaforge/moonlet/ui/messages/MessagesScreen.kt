package com.stellaforge.moonlet.ui.messages

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.MessageCenter
import com.stellaforge.moonlet.core.messaging.Recipient
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.moonletButtonColors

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

@Composable
internal fun MessagesScreen(core: MoonletCore) {
    val vm = viewModel { MessagesViewModel(core.messages) }
    val inbox by core.messages.inbox.collectAsState()

    ScreenScaffold("메시지", vm.loading, vm.error, onRefresh = vm::load) {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item { Composer(vm.recipients, vm.lastSent, onSend = vm::send) }
            item {
                Text(
                    "받은 메시지",
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 12.dp),
                )
            }
            if (inbox.isEmpty()) item { Text("아직 받은 메시지가 없어요.", style = MaterialTheme.typography.bodySmall) }
            items(inbox, key = { it.id }) { MessageRow(it) }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Composer(recipients: List<Recipient>, lastSent: String?, onSend: (Recipient, String, String) -> Unit) {
    var to by rememberSaveable { mutableStateOf<Int?>(null) }
    var title by rememberSaveable { mutableStateOf("") }
    var body by rememberSaveable { mutableStateOf("") }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("메시지 보내기", style = MaterialTheme.typography.titleSmall)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                recipients.forEach { r -> FilterChip(selected = to == r.id, onClick = { to = r.id }, label = { Text(r.label) }) }
            }
            OutlinedTextField(title, { title = it }, label = { Text("제목") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(body, { body = it }, label = { Text("내용") }, modifier = Modifier.fillMaxWidth())
            Button(
                onClick = {
                    recipients.firstOrNull { it.id == to }?.let { onSend(it, title, body) }
                    title = ""
                    body = ""
                },
                enabled = to != null && title.isNotBlank() && body.isNotBlank(),
                colors = moonletButtonColors(),
            ) { Text("보내기") }
            lastSent?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MoonletTheme.colors.success) }
        }
    }
}

@Composable
private fun MessageRow(message: InboxMessage) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Text(message.title, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
            Text(message.body, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp))
            Text(
                message.createdAt.replace('T', ' ').removeSuffix("Z") + " UTC",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 6.dp),
            )
        }
    }
}
