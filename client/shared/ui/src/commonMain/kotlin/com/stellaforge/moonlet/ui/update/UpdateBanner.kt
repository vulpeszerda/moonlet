package com.stellaforge.moonlet.ui.update

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.update.UpdateManager
import com.stellaforge.moonlet.core.update.UpdateState
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords

/** 새 버전이 있을 때 화면 위에 뜨는 업데이트 안내. 인앱 업데이트를 지원하는 플랫폼에서만 보인다. */
@Composable
internal fun UpdateBanner(updates: UpdateManager) {
    val state by updates.state.collectAsState()
    UpdateBannerContent(state, updates::startUpdate)
}

internal const val BannerTextTag = "text"
internal const val BannerActionTag = "action"

/** [onPlaced]는 시험에서 글 영역·버튼 자리를 재려고 쓴다. */
@Composable
internal fun UpdateBannerContent(
    state: UpdateState,
    onAction: () -> Unit,
    onPlaced: ((String, LayoutCoordinates) -> Unit)? = null,
) {
    val (title, detail, action) = when (val s = state) {
        UpdateState.None -> return
        is UpdateState.Available -> Triple(
            "새 버전 ${s.release.versionName}이 있어요",
            s.release.notes.ifBlank { null },
            "업데이트",
        )
        is UpdateState.Downloading -> Triple("${s.release.versionName} 받는 중", null, null)
        is UpdateState.Installing -> Triple("설치를 시작했어요", "확인 창이 뜨면 '업데이트'를 눌러 주세요.", null)
        is UpdateState.NeedsPermission -> Triple(
            "설치 권한이 필요해요",
            "열린 설정 화면에서 'Moonlet 앱 설치 허용'을 켠 뒤 다시 눌러 주세요.",
            "다시 시도",
        )
        is UpdateState.Failed -> Triple("업데이트하지 못했어요", s.message, "다시 시도")
    }

    MoonletCard(Modifier.fillMaxWidth().padding(horizontal = Space.LG, vertical = Space.SM), CardVariant.TINTED) {
        Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
            // 글은 버튼을 뺀 너비 안에서만 줄바꿈하고 버튼과 띄운다(LEADER-577)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.MD)) {
                Column(Modifier.weight(1f).onGloballyPositioned { onPlaced?.invoke(BannerTextTag, it) }) {
                    Text(title.keepWords(), style = MaterialTheme.typography.titleSmall, color = MoonletTheme.colors.onAccentSoft)
                    detail?.let { Text(it.keepWords(), style = MaterialTheme.typography.bodySmall, color = MoonletTheme.colors.text) }
                }
                action?.let {
                    MoonletButton(it, onClick = onAction, modifier = Modifier.onGloballyPositioned { c -> onPlaced?.invoke(BannerActionTag, c) })
                }
            }
            (state as? UpdateState.Downloading)?.let {
                LinearProgressIndicator(progress = { it.progress }, modifier = Modifier.fillMaxWidth())
            }
        }
    }
}
