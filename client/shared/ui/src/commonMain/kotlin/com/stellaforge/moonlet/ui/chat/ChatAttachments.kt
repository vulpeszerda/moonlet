package com.stellaforge.moonlet.ui.chat

import androidx.compose.runtime.Stable
import androidx.compose.runtime.mutableStateListOf
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.sdui.PickedImage
import com.stellaforge.moonlet.ui.sdui.thumbBytes
import com.stellaforge.moonlet.ui.sdui.uploadFile
import kotlin.random.Random
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject

/**
 * 채팅 입력창에 붙인 파일 하나하나의 상태(#584): 고르기 · 진행률 · 빼기(맡기던 것은 멈춤) · 맡긴 id.
 * 그리핀 대화 화면과 새 세션 화면이 같이 쓴다. 어디로 맡기는지는 기능이 [upload]로 준다 — 이 상태는 그리핀 route·op 이름을 모른다.
 * 파일 조각 전송은 SDUI image_picker와 같은 [uploadFile]이다.
 */
@Stable
internal class ChatAttachments(
    /** 맡기기·미리보기 수명(화면 수명). */
    private val scope: CoroutineScope,
    /** 조각 하나(또는 파일 통째)를 맡기고 `{file_id, name}`을 돌려준다. 못 받았으면 null. */
    private val upload: suspend (JsonObject) -> JsonObject?,
    /** 서버가 맡기기를 거절했을 때(파일 이름, 이유). 그 자리는 빠진다. */
    private val onFail: suspend (String, ApiException) -> Unit = { _, _ -> },
) {
    /** 붙인 파일(하나씩 맡기는 중이면 uploading). */
    val files = mutableStateListOf<ComposerFile>()

    /** 아직 맡기는 중인 파일이 있다. */
    val uploading get() = files.any { it.uploading }

    /**
     * 고른(찍은) 파일을 하나씩 맡긴다(SDUI image_picker upload와 같은 흐름 — [max]개까지, 큰 파일은 [chunk]씩 나눠).
     * 맡기는 동안 자리는 uploading, 끝나면 file_id. 실패한 자리는 뺀다. 사람이 뺀 자리는 멈춘다.
     */
    fun pick(picked: List<PickedImage>, max: Int, chunk: Int?) {
        val take = picked.take((max - files.size).coerceAtLeast(0))
        val slots = take.map { p ->
            val key = Random.nextLong().toULong().toString(36)
            files += ComposerFile(key, p.name, p.mime, uploading = true)
            p to key
        }
        scope.launch { for ((p, key) in slots) p.thumbBytes()?.let { t -> edit(key) { it.copy(thumb = t) } } }
        scope.launch {
            for ((p, key) in slots) {
                val got = try {
                    uploadFile(p, chunk, alive = { files.any { it.key == key } }, progress = { pct -> edit(key) { it.copy(progress = pct) } }, send = upload)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiException) {
                    onFail(p.name, e)
                    null
                } catch (_: Exception) {
                    null // 파일을 읽지 못함 — 자리를 뺀다
                }
                edit(key) { f -> got?.let { f.copy(uploading = false, progress = null, fileId = it) } }
            }
        }
    }

    fun remove(index: Int) {
        if (index in files.indices) files.removeAt(index)
    }

    /** 보낼 파일을 꺼낸다 — 입력창에서는 빠진다. 꺼낸 뒤 사람이 새로 붙인 것은 그대로. */
    fun take(): List<ComposerFile> = files.toList().also { sent -> files.removeAll { f -> sent.any { it.key == f.key } } }

    /** 보내지 못한 파일을 입력창으로 되돌린다. 이미 있는 것은 두 번 넣지 않는다. [first]면 맨 앞에. */
    fun restore(back: List<ComposerFile>, first: Boolean = false) {
        val add = back.filter { f -> files.none { it.key == f.key } }
        if (first) files.addAll(0, add) else files += add
    }

    private fun edit(key: String, change: (ComposerFile) -> ComposerFile?) {
        val i = files.indexOfFirst { it.key == key }
        if (i < 0) return
        val next = change(files[i])
        if (next == null) files.removeAt(i) else files[i] = next
    }
}
