package com.stellaforge.moonlet.ui.reader

// iOS는 빌드 환경이 없어 뺐다(LEADER-800) — 풀 수 있는 만큼 UTF-8로 둔다.
internal actual fun decodeCp949(bytes: ByteArray): String = bytes.decodeToString()
