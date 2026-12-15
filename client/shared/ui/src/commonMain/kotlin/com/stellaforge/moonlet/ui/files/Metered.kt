package com.stellaforge.moonlet.ui.files

import androidx.compose.runtime.Composable

/**
 * 지금 데이터 요금이 드는 연결인가(휴대폰 모바일 데이터) — 큰 동영상 재생 전에 한 번 묻는다(LEADER-1361 6번).
 * 모르면 true(묻는 쪽). 컴퓨터·웹은 false.
 */
@Composable
internal expect fun rememberMeteredCheck(): () -> Boolean
