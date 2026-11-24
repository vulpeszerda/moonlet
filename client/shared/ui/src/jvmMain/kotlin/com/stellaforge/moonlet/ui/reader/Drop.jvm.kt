package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.draganddrop.dragAndDropTarget
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draganddrop.DragAndDropEvent
import androidx.compose.ui.draganddrop.DragAndDropTarget
import androidx.compose.ui.draganddrop.DragData
import androidx.compose.ui.draganddrop.dragData
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.RandomAccessFile
import java.net.URI

/** 데스크톱: 창 위로 끌어온 파일·폴더(그 PC 경로). 파일·폴더 하나는 "이 PC" 책으로 열려 이어 읽기에 남는다. */
@OptIn(ExperimentalFoundationApi::class, ExperimentalComposeUiApi::class)
@Composable
internal actual fun rememberFileDrop(onHover: (Boolean) -> Unit, onDrop: (List<DropItem>) -> Unit): FileDrop? {
    val hover by rememberUpdatedState(onHover)
    val drop by rememberUpdatedState(onDrop)
    val target = remember {
        object : DragAndDropTarget {
            override fun onEntered(event: DragAndDropEvent) = hover(true)
            override fun onExited(event: DragAndDropEvent) = hover(false)
            override fun onEnded(event: DragAndDropEvent) = hover(false)
            override fun onDrop(event: DragAndDropEvent): Boolean {
                hover(false)
                val files = (event.dragData() as? DragData.FilesList)?.readFiles().orEmpty()
                    .mapNotNull { runCatching { File(URI(it)) }.getOrNull() }
                if (files.isEmpty()) return false
                drop(files.map { f -> DropItem(f.name, f.absolutePath, if (f.isDirectory) 0 else f.length(), f.isDirectory, if (f.isDirectory) null else FileRead(f)) })
                return true
            }
        }
    }
    return FileDrop(keepsRecord = true, Modifier.dragAndDropTarget(shouldStartDragAndDrop = { true }, target = target))
}

private class FileRead(private val f: File) : RandomRead {
    override val size: Long = f.length()

    override suspend fun read(from: Long, len: Int): ByteArray = withContext(Dispatchers.IO) {
        val n = minOf(len.toLong(), size - from).coerceAtLeast(0).toInt()
        RandomAccessFile(f, "r").use { r -> r.seek(from); ByteArray(n).also { r.readFully(it) } }
    }
}
