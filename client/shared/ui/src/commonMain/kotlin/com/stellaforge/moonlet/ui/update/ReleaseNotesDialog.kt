package com.stellaforge.moonlet.ui.update

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.stellaforge.moonlet.core.update.ReleaseNotes
import com.stellaforge.moonlet.ui.common.CoversWeb
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.keepWords

/** 팝업에 바로 보이는 항목 수. 나머지는 "그 밖에 N개 더"로 접고 업데이트 기록(home/releases)에서 본다. */
internal const val ReleaseNotesShown = 3

/** 부제: 건너뛴 경우 "0.1.118 → 0.1.122 · 바뀐 점 4개", 한 버전이면 "0.1.122 · 바뀐 점 1개"(UX-343 안 A). */
internal fun releaseNotesSubtitle(notes: ReleaseNotes): String {
    val to = notes.items.first().versionName
    val from = notes.fromVersionName?.takeIf { notes.items.size > 1 }
    return "${if (from != null) "$from → $to" else to} · 바뀐 점 ${notes.items.size}개"
}

/**
 * 업데이트 뒤 첫 실행 때 홈 위에 뜨는 바뀐 점 팝업(집주인 지시 LEADER-1159, 결정 LEADER-1160 안 A).
 * 구성원 대화상자와 같은 면·모서리에 목록을 담은 변형(docs/design-system.md 대화상자 줄): 목록만 스크롤되고 버튼은 늘 보인다.
 * 바깥 누르기·뒤로 가기·[확인]은 [onDismiss], [업데이트 기록 보기]는 [onOpenHistory](닫기를 겸한다).
 */
@Composable
internal fun ReleaseNotesDialog(notes: ReleaseNotes, onDismiss: () -> Unit, onOpenHistory: () -> Unit) {
    CoversWeb()
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        ReleaseNotesCard(notes, onDismiss, onOpenHistory)
    }
}

internal const val NotesCardTag = "card"
internal const val NotesHistoryTag = "history"
internal const val NotesOkTag = "ok"

/** [onPlaced]는 시험에서 카드 폭·버튼 자리를 재려고 쓴다. */
@Composable
internal fun ReleaseNotesCard(
    notes: ReleaseNotes,
    onDismiss: () -> Unit,
    onOpenHistory: () -> Unit,
    onPlaced: ((String, LayoutCoordinates) -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    fun Modifier.placed(tag: String) = onGloballyPositioned { onPlaced?.invoke(tag, it) }
    // 좌우 화면 끝에서 24dp(360dp 폰에서 312dp), 데스크톱은 최대 400dp로 가운데
    Surface(
        Modifier.padding(horizontal = 24.dp, vertical = 24.dp).widthIn(max = 400.dp).fillMaxWidth().placed(NotesCardTag),
        shape = RoundedCornerShape(28.dp),
        color = c.surfaceRaised,
        contentColor = c.text,
    ) {
        Column(Modifier.padding(start = 24.dp, end = 24.dp, top = 24.dp, bottom = 12.dp)) {
            Text("업데이트했어요", style = type.titleLarge.copy(fontSize = 22.sp, fontWeight = FontWeight.SemiBold), color = c.text)
            Spacer(Modifier.height(4.dp))
            Text(releaseNotesSubtitle(notes), style = type.bodySmall.copy(fontSize = 13.sp), color = c.textMuted)
            Spacer(Modifier.height(8.dp))
            Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
                notes.items.take(ReleaseNotesShown).forEachIndexed { i, item ->
                    if (i > 0) HorizontalDivider(thickness = 1.dp, color = c.line)
                    Column(Modifier.padding(vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(item.notes.keepWords(), style = type.bodyLarge.copy(fontSize = 15.sp, lineHeight = 22.sp), color = c.text)
                        Text("${item.versionName} · ${item.date}", style = type.labelSmall.copy(fontSize = 12.sp), color = c.textMuted)
                    }
                }
                val more = notes.items.size - ReleaseNotesShown
                if (more > 0) {
                    Text(
                        "그 밖에 ${more}개 더 — 업데이트 기록에서 볼 수 있어요".keepWords(),
                        Modifier.padding(top = 4.dp, bottom = 4.dp),
                        style = type.bodySmall.copy(fontSize = 13.sp), color = c.textMuted,
                    )
                }
            }
            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)) {
                MoonletButton("업데이트 기록 보기", onClick = onOpenHistory, Modifier.placed(NotesHistoryTag), variant = ButtonVariant.TEXT)
                MoonletButton("확인", onClick = onDismiss, Modifier.placed(NotesOkTag))
            }
        }
    }
}
