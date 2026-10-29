package com.stellaforge.moonlet.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.Recipient
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.settings.TextScale
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.me.MeContent
import com.stellaforge.moonlet.ui.messages.MessagesContent
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.Test

/**
 * 네이티브 화면('나'·메시지)의 그림. 서버 화면 스냅샷(ScreenSnapshotTest)에는 안 나오는 화면이라 따로 그린다.
 * MOONLET_UI_SNAPSHOT_DIR이 있을 때만 <dir>/png/native-<화면>.{phone,dark.phone,x130.phone}.png를 쓴다.
 */
class NativeSnapshotTest {
    private val me = Me(
        user = Member(1, "mom@example.com", "엄마", role = RoleRef("crew", "Crew"), status = UserStatus.ACTIVE, isOwner = false, createdAt = ""),
        permissions = emptyList(),
        menus = emptyList(),
    )
    private val inbox = listOf(
        InboxMessage("m4", "message", "아빠: 퇴근", "지금 출발해요. 30분 뒤 도착!", "2026-10-29T09:12:00Z", senderId = 2, senderName = "아빠"),
        InboxMessage("m3", "message", "하늘: 숙제", "수학 숙제 다 했어요", "2026-10-29T06:40:00Z", senderId = 3, senderName = "하늘"),
        InboxMessage("m2", "app_update", "Moonlet 업데이트", "새 버전 0.1.8이 있어요", "2026-10-28T01:00:00Z"),
        InboxMessage("m1", "message", "엄마: 장보기", "우유랑 계란 사 왔어요", "2026-10-27T08:05:00Z", senderId = 1, senderName = "엄마"),
    )

    @Test
    fun drawNativeScreens() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val out = File(dir, "png").apply { mkdirs() }
        val screens: Map<String, @Composable () -> Unit> = mapOf(
            "native-me" to {
                MeContent(me, ThemeMode.SYSTEM, TextScale.NORMAL, ConnectionState.Connected, 58, {}, {}, {})
            },
            "native-messages" to {
                // 앱에서는 ScreenScaffold가 주는 여백 안에 그려진다.
                Box(Modifier.padding(horizontal = 20.dp, vertical = Space.LG)) {
                    MessagesContent(inbox, listOf(Recipient(2, "아빠"), Recipient(3, "하늘")), null) { _, _, _ -> }
                }
            },
        )
        for ((name, content) in screens) {
            File(out, "$name.phone.png").writeBytes(draw(ThemeMode.LIGHT, 1f, content))
            File(out, "$name.dark.phone.png").writeBytes(draw(ThemeMode.DARK, 1f, content))
            File(out, "$name.x130.phone.png").writeBytes(draw(ThemeMode.LIGHT, TextScale.XLARGE.factor, content))
        }
    }

    private fun draw(mode: ThemeMode, scale: Float, content: @Composable () -> Unit): ByteArray {
        val scene = ImageComposeScene(360 * 2, 780 * 2, Density(2f)) {
            MoonletTheme(mode, scale) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) { content() }
            }
        }
        try {
            scene.render(0)
            return scene.render(16_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
        } finally {
            scene.close()
        }
    }
}
