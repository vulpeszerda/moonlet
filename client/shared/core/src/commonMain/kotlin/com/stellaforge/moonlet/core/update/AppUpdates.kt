package com.stellaforge.moonlet.core.update

import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.network.MoonletApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlin.time.TimeSource

@Serializable
data class AppRelease(
    @SerialName("version_code") val versionCode: Int,
    @SerialName("version_name") val versionName: String,
    val sha256: String,
    val size: Long,
    val notes: String,
    val mandatory: Boolean,
    @SerialName("download_path") val downloadPath: String,
    /** 데스크톱만: 오프라인 키로 만든 Ed25519 서명(base64, issue #826). 데스크톱 설치기가 앱에 든 공개 키로 확인한다. */
    val signature: String = "",
)

/** 다운로드 요청에 필요한 값. 설치기는 이 값으로 직접 받아서(대용량 스트리밍) 검증·설치한다. */
class UpdateDownload(val url: String, val bearerToken: String)

sealed interface InstallResult {
    /** 설치가 시작됐다(사용자 확인 대기 포함). 성공하면 앱이 새 버전으로 재시작된다. */
    data object Started : InstallResult
    /** "출처를 알 수 없는 앱 설치" 허용이 필요해 설정 화면을 열었다. */
    data object NeedsPermission : InstallResult
    data class Failed(val message: String) : InstallResult
}

/**
 * 플랫폼별 앱 설치기. 인앱 업데이트를 지원하는 플랫폼(Android)만 구현한다.
 * 웹은 서버에서 바로 갱신되고, iOS는 스토어/TestFlight를 쓰므로 없다.
 */
interface AppInstaller {
    val platformKey: String
    val currentVersionCode: Int
    suspend fun downloadAndInstall(release: AppRelease, download: UpdateDownload, onProgress: (Float) -> Unit): InstallResult
}

sealed interface UpdateState {
    data object None : UpdateState
    data class Available(val release: AppRelease) : UpdateState
    data class Downloading(val release: AppRelease, val progress: Float) : UpdateState
    data class Installing(val release: AppRelease) : UpdateState
    data class NeedsPermission(val release: AppRelease) : UpdateState
    data class Failed(val release: AppRelease, val message: String) : UpdateState
}

class UpdateManager(
    private val api: MoonletApi,
    private val installer: AppInstaller?,
    /** 내려받기를 시작할 때의 서버 주소(집 Wi-Fi면 LAN — AR-36). */
    private val apiBaseUrl: () -> String,
    private val tokenProvider: () -> String?,
    private val scope: CoroutineScope,
    /** 내려받기(와 설치 시작)가 끝났을 때 — 받은 주소와 걸린 ms. 경로별 속도 비교용(AR-36 9절). */
    private val onDownloaded: (base: String, ms: Long) -> Unit = { _, _ -> },
) {
    private val _state = MutableStateFlow<UpdateState>(UpdateState.None)
    val state: StateFlow<UpdateState> = _state.asStateFlow()

    /** 설치된 앱의 빌드 번호('나' 화면). 인앱 업데이트가 없는 플랫폼(웹 등)은 null. */
    val currentVersionCode: Int? get() = installer?.currentVersionCode

    val supported: Boolean get() = installer != null

    /** 서버의 최신 릴리스와 현재 버전을 비교한다. 진행 중인 다운로드·설치는 건드리지 않는다. */
    suspend fun check() {
        val installer = installer ?: return
        if (_state.value is UpdateState.Downloading || _state.value is UpdateState.Installing) return
        val release = try {
            api.latestRelease(installer.platformKey)
        } catch (e: ApiException) {
            return // 404(게시본 없음)·오프라인은 조용히 넘긴다
        }
        _state.value = if (release.versionCode > installer.currentVersionCode) {
            UpdateState.Available(release)
        } else {
            UpdateState.None
        }
    }

    fun startUpdate() {
        val installer = installer ?: return
        val release = when (val s = _state.value) {
            is UpdateState.Available -> s.release
            is UpdateState.NeedsPermission -> s.release
            is UpdateState.Failed -> s.release
            else -> return
        }
        val token = tokenProvider() ?: return
        scope.launch {
            _state.value = UpdateState.Downloading(release, 0f)
            val base = apiBaseUrl()
            val mark = TimeSource.Monotonic.markNow()
            val result = installer.downloadAndInstall(
                release,
                UpdateDownload(base.trimEnd('/') + release.downloadPath, token),
            ) { progress -> _state.value = UpdateState.Downloading(release, progress) }
            if (result !is InstallResult.Failed) onDownloaded(base, mark.elapsedNow().inWholeMilliseconds)
            _state.value = when (result) {
                InstallResult.Started -> UpdateState.Installing(release)
                InstallResult.NeedsPermission -> UpdateState.NeedsPermission(release)
                is InstallResult.Failed -> UpdateState.Failed(release, result.message)
            }
        }
    }

    /** 플랫폼 설치기가 비동기로 받은 최종 결과(실패·취소)를 알려 준다. */
    fun onInstallFailed(message: String) {
        val release = when (val s = _state.value) {
            is UpdateState.Installing -> s.release
            is UpdateState.Downloading -> s.release
            else -> return
        }
        _state.value = UpdateState.Failed(release, message)
    }
}
