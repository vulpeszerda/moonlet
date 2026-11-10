package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 넓은 창 칸 띠(집주인 지시 LEADER-696): 칸이 밀려 들어오고 나가며, 칸을 옮겨도 같은 화면은 다시 만들어지지 않는다.
 * 전환 중간 프레임(240ms 중 약 120ms)에서 칸이 두 자리 사이에 있는지, 끝난 뒤 제자리인지 본다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class PaneStripTest {
    private val W = 1100
    private val L = LIST_PANE.value // 왼쪽 칸 360, 오른쪽 칸은 선 1 뒤 361부터

    private class Seen {
        val x = mutableMapOf<String, Float>()
        val width = mutableMapOf<String, Float>()
        val mounts = mutableMapOf<String, Int>()
        val alive = mutableSetOf<String>()
    }

    private var stack by mutableStateOf(listOf("A"))
    private var folded by mutableStateOf(false)
    private var t = 0L

    private fun scene(seen: Seen) = ImageComposeScene(W, 600, Density(1f)) {
        MoonletTheme {
            PaneStrip(stack, folded = folded) { item, _ ->
                DisposableEffect(Unit) {
                    seen.mounts[item] = (seen.mounts[item] ?: 0) + 1
                    seen.alive += item
                    onDispose { seen.alive -= item }
                }
                Box(Modifier.fillMaxSize().onGloballyPositioned {
                    seen.x[item] = it.positionInRoot().x
                    seen.width[item] = it.size.width.toFloat()
                })
            }
        }
    }

    private fun ImageComposeScene.frames(ms: Long) {
        val end = t + ms
        while (t < end) {
            render(t * 1_000_000L)
            t += 16
        }
        render(t * 1_000_000L)
    }

    private fun ImageComposeScene.settle() = frames(600)

    private fun between(v: Float?, from: Float, to: Float, what: String) {
        val lo = minOf(from, to)
        val hi = maxOf(from, to)
        assertTrue(v != null && v > lo + 1 && v < hi - 1, "$what: $v 이 $from 와 $to 사이(움직이는 중)")
    }

    @Test
    fun panesSlideAlongStripWithoutRemount() {
        val seen = Seen()
        val scene = scene(seen)
        try {
            scene.settle()
            assertEquals(0f, seen.x["A"])
            assertEquals(W.toFloat(), seen.width["A"])

            // A → A | B: A가 좁아지는 동안 B가 오른쪽에서 밀려 들어온다
            stack = listOf("A", "B")
            scene.frames(120)
            between(seen.width["A"], W.toFloat(), L, "A 폭")
            between(seen.x["B"], W.toFloat(), L + 1, "B 자리")
            scene.settle()
            assertEquals(L, seen.width["A"])
            assertEquals(L + 1, seen.x["B"])

            // A | B → B | C: A는 왼쪽으로 빠지고, B는 오른쪽 자리에서 왼쪽 자리로, C는 오른쪽에서 들어온다
            stack = listOf("A", "B", "C")
            scene.frames(120)
            between(seen.x["A"], 0f, -(L + 1), "A 자리")
            between(seen.x["B"], L + 1, 0f, "B 자리")
            between(seen.x["C"], W.toFloat(), L + 1, "C 자리")
            scene.settle()
            assertEquals(0f, seen.x["B"])
            assertEquals(L, seen.width["B"])
            assertEquals(L + 1, seen.x["C"])
            assertTrue("A" !in seen.alive, "창 왼쪽 밖에 멈춘 A는 그리지 않는다")

            // 거꾸로 B | C → A | B: C가 오른쪽으로 나가고 B가 오른쪽 자리로, A가 왼쪽에서 들어온다
            stack = listOf("A", "B")
            scene.frames(120)
            between(seen.x["A"], -(L + 1), 0f, "A 자리")
            between(seen.x["B"], 0f, L + 1, "B 자리")
            between(seen.x["C"], L + 1, W.toFloat(), "C 자리")
            scene.settle()
            assertEquals(0f, seen.x["A"])
            assertEquals(L + 1, seen.x["B"])
            assertTrue("C" !in seen.alive, "나간 C는 치운다")

            // 왼쪽 칸 접기: A가 왼쪽 밖으로 빠지고 B가 창을 다 쓴다(남는 띠 없음, LEADER-692). 펴면 거꾸로.
            folded = true
            scene.frames(120)
            between(seen.x["B"], L + 1, 0f, "접는 중 B 자리")
            scene.settle()
            assertEquals(0f, seen.x["B"])
            assertEquals(W.toFloat(), seen.width["B"])
            folded = false
            scene.settle()
            assertEquals(L + 1, seen.x["B"])

            // A | B → A: B가 오른쪽으로 밀려 나가는 동안 A가 넓어진다
            stack = listOf("A")
            scene.frames(120)
            between(seen.width["A"], L, W.toFloat(), "A 폭")
            between(seen.x["B"], L + 1, W.toFloat(), "B 자리")
            scene.settle()
            assertEquals(W.toFloat(), seen.width["A"])
            assertTrue("B" !in seen.alive)

            // B는 들어와서 나갈 때까지 한 번만 만들어졌다 — 오른쪽 칸 → 왼쪽 칸 → 오른쪽 칸 → 한 칸 → 다시 두 칸을 옮겨도
            assertEquals(1, seen.mounts["B"], "B를 다시 만들지 않음")
            assertEquals(1, seen.mounts["C"])
        } finally {
            scene.close()
        }
    }

    /** 앱처럼 넓은 화면 틀(사이드바 + Scaffold) 안, 밀도 2에서도 칸이 끝까지 움직인다. */
    @Test
    fun movesInsideWideFrame() {
        val seen = Seen()
        val scene = ImageComposeScene(2 * (260 + W), 1200, Density(2f)) {
            MoonletTheme {
                com.stellaforge.moonlet.ui.shell.WideFrame(
                    sidebar = { Box(Modifier.width(260.dp).fillMaxHeight()) },
                    snackbar = androidx.compose.runtime.remember { com.stellaforge.moonlet.ui.common.SnackbarSpot() },
                ) {
                    PaneStrip(stack, folded = folded) { item, _ ->
                        Box(Modifier.fillMaxSize().onGloballyPositioned {
                            seen.x[item] = it.positionInRoot().x / 2 - 260
                            seen.width[item] = it.size.width / 2f
                        })
                    }
                }
            }
        }
        try {
            scene.settle()
            stack = listOf("A", "B")
            scene.settle()
            assertEquals(L, seen.width["A"])
            assertEquals(L + 1, seen.x["B"])
        } finally {
            scene.close()
        }
    }

    /** 왼쪽 칸에서 오른쪽 칸을 다른 화면으로 바꾸면(`A | B → A | D`) 밀지 않고 그 자리에서 바꿔 그린다. 왼쪽 칸은 그대로. */
    @Test
    fun replacingRightPaneSwapsInPlace() {
        val seen = Seen()
        stack = listOf("A", "B")
        val scene = scene(seen)
        try {
            scene.settle()
            stack = listOf("A", "D")
            scene.frames(120)
            assertEquals(L + 1, seen.x["D"], "D는 오른쪽 칸 자리에서 나타난다")
            assertEquals(0f, seen.x["A"])
            scene.settle()
            assertTrue("B" !in seen.alive)
            assertEquals(1, seen.mounts["A"])
        } finally {
            scene.close()
        }
    }

    /** 칸 역할마다 머리 줄 버튼(LEADER-696): ←는 왼쪽에 숨은 칸이 있을 때 보이는 칸 중 가장 왼쪽에만. */
    @Test
    fun headerButtonsFollowRole() {
        // A 한 칸: 아무것도 없음
        assertEquals(PaneHeader(), paneHeader(PaneRole.Full, 0))
        // A | B: 왼쪽 A는 없음, 오른쪽 B는 접기 + ×
        assertEquals(PaneHeader(), paneHeader(PaneRole.Left, 0))
        assertEquals(PaneHeader(fold = true, close = true), paneHeader(PaneRole.Right, 1))
        // B | C: 왼쪽 B에 ←(A가 숨어 있음), 오른쪽 C는 접기만
        assertEquals(PaneHeader(back = PaneBack.Pop), paneHeader(PaneRole.Left, 1))
        assertEquals(PaneHeader(fold = true), paneHeader(PaneRole.Right, 2))
        // 접힌 B: ←가 숨은 A를 편다 + ×, 접힌 C: ←만
        assertEquals(PaneHeader(back = PaneBack.Unfold, close = true), paneHeader(PaneRole.Full, 1))
        assertEquals(PaneHeader(back = PaneBack.Unfold), paneHeader(PaneRole.Full, 2))
    }
}
