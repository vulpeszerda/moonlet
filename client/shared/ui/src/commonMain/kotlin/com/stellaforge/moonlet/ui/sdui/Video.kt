package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.theme.IconSize
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** 앱 안 영상 재생기(렌더러 4). */
internal interface VideoPlayer {
    /** [url]을 바로 재생한다. 재생하지 못하면(링크 만료·네트워크) [onError]. 디스크 캐시는 두지 않는다(비공개 기록, AR-19 3.4). */
    @Composable
    fun Content(url: String, loop: Boolean, muted: Boolean, onError: () -> Unit, modifier: Modifier)
}

/**
 * 이 기기의 재생기. 없는 플랫폼(데스크톱·iOS·웹)은 null — video 노드는 fallback(포스터를 누르면 브라우저로 연다)을 그린다
 * (집주인 답 UP-111 A: 컴퓨터는 브라우저로 재생).
 */
internal expect val platformVideoPlayer: VideoPlayer?

/**
 * 파일 메뉴 앱 안 재생기(미리보기 그림을 눌러 재생, LEADER-1361 6번 — 결정 UP-413 C). Android는 [platformVideoPlayer],
 * 데스크톱은 시스템 웹뷰가 재생 링크를 바로 연다. iOS·웹은 null — [받아서 열기]만.
 * SDUI video 노드는 이것을 쓰지 않는다(컴퓨터는 브라우저로 재생 — UP-111 A 그대로).
 */
internal expect val fileVideoPlayer: VideoPlayer?

/** video 노드의 영상·포스터 주소. "/"로 시작하면 서버 주소 기준(image와 같은 규칙). */
internal fun videoUrls(node: JsonObject, baseUrl: String): Pair<String, String?>? {
    val url = node.str("url") ?: return null
    return resolveUrl(baseUrl, url) to node.str("poster")?.let { resolveUrl(baseUrl, it) }
}

private val PLAY_PATH = "M8,5v14l11,-7z"

/**
 * video 노드: 포스터를 눌러야 재생한다(자동 재생 없음 — 가족 휴대폰 데이터). 기본은 반복·소리 없음.
 * 재생에 실패하면 "다시 불러오기"(화면 reload — 서명 링크가 만료됐을 수 있다).
 */
@Composable
internal fun UiVideo(node: JsonObject, scope: RenderScope, modifier: Modifier) {
    val player = platformVideoPlayer
    val urls = videoUrls(node, scope.baseUrl)
    if (player == null || urls == null) {
        node.obj("fallback")?.let { UiNode(it, scope, modifier) }
        return
    }
    val (url, poster) = urls
    var state by remember(url) { mutableStateOf(VideoState.POSTER) }
    val playing = state == VideoState.PLAYING
    Box(
        modifier.common(node, scope).let { if (playing) it else it.clickable { state = VideoState.PLAYING } },
        contentAlignment = Alignment.Center,
    ) {
        if (playing) {
            player.Content(url, node.bool("loop") ?: true, node.bool("muted") ?: true, { state = VideoState.FAILED }, Modifier.fillMaxSize())
            return@Box
        }
        AsyncImage(model = poster, contentDescription = node.str("description"), modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
        if (state == VideoState.FAILED) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("영상을 열지 못했어요", color = MoonletTheme.colors.onAccent)
                MoonletButton("다시 불러오기", onClick = { scope.onCommands(listOf(RELOAD)) }, variant = ButtonVariant.of("tonal"))
            }
        } else {
            rememberPathIcon(PLAY_PATH)?.let { Icon(it, contentDescription = "재생", Modifier.size(IconSize.XL), tint = MoonletTheme.colors.onAccent) }
        }
    }
}

private enum class VideoState { POSTER, PLAYING, FAILED }

private val RELOAD = buildJsonObject { put("type", JsonPrimitive("reload")) }
