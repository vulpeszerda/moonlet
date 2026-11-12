package com.stellaforge.moonlet.ui.messages

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import com.stellaforge.moonlet.ui.sdui.SelectableText
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.ScreenLink
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.MessageCenter
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel
import com.stellaforge.moonlet.ui.common.scrolledState
import com.stellaforge.moonlet.ui.components.Avatar
import com.stellaforge.moonlet.ui.components.AvatarSize
import com.stellaforge.moonlet.ui.components.DateDivider
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space

internal class MessagesViewModel(private val center: MessageCenter) : ScreenViewModel() {
    fun load() = launch { center.refreshInbox() }
}

/** 사람끼리 보낸 옛 메시지의 kind. 보내기는 없앴고(UP-90) 서버도 목록에서 거르지만, 재연결 때 다시 온 것까지 여기서 한 번 더 거른다. */
private const val PERSON_KIND = "message"

/** 알림 종류 → 누르면 열 메뉴. 없는 종류(앱 소식 등)는 갈 곳이 없어 누를 수 없다. */
private val OPEN_MENU = mapOf("tf" to "tf")

/** 목록에 보일 알림(사람끼리 보낸 옛 메시지는 뺀다). */
internal fun notices(inbox: List<InboxMessage>): List<InboxMessage> = inbox.filter { it.kind != PERSON_KIND }

/** 알림을 누르면 갈 곳: 메뉴 [menu]의 화면 [link](푸시와 같은 열 화면). [link]가 없으면(옛 알림) 그 메뉴 첫 화면. */
internal data class NoticeTarget(val menu: String, val link: ScreenLink?)

/** 이 알림을 누르면 갈 곳. 그 메뉴 권한이 없거나 갈 곳이 없는 종류면 null. */
internal fun noticeTarget(m: InboxMessage, menus: Set<String>): NoticeTarget? {
    val menu = OPEN_MENU[m.kind]?.takeIf { it in menus } ?: return null
    return NoticeTarget(menu, m.link?.takeIf { it.menu == menu })
}

/**
 * 앱 안 알림센터 '알림'(UP-90 — 옛 '대화'). 앱 소식·tf 의견 요청을 새 것부터 보여 준다. 보내기는 없다.
 * 메뉴 키는 역할 데이터가 기대므로 옛 이름(messages) 그대로다.
 */
@Composable
internal fun MessagesScreen(core: MoonletCore, me: Me, onOpenMenu: (String) -> Unit) {
    val vm = viewModel { MessagesViewModel(core.messages) }
    val inbox by core.messages.inbox.collectAsState()
    // 화면을 열 때마다 새로 받는다(tf 알림은 푸시만 가고 목록에는 서버에만 남는다).
    LaunchedEffect(Unit) { vm.load() }
    val menus = me.menus.map { it.key }.toSet()

    val list = rememberLazyListState()
    ScreenScaffold("알림", vm.loading, vm.error, scrolled = list.scrolledState()) {
        MessagesContent(inbox, list) { m ->
            noticeTarget(m, menus)?.let { target ->
                // 열 화면이 있으면 푸시를 눌렀을 때와 같은 길(openRequests)로 그 화면을 연다(issue #158).
                { target.link?.let { core.openRequests.value = it } ?: onOpenMenu(target.menu) }
            }
        }
    }
}

/** 화면 본문(스냅샷 시험도 이것을 그린다). [openOf]는 알림마다 누르면 할 일(없으면 누를 수 없다). */
@Composable
internal fun MessagesContent(
    inbox: List<InboxMessage>,
    listState: LazyListState = rememberLazyListState(),
    openOf: (InboxMessage) -> (() -> Unit)?,
) {
    val notices = notices(inbox)
    if (notices.isEmpty()) {
        EmptyState("아직 알림이 없어요", icon = MoonletIcons.Bell)
        return
    }
    val today = MessageTime.today()
    // 새 것이 위. 날짜가 바뀌는 곳마다 구분선.
    LazyColumn(Modifier.fillMaxSize(), state = listState, contentPadding = ScreenContentPadding) {
        notices.forEachIndexed { i, m ->
            val day = MessageTime.day(m.createdAt)
            val newerDay = notices.getOrNull(i - 1)?.let { MessageTime.day(it.createdAt) }
            // 줄 key + animateItem(UX-161): 새 알림이 오면 그 줄만 나타나고 아래는 밀린다
            if (day != null && (i == 0 || day != newerDay)) item(key = "day-$day-${m.id}") { Box(Modifier.animateItem()) { DateDivider(MessageTime.dayLabel(day, today)) } }
            // 알림 글은 골라 복사할 수 있다(DV-469). 누르면 여는 줄도 짧게 누르기는 그대로 연다.
            item(key = m.id) { Box(Modifier.animateItem()) { SelectableText { NoticeRow(m, openOf(m)) } } }
        }
    }
}

@Composable
private fun NoticeRow(m: InboxMessage, onClick: (() -> Unit)?) {
    val c = MoonletTheme.colors
    val icon = when (m.kind) {
        "app_update" -> MoonletIcons.Refresh
        "tf" -> MoonletIcons.Tree
        else -> MoonletIcons.Bell
    }
    Row(
        Modifier.fillMaxWidth()
            .let { if (onClick != null) it.clickable(onClick = onClick) else it }
            .padding(vertical = Space.SM),
        horizontalArrangement = Arrangement.spacedBy(Space.MD),
    ) {
        Avatar(m.title, 0, AvatarSize.M, icon = icon)
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text(
                    m.title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = c.text,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                Text(MessageTime.clock(m.createdAt), style = MaterialTheme.typography.labelSmall, color = c.textMuted)
            }
            Text(m.body, style = MaterialTheme.typography.bodyMedium, color = c.text)
            if (onClick != null) Text("눌러서 열기", style = MaterialTheme.typography.labelSmall, color = c.accent)
        }
    }
}
