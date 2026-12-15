package com.stellaforge.moonlet.core.files

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/*
 * 파일 탐색기(`files`, 설계 AR-51) — 서버 `/api/files/…`의 모양. 맥미니(`target = "server"`)와 데스크톱 기기(기기 id)가 같은 모양이다.
 * 실패는 [com.stellaforge.moonlet.core.network.ApiException]의 code(error)·message(detail 한국어 한 줄) — 화면은 message를 그대로 쓴다.
 */

const val SERVER_TARGET = "server"

/** 이 기기(서버를 거치지 않고 이 앱이 바로 읽는 파일, UX-304 3절). 서버 대상 id(기기 id·"server")와 겹치지 않는다. */
const val LOCAL_TARGET = "local"

/**
 * 이 기기 파일을 읽는 데 필요한 허용(Android "모든 파일 접근"). 허용이 필요 없는 플랫폼(데스크톱)은 null.
 * [request]는 설정 화면을 연다 — 돌아온 뒤 [granted]를 다시 본다.
 */
interface LocalFileAccess {
    val granted: Boolean
    fun request()
}

/** 열린 주간 정리안(LEADER-1362 3번, `GET /api/files/tidy`) — 파일 첫 화면 맨 위 줄 "이번 주 정리안 [count]건". */
@Serializable
data class TidyBrief(val id: Int, val count: Int = 0, val summary: String = "")

@Serializable
internal data class TidyResponse(val tidy: TidyBrief? = null)

/**
 * 파일을 볼 수 있는 곳 하나(맥미니·데스크톱 기기). 준비 안 됐으면 [reason](offline·disabled·needs_update·unsupported)과 [detail].
 * [name]은 서버가 고른 보일 이름(별칭 [alias] → 기기가 알린 [host] → `기기 <앞 8자>`). [lastSeen]은 마지막 연결 ISO 시각(LEADER-1361 1번).
 */
@Serializable
data class FileTarget(
    val id: String,
    val name: String,
    val kind: String,
    val os: String? = null,
    val online: Boolean = false,
    val ready: Boolean = false,
    val reason: String? = null,
    val detail: String? = null,
    val alias: String? = null,
    val host: String? = null,
    @SerialName("last_seen") val lastSeen: String? = null,
    /** 꺼져 있고 맥미니가 네트워크로 깨울 수 있는 데스크톱(LEADER-1361 2번) — 카드·시트에 [켜기]. */
    val wakeable: Boolean = false,
)

@Serializable
internal data class TargetNameBody(val name: String)

/** 즐겨찾기 폴더 하나(LEADER-1361 5번). 집주인 계정 하나 기준 — 휴대폰·PC 어디서 열어도 같다. */
@Serializable
data class FileFavorite(val target: String, val path: String, @SerialName("added_at") val addedAt: String? = null)

/** 파일 메뉴에서 최근 연(미리보기·뷰어·받기) 파일 하나. [openedAt]은 ISO 시각. */
@Serializable
data class FileRecent(val target: String, val path: String, val name: String, @SerialName("opened_at") val openedAt: String? = null)

/** `GET /api/files/home` — 즐겨찾기(넣은 순서)와 최근 연 파일(최근 것부터 20개). */
@Serializable
data class FilesHome(val favorites: List<FileFavorite> = emptyList(), val recent: List<FileRecent> = emptyList())

@Serializable
internal data class FavoriteBody(val target: String, val path: String)

@Serializable
internal data class RecentBody(val target: String, val path: String, val name: String)

@Serializable
data class FileLink(val target: String = "", val kind: String = "other")

/** 목록·정보의 항목 하나. [mtime]은 밀리초. 링크는 [kind] = "link" + [link]. */
@Serializable
data class FileEntry(
    val name: String,
    val path: String,
    val kind: String,
    val size: Long = 0,
    val mtime: Long = 0,
    val hidden: Boolean = false,
    val mime: String? = null,
    val link: FileLink? = null,
    val readable: Boolean = true,
    val writable: Boolean = true,
    /** 찾기 결과에서만: "name"(이름에 듦) | "content"(글 내용으로만 맞음). */
    val match: String? = null,
    /** 저장 공간 분석 결과에서만: 마지막으로 연 때(밀리초). 기기가 모르면 null — 화면은 바꾼 때를 쓴다. */
    val atime: Long? = null,
    /** 이름 바꾸기·새 폴더 결과에서만: 그 일의 기록 줄 — [되돌리기]가 `POST /api/files/undo`로 넘긴다(LEADER-1361 9번). 옛 서버는 null. */
    @SerialName("log_id") val logId: Long? = null,
) {
    /** 들어갈 수 있는 것(폴더, 폴더를 가리키는 링크). */
    val isDir: Boolean get() = kind == "dir" || (kind == "link" && link?.kind == "dir")
}

/** `search?q=` — 한 기기에서 찾은 것(50개·10초까지). [truncated] 50개를 넘음 · [timedOut] 시간 안에 다 못 봄. */
@Serializable
data class FileSearch(
    val entries: List<FileEntry> = emptyList(),
    val truncated: Boolean = false,
    @SerialName("timed_out") val timedOut: Boolean = false,
)

/** 기기 시트의 사용량 막대(`GET …/usage`, 파일 메뉴 개선 10번) — 바이트. */
@Serializable
data class FileUsage(val total: Long, val used: Long, val free: Long)

/** 중복 파일 한 묶음 — [files]는 오래된 것부터(맨 앞이 "원본으로 보임"). [save] = size × (개수-1). */
@Serializable
data class DupGroup(val size: Long, val save: Long, val files: List<FileEntry> = emptyList())

/** `POST …/scan`(큰 파일 50개 [entries] 또는 중복 묶음 [groups]). [partial]이면 1분 한도로 다 못 훑음. */
@Serializable
data class FileScan(
    val path: String = "",
    val entries: List<FileEntry> = emptyList(),
    val groups: List<DupGroup> = emptyList(),
    val partial: Boolean = false,
)

@Serializable
internal data class ScanBody(val kind: String, val path: String? = null)

@Serializable
data class FileRoot(val name: String, val path: String)

/** `list?path=`(빈 값) — 시작 정보. [sep]로 경로를 자른다(맥 `/`, Windows `\`). */
/** [stale]이면 기기가 꺼져 있어 서버가 기억한 것([seenAt] ISO 시각에 본 것, LEADER-1361 2번). */
@Serializable
data class FileRoots(
    val home: String,
    val roots: List<FileRoot> = emptyList(),
    val sep: String = "/",
    val os: String? = null,
    val stale: Boolean = false,
    @SerialName("seen_at") val seenAt: String? = null,
)

/** [stale]이면 기기가 꺼져 있어 서버가 기억한 "마지막으로 본 목록"([seenAt] ISO 시각, LEADER-1361 2번). */
@Serializable
data class FileList(
    val path: String,
    val parent: String? = null,
    val entries: List<FileEntry> = emptyList(),
    val total: Int = 0,
    val truncated: Boolean = false,
    val stale: Boolean = false,
    @SerialName("seen_at") val seenAt: String? = null,
)

@Serializable
data class FileText(val text: String = "", val bytes: Long = 0, val truncated: Boolean = false, val encoding: String = "utf-8")

/** `preview?kind=pages` — PDF 쪽 수(LEADER-1361 6번). */
@Serializable
data class FilePages(val pages: Int = 0)

@Serializable
data class TrashFailure(val path: String = "", val code: String = "failed", val message: String = "")

/** 휴지통으로 보낸 것 하나 — 원래 경로와 휴지통 안 경로(못 알면 null). */
@Serializable
data class TrashedItem(val path: String, @SerialName("trash_path") val trashPath: String? = null)

/** [logId]는 [되돌리기]가 서버에 넘길 기록 줄(이 기기·옛 서버는 null). [items]는 이 기기 [되돌리기]가 쓴다. */
@Serializable
data class TrashResult(
    val done: List<String> = emptyList(),
    val failed: List<TrashFailure> = emptyList(),
    val items: List<TrashedItem> = emptyList(),
    @SerialName("log_id") val logId: Long? = null,
)

/**
 * 휴지통 목록 한 줄(LEADER-1361 9번) — Moonlet에서 지운 것만, 30일까지. [by] "nova"면 노바가 지움.
 * [restorable]이 false면 휴지통 안 자리를 몰라(옛 데스크톱 앱) 되살릴 수 없다. [trashedAt]은 ISO 시각.
 */
@Serializable
data class TrashEntry(
    val id: Long,
    val target: String = "",
    val name: String,
    @SerialName("orig_path") val origPath: String,
    val by: String = "owner",
    @SerialName("trashed_at") val trashedAt: String? = null,
    val restorable: Boolean = true,
    /** 이 기기 휴지통에서만 — 휴지통 안 경로(서버 줄은 서버가 안다). */
    @SerialName("trash_path") val trashPath: String? = null,
)

@Serializable
internal data class TrashList(val items: List<TrashEntry> = emptyList())

@Serializable
internal data class TrashCounts(val counts: Map<String, Int> = emptyMap())

@Serializable
internal data class RestoreResult(val path: String? = null)

@Serializable
internal data class UndoBody(@SerialName("log_id") val logId: Long)

/** [되돌리기] 결과 — [already]면 이미 되돌린 것. */
@Serializable
data class UndoResult(val done: Int = 0, val failed: List<TrashFailure> = emptyList(), val already: Boolean = false)

/** 노바가 마지막으로 파일을 바꾼 묶음(15분 안). 폴더 화면이 "노바가 [count]개를 바꿨어요" + [되돌리기]. */
@Serializable
data class NovaChange(@SerialName("log_id") val logId: Long, val count: Int = 1, val at: String? = null, val undone: Boolean = false)

@Serializable
internal data class NovaChangeBox(val last: NovaChange? = null)

/** 전송 하나. [state]: receiving → (받기) ready · (맥미니 올리기) done · (기기 올리기) delivering → done. 실패면 failed·canceled. */
@Serializable
data class Xfer(
    val id: String,
    val target: String = "",
    val dir: String = "down",
    val path: String = "",
    val name: String = "",
    val size: Long = 0,
    val state: String = "receiving",
    val received: Long = 0,
    val delivered: Long = 0,
    val url: String? = null,
    /** 앱 안 재생 링크(받기, 서명 6~7시간·Range) — 기기 조각이 아직 오는 중이어도 온 데까지 재생된다(LEADER-1361 6번). */
    val stream: String? = null,
    val error: String? = null,
    val detail: String? = null,
    /** 보내기(dir = "copy")만: 받는 대상과 받는 쪽 경로(끝나면 실제로 쓴 경로). */
    @SerialName("to_target") val toTarget: String? = null,
    val to: String? = null,
) {
    val ended: Boolean get() = state in setOf("done", "failed", "canceled")
}

/** 기기끼리 보내기(`POST /api/files/copy`, LEADER-1361 7번) — 원본은 그대로 두는 복사. */
@Serializable
internal data class CopyBody(
    @SerialName("from_target") val fromTarget: String,
    val path: String,
    @SerialName("to_target") val toTarget: String,
    val dir: String,
    @SerialName("on_conflict") val onConflict: String = "fail",
)

@Serializable
internal data class XferBox(val xfer: Xfer, val chunk: Int? = null)

@Serializable
internal data class Received(val received: Long = 0, val state: String? = null)

@Serializable
internal data class PathBody(val path: String)

@Serializable
internal data class RenameBody(val path: String, val name: String)

@Serializable
internal data class TrashBody(val paths: List<String>)

@Serializable
internal data class UploadBody(
    val dir: String,
    val name: String,
    val size: Long,
    @SerialName("on_conflict") val onConflict: String = "fail",
)

@Serializable
internal data class FinishError(val code: String, val message: String)

@Serializable
internal data class FinishBody(val ok: Boolean, val error: FinishError? = null, val path: String? = null)

/** 서버 조각 크기(8MB). 업로드 시작 응답의 chunk가 기준이다. */
const val FILE_CHUNK = 8 * 1024 * 1024
