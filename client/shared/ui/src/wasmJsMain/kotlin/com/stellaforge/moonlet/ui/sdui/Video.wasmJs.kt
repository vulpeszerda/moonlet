package com.stellaforge.moonlet.ui.sdui

/** 웹은 아직 앱 안 재생기가 없다 — video는 fallback(포스터 → 새 탭). */
internal actual val platformVideoPlayer: VideoPlayer? = null

/** 파일 메뉴도 재생 대신 [받아서 열기]만(LEADER-1361 6번). */
internal actual val fileVideoPlayer: VideoPlayer? = null
