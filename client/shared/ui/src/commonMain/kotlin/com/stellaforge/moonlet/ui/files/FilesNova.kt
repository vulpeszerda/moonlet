package com.stellaforge.moonlet.ui.files

import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.ui.reader.KIND_COMIC
import com.stellaforge.moonlet.ui.reader.ReadingRecord

/*
 * 파일·서재 노바(집주인 지시 LEADER-1293, 화면 UX-397): 앱 바 [노바]가 여는 노바 새 대화의 대상과 '보던 화면' 글.
 * 두 메뉴는 앱 화면이라 서버가 화면을 모른다 — 노바를 연 때 보던 것(기기 목록 · 폴더 항목 · 파일 정보 · 이어 읽기 · 읽는 위치)을
 * 앱이 글로 만들어 새 대화 params `ctx`에 싣고, 첫 메시지를 보낼 때 함께 간다(서버 nova.start → 엔진 context, 대화 줄에는 안 보임).
 * 대상 꼴(서버 nova_packs.parse_place와 같다): `files` · `files:dir|file:<기기>:<경로>` · `library` · `library:dir|book:<기기>:<경로>`.
 * 읽는 위치는 대상에 넣지 않는다 — 쪽을 넘길 때마다 대화가 갈라지지 않게(책마다·폴더마다 대화가 따로 쌓인다).
 */

internal const val FILES_NOVA = "files"
internal const val LIBRARY_NOVA = "library"

/** 폴더 항목은 앞에서 이만큼까지(넘으면 "N개 더"). 글은 이만큼까지(기사 토론 본문 한도와 같다). */
internal const val NOVA_ENTRIES = 200
internal const val NOVA_TEXT = 6000

/** 노바 대상: [menu]의 [kind](dir·file·book) — 기기 [target]의 [path]. */
internal fun novaPlace(menu: String, kind: String, target: String, path: String) = "$menu:$kind:$target:$path"

/** 파일 첫 화면: 기기 목록(이름 · OS · 연결 상태 — 카드에 보이는 것과 같은 글). */
internal fun filesHomeNova(cards: List<TargetCard>, nowMillis: Long? = null): String = buildString {
    appendLine("화면: 파일 첫 화면(기기 목록)")
    cards.forEach { c ->
        val t = c.target
        val state = if (t.ready) "열 수 있음" else reasonPill(t.reason)
        // 꺼진 기기는 마지막 연결 시각도(LEADER-1361 1번)
        val seen = if (t.online) null
            else (if (nowMillis != null) lastSeenLabel(t.lastSeen, nowMillis) else lastSeenLabel(t.lastSeen))?.let { "마지막 연결 $it" }
        appendLine("- " + listOfNotNull(t.name, osLabel(t.os), state, seen, c.places.takeIf { it.isNotEmpty() }?.joinToString(", ", "위치: ") { it.name }).joinToString(" · "))
    }
}.trimEnd()

/** 폴더: 기기 · 경로 · 항목(이름 · 폴더/파일 · 크기 · 바뀐 날, 앞에서 [NOVA_ENTRIES]개 + "N개 더"). 서재 폴더([reading])는 읽을거리 이름만. */
internal fun dirNova(targetName: String, path: String, entries: List<FileEntry>, total: Int, reading: Boolean): String = buildString {
    appendLine(if (reading) "화면: 서재 폴더(읽을 것만 보기)" else "화면: 파일 폴더")
    appendLine("기기: $targetName")
    appendLine("경로: $path")
    val all = maxOf(total, entries.size)
    appendLine("항목 ${entries.size}개" + if (all > entries.size && !reading) "(폴더 전체 ${all}개)" else "")
    entries.take(NOVA_ENTRIES).forEach { e ->
        appendLine("- " + if (reading) displayName(e.name) + if (e.isDir) "/" else ""
        else listOfNotNull(displayName(e.name), if (e.isDir) "폴더" else "파일", if (e.isDir) null else sizeText(e.size),
            e.mtime.takeIf { it > 0 }?.let(::stampText)).joinToString(" · "))
    }
    if (entries.size > NOVA_ENTRIES) appendLine("…${entries.size - NOVA_ENTRIES}개 더")
}.trimEnd()

/** 여러 개 고른 상태의 [⋮] "노바에게 묻기"(LEADER-1360, UX-433 ③): '보던 화면' 맨 앞에 고른 파일 경로(앞에서 [NOVA_ENTRIES]개 + "N개 더"). */
internal fun chosenNova(paths: List<String>, dir: String): String = buildString {
    append("고른 파일: ")
    append(paths.take(NOVA_ENTRIES).joinToString(", "))
    if (paths.size > NOVA_ENTRIES) append(" …${paths.size - NOVA_ENTRIES}개 더")
    appendLine()
    append(dir)
}

/** 파일 보기: 기기 · 경로 · 이름 · 크기 · 바뀐 날 · 글 파일이면 앞부분([NOVA_TEXT]자까지). */
internal fun fileNova(targetName: String, path: String, entry: FileEntry?, text: String?): String = buildString {
    appendLine("화면: 파일 보기")
    appendLine("기기: $targetName")
    appendLine("경로: $path")
    entry?.let { e ->
        appendLine("이름: ${displayName(e.name)}")
        appendLine("크기: ${sizeText(e.size)}")
        if (e.mtime > 0) appendLine("바뀐 날: ${stampText(e.mtime)}")
    }
    if (!text.isNullOrEmpty()) {
        appendLine()
        appendLine(if (text.length > NOVA_TEXT) "글 앞부분(${NOVA_TEXT}자까지):" else "글:")
        append(text.take(NOVA_TEXT))
    }
}.trimEnd()

/** 서재 첫 화면: 이어 읽기 목록(책 이름 · 종류 · 읽은 %). */
internal fun libraryHomeNova(records: List<ReadingRecord>): String = buildString {
    appendLine("화면: 서재 첫 화면(이어 읽기)")
    if (records.isEmpty()) appendLine("(읽던 책이 없어요)")
    records.take(NOVA_ENTRIES).forEach { r ->
        appendLine("- " + listOf(displayName(r.name), if (r.kind == KIND_COMIC) "만화" else "글", if (r.done) "다 읽음" else "${r.percent}%",
            r.sourceName).filter { it.isNotEmpty() }.joinToString(" · "))
    }
}.trimEnd()
