package com.stellaforge.moonlet.core.update

import com.russhwolf.settings.Settings
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** 게시 기록 한 줄의 변경 내용(GET api/app/<플랫폼>/notes). [date]는 서버가 한국 시각으로 쓴 "11월 27일". */
@Serializable
data class ReleaseNote(
    @SerialName("version_code") val versionCode: Int,
    @SerialName("version_name") val versionName: String,
    val date: String,
    val notes: String,
)

@Serializable
data class ReleaseNotes(
    /** 마지막으로 본 버전의 이름. 기록에 없거나 처음이면 null. */
    @SerialName("from_version_name") val fromVersionName: String? = null,
    val items: List<ReleaseNote> = emptyList(),
)

/** 이 기기에서 업데이트 뒤 팝업을 마지막으로 본(또는 건너뛴) versionCode. 서버에 올리지 않는다. */
interface SeenReleaseStore {
    var seenCode: Int?
}

class SettingsSeenReleaseStore(private val settings: Settings = Settings()) : SeenReleaseStore {
    override var seenCode: Int?
        get() = runCatching { settings.getIntOrNull(KEY) }.getOrNull()
        set(value) {
            runCatching { if (value == null) settings.remove(KEY) else settings.putInt(KEY, value) }
        }

    private companion object {
        const val KEY = "release_notes_seen_code"
    }
}

/**
 * 업데이트 뒤 첫 실행 때 그 사이 바뀐 점 팝업(집주인 지시 LEADER-1159, 모양 LEADER-1160 안 A). Android·데스크톱만 —
 * 앱 안 업데이트 설치기가 없는 플랫폼(웹·iOS)은 [installer]가 null이라 아무것도 안 한다.
 *
 * | 저장된 값 | 동작 |
 * |---|---|
 * | < 지금 버전 | 그 다음 버전부터 지금까지의 노트를 띄운다 |
 * | ≥ 지금 버전 | 안 띄운다 |
 * | 없음 + 로그인 전에 앱을 켬(새로 깐 기기) | 안 띄우고 지금 버전만 기록([onStart]) |
 * | 없음 + 이미 로그인됨(이 기능이 처음 든 버전으로 올린 기기) | 지금 버전 노트 하나만 |
 * | 가져오기 실패 | 안 띄우고 기록도 안 함(다음 실행에 다시) |
 * | 노트 0개 | 안 띄우고 기록만 |
 */
class ReleaseNotesNotice(
    private val installer: AppInstaller?,
    private val store: SeenReleaseStore,
    private val fetch: suspend (platform: String, after: Int, upto: Int) -> ReleaseNotes,
) {
    /** 앱을 켤 때 한 번 — 세션 복원 전. [signedIn]은 기기에 로그인 토큰이 남아 있는가. */
    fun onStart(signedIn: Boolean) {
        val current = installer?.currentVersionCode ?: return
        if (store.seenCode == null && !signedIn) store.seenCode = current
    }

    /** 로그인한 뒤 홈을 그릴 때. 띄울 것이 없으면 null. */
    suspend fun load(): ReleaseNotes? {
        val installer = installer ?: return null
        val current = installer.currentVersionCode
        val seen = store.seenCode
        if (seen != null && seen >= current) return null
        val notes = try {
            fetch(installer.platformKey, seen ?: (current - 1), current)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            return null // 오프라인·옛 서버(404) — 기록하지 않아 다음 실행에 다시 본다
        }
        if (notes.items.isEmpty()) {
            store.seenCode = current
            return null
        }
        return if (seen == null) notes.copy(fromVersionName = null) else notes
    }

    /** 닫으면(확인·업데이트 기록 보기·바깥·뒤로) 이 버전에서는 다시 안 뜬다. */
    fun dismiss() {
        installer?.let { store.seenCode = it.currentVersionCode }
    }
}
