package com.stellaforge.moonlet.ui.common

import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

/**
 * 화면 전체를 덮는 창(소설·서재 읽기, 만화, 사진 크게 보기, 폴더 고르기). Android에서 시스템 바 자리까지 이 창이 그린다 —
 * 그냥 [Dialog]는 그 자리를 비워 어둡게 깔린 뒤 화면이 회색 띠로 비친다(issue #1202).
 * 안에 그리는 화면은 바탕을 끝까지 칠하고, 글·버튼은 [systemBarInsets]만큼 들이고, [SystemBarColors]로 두 자리에 칠한 색을 알린다.
 */
@Composable
internal fun FullScreenDialog(onDismissRequest: () -> Unit, dismissOnBackPress: Boolean = true, content: @Composable () -> Unit) =
    Dialog(onDismissRequest, fullScreenDialogProperties(dismissOnBackPress), content)

internal expect fun fullScreenDialogProperties(dismissOnBackPress: Boolean): DialogProperties

/**
 * [FullScreenDialog] 안에서 글·그림·버튼이 피할 자리(시스템 바·카메라 구멍). [appSafeInsets]와 달리 키보드는 넣지 않는다 —
 * 찾기 칸을 열 때마다 읽는 쪽이 다시 나뉘어 읽던 자리가 밀린다. 데스크톱·웹은 0.
 */
internal val systemBarInsets: WindowInsets
    @Composable get() = WindowInsets.systemBars.union(WindowInsets.displayCutout)

/**
 * 시스템 바 아이콘(시계·배터리·제스처 막대) 색을 그 자리에 실제로 칠한 색([top] 위 · [bottom] 아래)에 맞춘다. [FullScreenDialog] 안에서 부른다.
 * 그 창에만 듣는다 — 창을 닫으면 앱 테마 것으로 돌아온다. Android 말고는 아무것도 하지 않는다.
 */
@Composable
internal expect fun SystemBarColors(top: Color, bottom: Color)
