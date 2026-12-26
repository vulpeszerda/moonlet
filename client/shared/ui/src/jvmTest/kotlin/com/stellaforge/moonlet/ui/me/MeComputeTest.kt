package com.stellaforge.moonlet.ui.me

import androidx.compose.material3.Surface
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.compute.ComputeStatus
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.settings.TextScale
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** '나' 화면 "계산 나눠 주기" 단락과 사이드바 '나' 줄(집주인 지시 LEADER-1480, UX 명세 DV-22200). */
class MeComputeTest {
    private fun me(owner: Boolean) = Me(
        user = Member(1, "dad@example.com", "아빠", role = RoleRef("captain", "Captain"), status = UserStatus.ACTIVE, isOwner = owner, createdAt = ""),
        permissions = emptyList(),
        menus = emptyList(),
    )

    @Test
    fun statusLineFollowsSpecTable() {
        assertNull(computeStatusLine(ComputeStatus.Off))
        assertEquals("켜짐 · 맡길 계산을 기다리는 중" to "live", computeStatusLine(ComputeStatus.Waiting))
        assertEquals("쉬는 중 · PC를 쓰는 동안은 계산하지 않아요" to "idle", computeStatusLine(ComputeStatus.Paused("사람이 PC를 씀")))
        assertEquals("켜짐 · 확인 중" to "idle", computeStatusLine(ComputeStatus.Paused("확인 중")))
        assertEquals("쉬는 중 · 이 PC에 깔린 계산 도구가 없어요" to "human", computeStatusLine(ComputeStatus.Paused("도구 없음")))
        assertEquals("쉬는 중 · 이 PC에서는 사용 중인지 알 수 없어요" to "blocked", computeStatusLine(ComputeStatus.Paused("사용 여부를 모름")))
        assertEquals("쉬는 중 · 디스크 부족" to "idle", computeStatusLine(ComputeStatus.Paused("디스크 부족")))
        assertEquals("계산하는 중 · 영상·소리 변환 42%" to "live", computeStatusLine(ComputeStatus.Working("j1", "ffmpeg", 42)))
        assertEquals("계산하는 중 · 음성 받아쓰기 35%" to "live", computeStatusLine(ComputeStatus.Working("j4", "whisper", 35)))
        assertEquals("계산하는 중 · 이미지 생성 35%" to "live", computeStatusLine(ComputeStatus.Working("j5", "comfy_sdxl", 35)))
        // 표에 없는 kind는 원문 그대로, 경계값 0·100%도 같은 틀
        assertEquals("계산하는 중 · new_kind 0%" to "live", computeStatusLine(ComputeStatus.Working("j2", "new_kind", 0)))
        assertEquals("계산하는 중 · 영상·소리 변환 100%" to "live", computeStatusLine(ComputeStatus.Working("j3", "ffmpeg", 100)))
    }

    @Test
    fun sidebarLineShowsPercentOnlyWhileWorking() {
        assertEquals("계산하는 중 · 42%", sidebarMeLine(ComputeStatus.Working("j1", "ffmpeg", 42)))
        assertEquals("나 · 설정", sidebarMeLine(null))
        assertEquals("나 · 설정", sidebarMeLine(ComputeStatus.Off))
        assertEquals("나 · 설정", sidebarMeLine(ComputeStatus.Waiting))
        assertEquals("나 · 설정", sidebarMeLine(ComputeStatus.Paused("사람이 PC를 씀")))
    }

    @Test
    fun sectionOnlyForOwnerWithWorker() {
        assertTrue(ComputeCardTag !in place(owner = true, compute = null).bounds, "실행기 없음")
        assertTrue(ComputeCardTag !in place(owner = false, compute = ComputeStatus.Waiting).bounds, "가족 계정")
        assertNotNull(place(owner = true, compute = ComputeStatus.Off).bounds[ComputeCardTag], "집주인 + 실행기")
    }

    @Test
    fun rowAndSwitchToggle() {
        for (tag in listOf(ComputeRowTag, ComputeSwitchTag)) {
            val calls = mutableListOf<Boolean>()
            place(owner = true, compute = ComputeStatus.Off, calls = calls) { scene, bounds ->
                // 줄은 글 쪽(왼쪽 1/4)을, 스위치는 가운데를 누른다
                val r = assertNotNull(bounds[tag], tag)
                val at = if (tag == ComputeRowTag) r.centerLeft.copy(x = r.left + r.width / 4) else r.center
                scene.sendPointerEvent(PointerEventType.Press, at)
                scene.sendPointerEvent(PointerEventType.Release, at)
                scene.render(100_000_000L)
            }
            assertEquals(listOf(true), calls, tag)
        }
    }

    private class Placed(val bounds: Map<String, Rect>)

    @OptIn(ExperimentalComposeUiApi::class)
    private fun place(
        owner: Boolean,
        compute: ComputeStatus?,
        calls: MutableList<Boolean> = mutableListOf(),
        act: ((ImageComposeScene, Map<String, Rect>) -> Unit)? = null,
    ): Placed {
        val bounds = mutableMapOf<String, Rect>()
        val scene = ImageComposeScene(900 * 2, 1600 * 2, Density(2f)) {
            var status by androidx.compose.runtime.remember { mutableStateOf(compute) }
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface {
                    MeContent(
                        me(owner), ThemeMode.SYSTEM, TextScale.NORMAL, ConnectionState.Connected, 58, {}, {}, {},
                        compute = status,
                        onCompute = { calls += it; status = if (it) ComputeStatus.Waiting else ComputeStatus.Off },
                        onPlaced = { tag, c -> bounds[tag] = c.boundsInRoot() },
                    )
                }
            }
        }
        try {
            scene.render(0)
            act?.invoke(scene, bounds)
        } finally {
            scene.close()
        }
        return Placed(bounds)
    }
}
