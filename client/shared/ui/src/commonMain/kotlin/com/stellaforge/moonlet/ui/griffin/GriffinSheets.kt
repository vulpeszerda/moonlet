package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ComposerTool
import com.stellaforge.moonlet.core.griffin.GriffinDo
import com.stellaforge.moonlet.core.griffin.SheetItem
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.LocalListRowSide
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletSwitch
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 대화 화면 위에 뜨는 바텀시트(SDUI 명령 sheet로 띄우던 것들 — LEADER-470·472, DV-608). */
internal sealed interface GriffinSheet {
    /** [⋮] 세션 메뉴: 제목 바꾸기 · 대화 링크 복사 · 보관하기/다시 시작(LEADER-506), 그 아래 알파 모드 스위치(LEADER-743). */
    data object Menu : GriffinSheet
    /** 모델 칩 → 모델 고르기. */
    data class Model(val tool: ComposerTool) : GriffinSheet
    /** 모델 시트의 [노력] → 노력 고르기(지금 모델이 받는 단계만). */
    data class Effort(val tool: ComposerTool) : GriffinSheet
    /** 브랜치 칩 → 지금 어디서 · 새 worktree · 다른 브랜치로 · strict. */
    data class Branch(val tool: ComposerTool) : GriffinSheet
    /** 브랜치 시트의 [다른 브랜치로 전환] → 로컬 브랜치 목록. */
    data class Branches(val tool: ComposerTool) : GriffinSheet
}

/** 시트 안 목록 카드(여백 없는 카드에 줄들 — 디자인 시스템: 바텀시트는 카드에 목록을 담는다). */
@Composable
internal fun SheetCard(content: @Composable () -> Unit) {
    MoonletCard(Modifier.fillMaxWidth()) {
        CompositionLocalProvider(LocalListRowSide provides Inset.PAGE) { Column { content() } }
    }
}

@Composable
private fun Check() = Icon(MoonletIcons.Check, contentDescription = "지금", tint = MoonletTheme.colors.accent)

@Composable
private fun More() = Icon(MoonletIcons.ChevronRight, contentDescription = null, tint = MoonletTheme.colors.textMuted)

/** 아이콘 줄(SDUI icon_item과 같은 모양): 앞 아이콘 · 제목 · 부제 · 누를 수 있으면 [more]의 › . */
@Composable
internal fun SheetRow(item: SheetItem, onClick: ((GriffinDo) -> Unit)?, more: Boolean = false) {
    val icon = MoonletIcons.named(item.icon)
    ListRow(
        item.title,
        supporting = item.note,
        leading = icon?.let { { Icon(it, contentDescription = null, tint = MoonletTheme.colors.text) } },
        trailing = if (more) ({ More() }) else null,
        onClick = item.action?.let { a -> onClick?.let { { it(a) } } },
        modifier = Modifier.testTag("sheet-row"),
    )
}

/** 서버 동작 하나(이름 · 인자) — 대화 화면은 세션 op, 새 세션 화면은 SDUI 액션. */
internal typealias SheetOp = (String, JsonObject) -> Unit

/**
 * 열린 시트 하나를 띄운다. [act]: 시트 줄의 할 일(시트를 닫고 실행 — 확인이 필요하면 화면이 묻는다). [open]: 다른 시트로 바꾼다.
 * [op]: 모델·노력을 고르면 부를 동작(이름은 칩이 정한다 — [ComposerTool.op], 없으면 options).
 */
@Composable
internal fun GriffinSheetHost(
    sheet: GriffinSheet,
    title: String,
    menu: List<SheetItem>,
    op: SheetOp,
    open: (GriffinSheet?) -> Unit,
    act: (GriffinDo) -> Unit,
) {
    val close = { open(null) }
    val run: (GriffinDo) -> Unit = { close(); act(it) }
    BottomSheet(close) {
        when (sheet) {
            GriffinSheet.Menu -> SessionMenuSheet(title, menu, run, close)
            is GriffinSheet.Model -> SheetFrame("모델 선택", close) { ModelSheet(sheet.tool, op, open, close) }
            is GriffinSheet.Effort -> SheetFrame("노력(생각 깊이)", close) { EffortSheet(sheet.tool, op, close) }
            is GriffinSheet.Branch -> SheetFrame("브랜치", close) { BranchSheet(sheet.tool, open, run) }
            is GriffinSheet.Branches -> SheetFrame("다른 브랜치로 전환", close) { BranchesSheet(sheet.tool, run) }
        }
    }
}

/** [⋮] 세션 메뉴 시트: 서버가 준 세션 동작 카드, 그 아래 알파 모드 카드([LocalGriffinAlpha]가 있을 때). */
@Composable
internal fun SessionMenuSheet(title: String, menu: List<SheetItem>, run: (GriffinDo) -> Unit, close: () -> Unit) =
    SheetFrame(title, close) {
        SheetCard { menu.forEach { SheetRow(it, run) } }
        LocalGriffinAlpha.current?.let { AlphaModeCard(it) }
    }

/**
 * 알파 모드 스위치(LEADER-743·744). 자주 쓰지 않는 기기 설정이라 세션 동작과 나눠 서버 메뉴 아래 따로 둔다.
 * 줄 어디를 눌러도 바뀌고 바로 저장한다. 시트는 닫지 않는다 — 스위치가 바뀌는 게 보이게.
 */
@Composable
internal fun AlphaModeCard(alpha: GriffinAlpha) = SheetCard {
    ListRow("알파 모드", supporting = "새 기능을 먼저 써 봐요. 지금은 켜도 화면이 같아요.",
        trailing = { MoonletSwitch(alpha.on, onCheckedChange = alpha.set) },
        onClick = { alpha.set(!alpha.on) }, modifier = Modifier.testTag("griffin-alpha"))
}

/**
 * 모델 바텀시트(LEADER-470 #3, SDUI model_sheet와 같은 줄): 모델마다 이름 + 한 줄 설명, 지금 모델에 체크, 아래 [노력] 줄(지금 모델이 단계를 받으면).
 * 모델을 바꿀 때 지금 노력을 그 모델이 받지 않으면 노력을 기본으로 함께 돌린다. CLI가 정한 모델(fixed)은 누를 수 없고,
 * 노력을 고를 수 없는 에이전트는 무엇으로 도는지만 보인다(effortLocked).
 */
@Composable
private fun ModelSheet(tool: ComposerTool, op: SheetOp, open: (GriffinSheet?) -> Unit, close: () -> Unit) {
    val c = MoonletTheme.colors
    val current = tool.choices.firstOrNull { it.id == tool.model }
    SheetCard {
        tool.choices.forEach { m ->
            ListRow(m.name, supporting = m.note, trailing = if (m.id == tool.model) ({ Check() }) else null, onClick = if (m.fixed) null else ({
                close()
                op(tool.op ?: "options", buildJsonObject {
                    put("model", JsonPrimitive(m.id))
                    if (tool.effort !in m.efforts) put("effort", JsonPrimitive(""))
                })
            }), modifier = Modifier.testTag("model-${m.id.ifEmpty { "default" }}"))
        }
    }
    if ((current?.efforts?.size ?: 0) > 1) SheetCard {
        ListRow("노력", trailing = {
            Row(horizontalArrangement = Arrangement.spacedBy(Space.XS), verticalAlignment = Alignment.CenterVertically) {
                Text(tool.effortShown ?: tool.efforts[tool.effort] ?: tool.effort, style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
                More()
            }
        }, onClick = { open(GriffinSheet.Effort(tool)) })
    } else tool.effortLocked?.let { shown ->
        SheetCard {
            ListRow("노력", supporting = "이 에이전트에서는 못 바꿔요",
                trailing = { Text(shown, style = MaterialTheme.typography.bodyMedium, color = c.textMuted) })
        }
    }
    tool.note?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = c.textMuted) }
}

@Composable
private fun EffortSheet(tool: ComposerTool, op: SheetOp, close: () -> Unit) {
    val current = tool.choices.firstOrNull { it.id == tool.model } ?: return
    SheetCard {
        current.efforts.forEach { e ->
            ListRow(e.ifEmpty { "기본" }, supporting = if (e.isEmpty()) tool.effortBase ?: "모델마다 정해진 기본값" else tool.efforts[e] ?: e,
                trailing = if (e == tool.effort) ({ Check() }) else null,
                onClick = { close(); op(tool.op ?: "options", buildJsonObject { put("effort", JsonPrimitive(e)) }) })
        }
    }
}

/** 브랜치 바텀시트(SDUI branch_sheet와 같은 줄): 지금 어디서 · 새 worktree · 다른 브랜치로 전환 · 항상 worktree(strict). */
@Composable
private fun BranchSheet(tool: ComposerTool, open: (GriffinSheet?) -> Unit, run: (GriffinDo) -> Unit) {
    val c = MoonletTheme.colors
    Text(tool.now, style = MaterialTheme.typography.bodyMedium)
    SheetCard {
        tool.worktree?.let { SheetRow(it.copy(icon = it.icon.ifEmpty { if (it.action != null) "add" else "account_tree" }), run) }
        ListRow("다른 브랜치로 전환", supporting = tool.blocked ?: "로컬 브랜치에서 골라요",
            leading = { Icon(MoonletIcons.Tree, contentDescription = null, tint = c.text) }, trailing = { More() },
            onClick = { open(GriffinSheet.Branches(tool)) })
    }
    tool.strict?.let { s ->
        SheetCard {
            ListRow("항상 worktree에서 작업(strict)",
                supporting = "켜면 첫 쓰기 때 자동으로 새 worktree로 옮기고, 기본 브랜치로 바로 전환하지 않아요 · 이 레포의 git config ikran.policy",
                trailing = { Text(if (s.on) "켜짐" else "꺼짐", style = MaterialTheme.typography.labelLarge, color = if (s.on) c.accent else c.textMuted) },
                onClick = s.action?.let { a -> { run(a) } })
        }
    }
}

@Composable
private fun BranchesSheet(tool: ComposerTool, run: (GriffinDo) -> Unit) {
    val c = MoonletTheme.colors
    tool.blocked?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = c.textMuted) }
    SheetCard {
        tool.branches.forEach { b ->
            ListRow(b.name, supporting = b.note, trailing = if (b.current) ({ Check() }) else null,
                onClick = b.action?.let { a -> { run(a) } })
        }
    }
    Text("로컬 브랜치만, 최근 커밋 순이에요.", style = MaterialTheme.typography.labelSmall, color = c.textMuted)
}

/** 입력창 [+] 시트 아래 목록(작업 위치 · 시스템 프롬프트 · 엔진). 누를 수 있는 줄은 › . */
@Composable
internal fun PlusMenu(items: List<SheetItem>, run: (GriffinDo) -> Unit) {
    if (items.isEmpty()) return
    SheetCard { items.forEach { SheetRow(it, run, more = it.action != null) } }
}
