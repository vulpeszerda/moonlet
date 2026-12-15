package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import com.stellaforge.moonlet.core.files.TidyBrief
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.NOVA_AUTO_PARAM
import com.stellaforge.moonlet.ui.components.NovaMark
import com.stellaforge.moonlet.ui.components.novaParams
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme

/*
 * 파일 노바 주간 정리안(집주인 지시 LEADER-1362 3번, 명세 UX-435 · 결정 LEADER-1372 — 알림 + 첫 화면 줄).
 * 서버(files_tidy.py)가 매주(기본 일요일 10시) 다운로드·데스크톱 정리안을 만들면 파일 첫 화면 맨 위에 "이번 주 정리안 N건" 한 줄이 보인다.
 * 누르면(알림을 눌러도) 파일 노바 새 대화가 열리고 앱이 "이번 주 정리안 보여 줘"를 대신 보낸다 — 숨은 꼬리표(ctx)로 정리안 id를 넘긴다.
 * 실행은 노바가 보인 계획을 집주인이 직접 확인("이대로 해")한 뒤에만(엔진이 앱이 보낸 말을 확인 말로 치지 않는다).
 */

/** 앱이 대신 보내는 첫 말(서버 files_tidy.AUTO_TEXT와 같다). */
internal const val TIDY_AUTO_TEXT = "이번 주 정리안 보여 줘"

/** 정리안 [id]의 파일 노바 새 대화 params — 서버 알림 링크(files_tidy.link_params)와 같은 꼴. */
internal fun tidyNovaParams(id: Int): Map<String, String> = novaParams(FILES_NOVA, "정리안 id: $id") + (NOVA_AUTO_PARAM to TIDY_AUTO_TEXT)

/** 첫 화면 줄 글. */
internal fun tidyRowText(t: TidyBrief) = "이번 주 정리안 ${t.count}건"

/** 파일 첫 화면 맨 위 한 줄(열린 정리안이 있을 때만) — 기존 ListGroup 줄 그대로, 앞은 노바 문양, 뒤는 ›. */
@Composable
internal fun TidyRow(t: TidyBrief, onOpen: () -> Unit) {
    MoonletCard(Modifier.fillMaxWidth().testTag("files-tidy"), variant = CardVariant.ELEVATED) {
        ListGroup(listOf(@Composable {
            ListRow(tidyRowText(t), leading = { NovaMark() },
                trailing = { Icon(MoonletIcons.ChevronRight, contentDescription = null, tint = MoonletTheme.colors.textMuted) },
                modifier = Modifier.testTag("files-tidy-row"), onClick = onOpen)
        }))
    }
}
