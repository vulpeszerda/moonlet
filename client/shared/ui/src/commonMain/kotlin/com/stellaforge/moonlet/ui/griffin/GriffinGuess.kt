package com.stellaforge.moonlet.ui.griffin

import com.stellaforge.moonlet.core.griffin.ComposerTool
import com.stellaforge.moonlet.core.griffin.GriffinView
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 대화 화면 동작을 누르자마자 바꿀 것(DV-1080 — LEADER-799 4단계). 서버가 동작 뒤 줄 상태와 같은 모습만 먼저 그린다 —
 * 새 글·새 모양은 만들지 않는다. 결과를 미리 알 수 없는 동작(새 worktree·작업 멈추기·지금 보내기 등)은 null(응답의 상태를 기다린다).
 * 받은 대화([GriffinView])에 얹는 함수라, 받기가 와도 다시 얹을 수 있다.
 *
 * - stop: [중지]가 사라진다(서버: 턴이 멈추면 stoppable·composer.stop이 꺼진다).
 * - answer·dismiss: 그 질문이 빠진다 — 답하기 입력창이 보통 입력창으로 돌아간다. 직접 쓴 답이 비면 서버가 거절하니 바꾸지 않는다.
 * - cancel_waiting: 그 대기 글이 대기열에서 빠진다(글은 응답이 오면 입력창으로).
 * - options: 모델 칩 글·체크가 고른 모델·노력으로([ComposerTool.picked] — 새 세션 칩과 같은 글).
 * - git(switch): 브랜치 칩이 고른 브랜치로 · strict: 칩의 strict 표시와 시트 스위치가 바뀐다.
 */
internal fun guessOp(v: GriffinView, name: String, args: JsonObject): ((GriffinView) -> GriffinView)? {
    fun arg(k: String) = (args[k] as? JsonPrimitive)?.content
    return when (name) {
        "stop" -> { x -> x.copy(stoppable = false, composer = x.composer.copy(stop = false)) }
        "answer", "dismiss" -> {
            val ask = arg("ask")?.toIntOrNull() ?: return null
            if (name == "answer" && arg("free") != null && arg("text").isNullOrBlank()) return null
            ({ x -> x.copy(asks = x.asks.filter { it.id != ask }) })
        }
        "cancel_waiting" -> {
            val id = arg("id")?.toIntOrNull() ?: return null
            ({ x -> x.copy(waiting = x.waiting?.let { w -> w.copy(items = w.items.filter { it.id != id }).takeIf { it.items.isNotEmpty() } }) })
        }
        "options" -> {
            if (v.composer.tools.orEmpty().none { it.type == "model" && it.choices.isNotEmpty() }) return null
            val model = arg("model")
            val effort = arg("effort")
            ({ x -> x.withTool("model") { t -> if (t.choices.isEmpty()) t else t.picked(model ?: t.model, effort ?: t.effort) } })
        }
        "git" -> {
            if (arg("op") != "switch") return null
            val branch = arg("branch")?.takeIf { it.isNotEmpty() } ?: return null
            ({ x -> x.withTool("branch") { t -> t.switched(branch) } })
        }
        "strict" -> {
            val on = arg("on") == "1"
            ({ x -> x.withTool("branch") { t -> t.strictOn(on) } })
        }
        else -> null
    }
}

private fun GriffinView.withTool(type: String, change: (ComposerTool) -> ComposerTool): GriffinView {
    val tools = composer.tools ?: return this
    return copy(composer = composer.copy(tools = tools.map { if (it.type == type) change(it) else it }))
}

/** 서버 branch_chip_label과 같은 칩 글: 브랜치 이름(24자 넘으면 자름) + strict면 " · strict". */
internal fun branchChipLabel(branch: String, strict: Boolean): String {
    val name = if (branch.length > BRANCH_CHIP_MAX) branch.take(BRANCH_CHIP_MAX - 1) + "…" else branch
    return if (strict) "$name · strict" else name
}

/** 서버 BRANCH_CHIP_MAX(ui/screens/cc.py). */
private const val BRANCH_CHIP_MAX = 24

private fun ComposerTool.switched(branch: String): ComposerTool = copy(
    label = branchChipLabel(branch, strict?.on == true),
    branches = branches.map { it.copy(current = it.name == branch) },
)

private fun ComposerTool.strictOn(on: Boolean): ComposerTool {
    val s = strict ?: return this
    val current = branches.firstOrNull { it.current }?.name
    return copy(strict = s.copy(on = on), label = current?.let { branchChipLabel(it, on) } ?: label)
}
