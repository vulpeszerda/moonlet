package com.stellaforge.moonlet.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.claude.ClaudeAuthStatus
import com.stellaforge.moonlet.core.claude.ClaudePendingLogin
import com.stellaforge.moonlet.core.compute.ComputeStatus
import com.stellaforge.moonlet.core.claude.ClaudeQuota
import com.stellaforge.moonlet.core.claude.ClaudeQuotaLine
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.update.AppRelease
import com.stellaforge.moonlet.core.update.UpdateState
import com.stellaforge.moonlet.ui.update.UpdateBannerContent
import com.stellaforge.moonlet.core.update.ReleaseNote
import com.stellaforge.moonlet.core.update.ReleaseNotes
import com.stellaforge.moonlet.ui.update.ReleaseNotesDialog
import com.stellaforge.moonlet.ui.claude.ClaudeContent
import com.stellaforge.moonlet.ui.claude.QuotaCard
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Role
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.ui.admin.LogoutAllConfirmDialog
import com.stellaforge.moonlet.ui.admin.MemberDialog
import com.stellaforge.moonlet.ui.admin.SelfDialog
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.settings.TextScale
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.admin.MembersContent
import com.stellaforge.moonlet.ui.common.ScreenContentPadding
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.me.MeContent
import com.stellaforge.moonlet.ui.messages.MessagesContent
import com.stellaforge.moonlet.ui.theme.MoonletTheme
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
    private val owner = me.copy(user = me.user.copy(displayName = "아빠", isOwner = true))
    private val roles = listOf(
        Role("captain", "선장", isSystem = true, editable = false, permissions = emptyList(), memberCount = 1),
        Role("crew", "선원", isSystem = true, editable = true, permissions = emptyList(), memberCount = 3),
        Role("guest", "손님", isSystem = false, editable = true, permissions = emptyList(), memberCount = 0),
    )
    // 알림센터(UP-90): tf 의견 요청 · 앱 소식. 사람이 보낸 옛 메시지(m1)는 화면에서 빠진다.
    private val inbox = listOf(
        InboxMessage("n4", "tf", "의견이 필요해요 · moonlet", "'대화'를 알림센터로 바꿀까요?", "2026-10-29T09:12:00Z"),
        InboxMessage("n3", "app_update", "Moonlet 업데이트", "새 버전 0.1.18이 있어요", "2026-10-29T06:40:00Z"),
        InboxMessage("n2", "app_update", "Moonlet 업데이트", "새 버전 0.1.17이 있어요", "2026-10-28T01:00:00Z"),
        InboxMessage("m1", "message", "엄마: 장보기", "우유랑 계란 사 왔어요", "2026-10-27T08:05:00Z", senderId = 1, senderName = "엄마"),
    )

    private val members = listOf(
        Member(2, "dad@example.com", "아빠", role = RoleRef("captain", "Captain"), status = UserStatus.ACTIVE, isOwner = true, createdAt = ""),
        me.user,
        Member(3, "kid@example.com", "첫째", role = RoleRef("crew", "Crew"), status = UserStatus.INVITED, isOwner = false, createdAt = ""),
        Member(4, "guest@example.com", role = RoleRef("guest", "Guest"), status = UserStatus.DISABLED, isOwner = false, createdAt = ""),
    )

    // 0.1.57 배포 때 실제로 나간 변경 설명(집주인 스크린샷, LEADER-577)
    private val bannerRelease = AppRelease(
        versionCode = 157, versionName = "0.1.57", sha256 = "", size = 0, mandatory = false, downloadPath = "",
        notes = "그리핀 세션 목록에서 왼쪽 아래 거르기와 새 세션 추가 버튼을 더 편하게 바꿨어요.",
    )

    private val releaseNotes = listOf(
        ReleaseNote(11, "0.1.11", "10월 30일", "앱 사용 기록을 모아 더 편하게 고치는 데 써요(입력한 글은 남기지 않아요)"),
        ReleaseNote(10, "0.1.10", "10월 29일", "화면을 옮길 때 기다리지 않고 바로 화면 뼈대가 보여요"),
        ReleaseNote(9, "0.1.9", "10월 29일", "아래 막대에서 자주 쓰는 메뉴와 '전체' 메뉴를 바로 열 수 있어요"),
        ReleaseNote(7, "0.1.7", "10월 29일", "tf가 의견을 물어 오면 소리와 진동으로 알려 드려요"),
    )

    @Test
    fun drawNativeScreens() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val out = File(dir, "png").apply { mkdirs() }
        val screens: Map<String, @Composable () -> Unit> = mapOf(
            "native-me" to {
                MeContent(me, ThemeMode.SYSTEM, TextScale.NORMAL, ConnectionState.Connected, 58, {}, {}, {})
            },
            // 계산 나눠 주기(LEADER-1480, UX 명세 DV-22200): Windows 데스크톱 집주인 — 상태 6가지와 작업 종류 이름(DV-22259)
            *listOf(
                "off" to ComputeStatus.Off,
                "waiting" to ComputeStatus.Waiting,
                "in-use" to ComputeStatus.Paused("사람이 PC를 씀"),
                "no-tool" to ComputeStatus.Paused("도구 없음"),
                "unknown" to ComputeStatus.Paused("사용 여부를 모름"),
                "working" to ComputeStatus.Working("j1", "ffmpeg", 42),
                "whisper" to ComputeStatus.Working("j2", "whisper", 35),
                "image" to ComputeStatus.Working("j3", "comfy_sdxl", 35),
            ).map { (name, status) ->
                "native-me-compute-$name" to @Composable {
                    MeContent(owner, ThemeMode.SYSTEM, TextScale.NORMAL, ConnectionState.Connected, 58, {}, {}, {}, compute = status)
                }
            }.toTypedArray(),
            // 구성원(#191): 집주인·나(편집 불가)·초대됨·비활성 줄.
            "native-members" to {
                MembersContent(members, meId = me.user.id, loading = false, error = null, onInvite = {}, onEdit = {})
            },
            "native-messages" to {
                // 앱에서는 ScreenScaffold가 주는 좌우 여백 안에 그려진다(위아래 여백은 목록 안쪽, #172).
                Box(Modifier.padding(horizontal = 20.dp)) {
                    MessagesContent(inbox) { m -> if (m.kind == "tf") ({}) else null }
                }
            },
            // 구성원 편집 대화상자: 안 고른 역할 칩이 대화상자 바탕과 구별되는지(moonlet #190)
            "native-member-dialog" to {
                MemberDialog(me.user, roles, {}, {}, {}, {}, onLogoutAll = {})
            },
            // 모든 기기 로그아웃(#822): 초대됨은 줄이 흐림 · 내 대화상자(로그아웃만) · 확인 창 둘(남·나).
            "native-member-invited-dialog" to {
                MemberDialog(members[2], roles, {}, {}, {}, {}, onLogoutAll = {})
            },
            "native-member-self-dialog" to { SelfDialog(me.user, {}, {}) },
            "native-member-logout-confirm" to { LogoutAllConfirmDialog(me.user, self = false, {}, {}) },
            "native-member-logout-self-confirm" to { LogoutAllConfirmDialog(me.user, self = true, {}, {}) },
            // 전체메뉴 > Claude의 사용량(LEADER-402, 쓴 % — LEADER-916): 여유·주의·한도 세 색. 글·톤은 서버(claude_quota)가 준다.
            // 앱처럼 회색 바탕(bg_grouped) 위 흰 카드로 그린다(#204).
            "native-claude-quota" to {
                ScreenScaffold("Claude", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
                    Column(Modifier.padding(ScreenContentPadding), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        QuotaCard(ClaudeQuota(listOf(
                            ClaudeQuotaLine("five_hour", "5시간 세션 66% 사용 · 15:20에 초기화", "human", 34),
                            ClaudeQuotaLine("seven_day", "이번 주 30% 사용 · 11/07 09:00에 초기화", "live", 70),
                        )))
                        QuotaCard(ClaudeQuota(listOf(
                            ClaudeQuotaLine("five_hour", "5시간 세션 한도 — 15:20에 다시 시작", "blocked", 0),
                            ClaudeQuotaLine("seven_day", "이번 주 88% 사용 · 11/07 09:00에 초기화", "blocked", 12),
                        )))
                        QuotaCard(ClaudeQuota(listOf(
                            ClaudeQuotaLine("five_hour", "5시간 세션 초기화됨", "idle"),
                            // %가 안 오면 "여유" 대신 숫자가 빠졌다고 쓴다(LEADER-409)
                            ClaudeQuotaLine("seven_day", "이번 주 %를 아직 못 받음 · 11/07 09:00에 초기화", "idle"),
                        )))
                    }
                }
            },
            // Claude 로그아웃 상태: 상태 카드(오류 글) + 로그인 안내(#207 — 한글은 띄어쓰기에서만 줄바꿈).
            "native-claude-login" to {
                ScreenScaffold("Claude", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
                    ClaudeContent(
                        status = ClaudeAuthStatus(loggedIn = false, error = "상태를 읽지 못했습니다 (exit 1)"),
                        notice = null, busy = false, onStart = {}, onOpen = {}, onSubmit = {}, onCancel = {},
                    )
                }
            },
            // Claude 로그인 대기 상태: 단계 설명·승인 URL·코드 입력(#207).
            "native-claude-pending" to {
                ScreenScaffold("Claude", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
                    ClaudeContent(
                        status = ClaudeAuthStatus(
                            loggedIn = true,
                            email = "dad@example.com",
                            subscription = "max",
                            pending = ClaudePendingLogin(
                                "https://claude.ai/oauth/authorize?code=true&client_id=example&response_type=code&scope=user%3Ainference&state=abc123",
                                "2026-11-03T06:00:00Z",
                                "2026-11-03T06:10:00Z",
                            ),
                        ),
                        notice = null, busy = false, onStart = {}, onOpen = {}, onSubmit = {}, onCancel = {},
                    )
                }
            },
            // 새 버전 안내 배너(LEADER-577): 두 줄 설명 글이 [업데이트] 버튼과 떨어져 그 왼쪽에서만 줄바꿈되는지.
            "native-update-banner" to {
                Column {
                    UpdateBannerContent(UpdateState.Available(bannerRelease), onAction = {})
                    UpdateBannerContent(UpdateState.Failed(bannerRelease, "내려받지 못했어요. 집 Wi-Fi나 데이터 연결을 확인한 뒤 다시 눌러 주세요."), onAction = {})
                }
            },
            // 업데이트 뒤 첫 실행 팝업(LEADER-1159, 안 A): 한 버전 · 건너뛴 4개(3개 + "그 밖에 1개 더"). 문구는 실제 게시 기록(release_history.py).
            "native-release-notes-one" to {
                ReleaseNotesDialog(ReleaseNotes(null, releaseNotes.take(1)), {}, {})
            },
            "native-release-notes-many" to {
                ReleaseNotesDialog(ReleaseNotes("0.1.6", releaseNotes), {}, {})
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
            scene.render(16_000_000L)
            // 대화상자는 뜨는 애니메이션(흐림 → 또렷)이 끝난 뒤를 그린다.
            return scene.render(1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
        } finally {
            scene.close()
        }
    }
}
