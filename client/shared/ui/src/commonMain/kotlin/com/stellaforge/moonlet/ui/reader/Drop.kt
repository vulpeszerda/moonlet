package com.stellaforge.moonlet.ui.reader

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.ApiException

/*
 * 서재 홈 끌어다 놓기(UX-304 6절) — 데스크톱·웹. 놓으면: txt → 텍스트 뷰어, zip·cbz·그림 → 만화 뷰어(그림 여러 장이면 놓은 것들만, 이름 순),
 * 폴더 → 그 안 그림으로 만화 뷰어. 그 밖이면 스낵바.
 * - 데스크톱: 놓은 것은 이 PC 경로다 — 파일·폴더 하나면 "이 PC"([LOCAL_TARGET]) 책으로 열어 이어 읽기에 남는다.
 * - 웹: 브라우저 파일이라 다시 열 경로가 없다 — [DropShelf]로 읽고 이어 읽기에 남기지 않는다.
 */

/** 끌어다 놓은 것 하나. 데스크톱 [path] = 그 PC 경로, 웹 = "drop/…" 이름. 폴더면 [children] = 그 안 파일(펼친 한 줄, 웹만). */
internal class DropItem(
    val name: String,
    val path: String,
    val size: Long,
    val isDir: Boolean,
    val read: RandomRead? = null,
    val children: List<DropItem> = emptyList(),
)

/** 끌어다 놓기를 받는 곳. [keepsRecord] = 놓아 연 책을 이어 읽기에 남기나(데스크톱 true, 웹 false). */
internal class FileDrop(val keepsRecord: Boolean, val modifier: Modifier)

/** 이 플랫폼의 끌어다 놓기(데스크톱·웹). 못 받는 플랫폼(Android·iOS)은 null. [onHover] = 파일을 끌고 창 위에 있나. */
@Composable
internal expect fun rememberFileDrop(onHover: (Boolean) -> Unit, onDrop: (List<DropItem>) -> Unit): FileDrop?

/** 놓은 것 → 열 것. */
internal sealed interface DropPlan {
    /** txt·zip·cbz 하나 또는 폴더 하나. */
    class One(val item: DropItem, val kind: String) : DropPlan
    /** 놓은 그림들(이름 순). */
    class Images(val items: List<DropItem>) : DropPlan
}

/** 그림이 있으면 놓은 그림들만, 없으면 이름 순 첫 txt·zip·cbz·폴더. 열 것이 없으면 null. */
internal fun planDrop(items: List<DropItem>): DropPlan? {
    val images = items.filter { !it.isDir && isComicImage(it.name) }.sortedWith(compareBy(NaturalOrder) { it.name })
    if (images.isNotEmpty()) return DropPlan.Images(images)
    val first = items.sortedWith(compareBy(NaturalOrder) { it.name }).firstOrNull { it.isDir || isReadableText(it.name) || isBundle(it.name) }
        ?: return null
    return DropPlan.One(first, if (isReadableText(first.name)) KIND_TEXT else KIND_COMIC)
}

/** 끌어다 놓은 것을 읽는 [Shelf]의 출처(서버 대상·"local"과 겹치지 않는다). */
internal const val DROP_SOURCE = "drop"

/** 놓은 그림들을 담은 가짜 폴더. */
internal const val DROP_ROOT = "drop:"

internal const val DROP_UNSUPPORTED = "txt·zip·cbz·그림만 열 수 있어요"

/** 놓은 것만 읽는 [Shelf] — 웹 전부, 데스크톱의 그림 여러 장. */
internal class DropShelf(private val items: List<DropItem>) : Shelf {
    private val all = (items + items.flatMap { it.children }).associateBy { it.path }

    override suspend fun open(source: String, path: String, size: Long, onWait: (Float) -> Unit): RandomRead =
        all[path]?.read ?: throw ApiException(0, "놓은 파일을 다시 읽지 못했어요")

    override suspend fun list(source: String, path: String): List<FileEntry> =
        if (path == DROP_ROOT) items.filter { !it.isDir }.map { it.entry() } else all[path]?.children?.map { it.entry() }.orEmpty()
}

private fun DropItem.entry() = FileEntry(name, path, if (isDir) "dir" else "file", size, hidden = name.substringAfterLast('/').startsWith("."))

/**
 * 계획 → 뷰어 요청과 읽을 곳. [local] = 놓은 것이 이 기기 경로라 "이 PC" 책으로 열 수 있나(데스크톱).
 * 그림 여러 장은 다시 열 경로가 하나가 아니라 늘 [DropShelf]로 연다(이어 읽기에 안 남음).
 */
internal class DropOpen(val request: ReadRequest, val dropShelf: DropShelf?, val keepRecord: Boolean)

internal fun dropOpen(plan: DropPlan, items: List<DropItem>, local: Boolean, sep: String): DropOpen = when (plan) {
    is DropPlan.Images -> DropOpen(
        ReadRequest(DROP_SOURCE, "", DROP_ROOT, if (plan.items.size == 1) plan.items[0].name else "그림 ${plan.items.size}장", 0, sep, KIND_COMIC,
            folder = true, start = plan.items[0].name),
        DropShelf(plan.items), keepRecord = false,
    )
    is DropPlan.One -> {
        val i = plan.item
        val req = ReadRequest(if (local) LOCAL_TARGET else DROP_SOURCE, if (local) "이 PC" else "", i.path, i.name, if (i.isDir) 0 else i.size, sep,
            plan.kind, folder = i.isDir)
        if (local) DropOpen(req, null, keepRecord = true) else DropOpen(req, DropShelf(items), keepRecord = false)
    }
}
