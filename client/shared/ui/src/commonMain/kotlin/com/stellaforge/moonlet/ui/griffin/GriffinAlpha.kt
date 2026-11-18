package com.stellaforge.moonlet.ui.griffin

import androidx.compose.runtime.compositionLocalOf

/** 그리핀 알파 모드(기기 설정, LEADER-743·744): [on]이면 실험 기능을 얹는다. [set]은 대화 [⋮]의 스위치가 부른다. */
internal class GriffinAlpha(val on: Boolean, val set: (Boolean) -> Unit)

/**
 * 그리핀 네이티브 화면에 내려주는 알파 모드(그리핀 메뉴 스택이 넣는다). 실험 기능은 `if (LocalGriffinAlpha.current?.on == true)`로 얹는다.
 * 지금(알파 == 리얼, LEADER-744)은 이 값을 읽는 곳이 스위치 줄 하나뿐이다. null이면(스택 밖·시험) 스위치도 없다.
 * 알파 모드는 그리핀 메뉴 스택 것이라 공통 대화 부품(ui/chat)이 아니라 여기 둔다(LEADER-936).
 */
internal val LocalGriffinAlpha = compositionLocalOf<GriffinAlpha?> { null }
