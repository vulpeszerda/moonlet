package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView

/** Android: Media3 ExoPlayer. 기본 데이터 소스라 디스크 캐시가 없다(비공개 영상이 기기에 남지 않게). */
internal actual val platformVideoPlayer: VideoPlayer? = ExoVideoPlayer

/** 파일 메뉴 재생도 같은 ExoPlayer(재생 링크가 Range로 끊어 받는다, LEADER-1361 6번). */
internal actual val fileVideoPlayer: VideoPlayer? = ExoVideoPlayer

private object ExoVideoPlayer : VideoPlayer {
    @Composable
    override fun Content(url: String, loop: Boolean, muted: Boolean, onError: () -> Unit, modifier: Modifier) {
        val context = LocalContext.current
        val failed = rememberUpdatedState(onError)
        val player = remember(url) {
            ExoPlayer.Builder(context).build().apply {
                setMediaItem(MediaItem.fromUri(url))
                repeatMode = if (loop) Player.REPEAT_MODE_ONE else Player.REPEAT_MODE_OFF
                volume = if (muted) 0f else 1f
                addListener(object : Player.Listener {
                    override fun onPlayerError(error: PlaybackException) = failed.value()
                })
                playWhenReady = true
                prepare()
            }
        }
        DisposableEffect(player) { onDispose { player.release() } }
        AndroidView(factory = { PlayerView(it).apply { this.player = player } }, modifier = modifier)
    }
}
