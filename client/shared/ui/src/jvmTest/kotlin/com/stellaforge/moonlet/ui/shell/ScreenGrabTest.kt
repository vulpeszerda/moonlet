package com.stellaforge.moonlet.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.rememberGraphicsLayer
import androidx.compose.ui.graphics.toComposeImageBitmap
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.model.Me
import com.stellaforge.moonlet.core.model.Member
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.core.model.RoleRef
import com.stellaforge.moonlet.core.model.UserStatus
import com.stellaforge.moonlet.core.screen.ScreenCapture
import com.stellaforge.moonlet.ui.sdui.MenuStacks
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.Image
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** 그리핀 화면 보기(LEADER-1029) 앱 쪽 찍기: 그리핀으로 넘어가는 프레임에 직전 화면을 들고 있다가 찍고, 다시 지금 화면을 그린다. */
class ScreenGrabTest {
    private val red = Color(0xFFFF0000)
    private val blue = Color(0xFF0000FF)

    private fun pixel(c: ScreenCapture, x: Int, y: Int): Int {
        val bitmap = Bitmap.makeFromImage(Image.makeFromEncoded(c.png))
        return bitmap.getColor(x, y)
    }

    @Test
    fun keepsScreenBeforeGriffinUntilReleased() {
        var griffin by mutableStateOf(false)
        var entered = 0
        var grab: ScreenGrab? = null
        val scene = ImageComposeScene(40, 80, Density(1f)) {
            val layer = rememberGraphicsLayer()
            val g = androidx.compose.runtime.remember(layer) { ScreenGrab(layer, griffin = { griffin }, onEnterGriffin = { entered++ }) }
            grab = g
            Box(with(g) { Modifier.fillMaxSize().grab() }.background(if (griffin) blue else red))
        }
        try {
            var t = 0L
            fun render() { scene.render(t); t += 16_000_000L }
            render()
            val g = assertNotNull(grab)
            val before = assertNotNull(runBlocking { g.capture() })
            assertEquals(40 to 80, before.w to before.h)
            assertEquals(0xFFFF0000.toInt(), pixel(before, 20, 40))

            // 그리핀으로 넘어간 첫 프레임: 화면은 파랑이지만 레이어는 직전(빨강)을 들고 있다
            griffin = true
            val shown = scene.render(t).also { t += 16_000_000L }
            assertEquals(1, entered)
            assertEquals(0xFF0000FF.toInt(), Bitmap.makeFromImage(shown).getColor(20, 40))
            assertEquals(0xFFFF0000.toInt(), pixel(assertNotNull(runBlocking { g.capture() }), 20, 40))
            render()
            assertEquals(0xFFFF0000.toInt(), pixel(assertNotNull(runBlocking { g.capture() }), 20, 40))

            // 다 찍고 놓으면 다시 지금 화면을 레이어에 그린다(서버가 달라고 할 때 지금 화면)
            g.release()
            render()
            assertEquals(0xFF0000FF.toInt(), pixel(assertNotNull(runBlocking { g.capture() }), 20, 40))
            assertEquals(1, entered)

            // 그리핀 안에서 움직이거나 나가는 것은 찍지 않는다. 다시 들어오면 또 찍는다.
            griffin = false
            render()
            griffin = true
            render()
            assertEquals(2, entered)
        } finally {
            scene.close()
        }
    }

    @Test
    fun startingOnGriffinDoesNotSnap() {
        var entered = 0
        val scene = ImageComposeScene(20, 20, Density(1f)) {
            val layer = rememberGraphicsLayer()
            val g = androidx.compose.runtime.remember(layer) { ScreenGrab(layer, griffin = { true }, onEnterGriffin = { entered++ }) }
            Box(with(g) { Modifier.fillMaxSize().grab() }.background(blue))
        }
        try {
            repeat(3) { scene.render(it * 16_000_000L) }
            assertEquals(0, entered)
        } finally {
            scene.close()
        }
    }

    @Test
    fun bigScreensShrinkToMaxSide() {
        val image = Bitmap().apply { allocN32Pixels(1080, 2400); erase(0xFF123456.toInt()) }
        val shot = assertNotNull(encodeCapture(Image.makeFromBitmap(image).toComposeImageBitmap()))
        assertEquals(GRAB_MAX_SIDE, shot.h)
        assertEquals(720, shot.w)
        assertTrue(shot.png.size < GRAB_MAX_BYTES)
        assertEquals(1080 to 2400, fitSize(1080, 2400, 4000))
    }

    private val owner = Me(
        user = Member(1, "dad@example.com", "아빠", role = RoleRef("captain", "Captain"), status = UserStatus.ACTIVE, isOwner = true, createdAt = ""),
        permissions = emptyList(),
        menus = listOf(Menu(Menu.VPN, "VPN", "main", 8), Menu(Menu.GRIFFIN, "그리핀", "admin", 100)),
    )

    @Test
    fun nativeMenuAndGriffinInfo() {
        val vpn = screenInfo(owner, Menu.VPN, MenuStacks(), 1080, 2400, 2.75f)
        assertEquals(JsonPrimitive("native"), vpn["kind"])
        assertEquals(JsonPrimitive(Menu.VPN), vpn["route"])
        assertEquals(JsonPrimitive("VPN"), vpn["title"])
        assertEquals(JsonPrimitive(Menu.VPN), vpn["menu"])
        assertEquals(JsonPrimitive(false), vpn["griffin_full"])
        assertEquals(JsonPrimitive(1080), vpn["window"]!!.jsonObject["w"])
        assertEquals(setOf(Menu.VPN), vpn["stacks"]!!.jsonObject.keys)
        assertTrue(screenInfo(owner, Menu.GRIFFIN, MenuStacks(), 1, 1, 1f)["griffin_full"] == JsonPrimitive(true))
        assertFalse(griffinShown(ME, MenuStacks()))
        assertEquals(JsonPrimitive("나"), screenInfo(owner, ME, MenuStacks(), 1, 1, 1f)["title"])
    }
}
