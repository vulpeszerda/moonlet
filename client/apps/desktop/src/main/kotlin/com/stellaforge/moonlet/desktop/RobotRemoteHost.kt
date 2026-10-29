package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.remote.RemoteControlHost
import com.stellaforge.moonlet.core.remote.RemoteCoordinates
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteRegion
import com.stellaforge.moonlet.core.remote.RemoteScreen
import com.stellaforge.moonlet.core.remote.RemoteShot
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.awt.BasicStroke
import java.awt.Color
import java.awt.GraphicsEnvironment
import java.awt.MouseInfo
import java.awt.Rectangle
import java.awt.RenderingHints
import java.awt.Robot
import java.awt.Toolkit
import java.awt.datatransfer.StringSelection
import java.awt.datatransfer.Transferable
import java.awt.event.InputEvent
import java.awt.event.KeyEvent
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.net.InetAddress
import java.util.Base64
import javax.imageio.IIOImage
import javax.imageio.ImageIO
import javax.imageio.ImageWriteParam
import kotlin.math.abs
import kotlin.math.max

/**
 * java.awt.Robot으로 주 모니터를 찍고 누른다(Windows). JDK 9+는 모니터별 배율을 알아서
 * Robot·캡처 좌표가 논리 좌표다 — 조종 좌표(캡처 이미지 픽셀)와는 [RemoteCoordinates]로 바꾼다.
 * 글자는 한글 입력기 상태와 상관없게 전부 클립보드 붙여넣기로 넣는다.
 */
class RobotRemoteHost : RemoteControlHost {
    private val robot = Robot().apply { autoDelay = 15 }

    override val hostName: String =
        System.getenv("COMPUTERNAME") ?: runCatching { InetAddress.getLocalHost().hostName }.getOrDefault("PC")

    private fun bounds(): Rectangle =
        GraphicsEnvironment.getLocalGraphicsEnvironment().defaultScreenDevice.defaultConfiguration.bounds

    private fun scale(): Double =
        GraphicsEnvironment.getLocalGraphicsEnvironment().defaultScreenDevice.defaultConfiguration.defaultTransform.scaleX

    /** 조종 좌표 크기 = 주 모니터 실제 픽셀을 긴 변 1568로 줄인 크기. */
    private fun controlSize(): Pair<Int, Int> {
        val b = bounds()
        val s = scale()
        return RemoteCoordinates.fit((b.width * s).toInt(), (b.height * s).toInt())
    }

    override fun screen(): RemoteScreen {
        val b = bounds()
        val (w, h) = controlSize()
        val monitors = GraphicsEnvironment.getLocalGraphicsEnvironment().screenDevices.size
        return RemoteScreen(w, h, b.width, b.height, scale(), monitors)
    }

    private fun logical(x: Int, y: Int): Pair<Int, Int> {
        val (w, h) = controlSize()
        if (x !in 0 until w || y !in 0 until h) throw RemoteError("bad_args", "좌표 ($x, $y)가 화면(${w}x$h) 밖입니다")
        val b = bounds()
        return RemoteCoordinates.toLogical(x, y, w, h, b.x, b.y, b.width, b.height)
    }

    override suspend fun shot(region: RemoteRegion?, cursor: Boolean): RemoteShot = withContext(Dispatchers.IO) {
        val b = bounds()
        val (cw, ch) = controlSize()
        val area = if (region == null) b else {
            val (x1, y1) = logical(region.x.coerceIn(0, cw - 1), region.y.coerceIn(0, ch - 1))
            val (x2, y2) = logical((region.x + region.w - 1).coerceIn(0, cw - 1), (region.y + region.h - 1).coerceIn(0, ch - 1))
            Rectangle(x1, y1, max(1, x2 - x1 + 1), max(1, y2 - y1 + 1))
        }
        // 실제 픽셀 이미지(배율이 150%면 논리 크기의 1.5배)를 받아 긴 변 1568 이하로 줄인다.
        val variants = robot.createMultiResolutionScreenCapture(area).resolutionVariants
        val full = variants.maxBy { it.getWidth(null) * it.getHeight(null) }
        val (w, h) = if (region == null) cw to ch else RemoteCoordinates.fit(full.getWidth(null), full.getHeight(null))
        val image = BufferedImage(w, h, BufferedImage.TYPE_INT_RGB)
        image.createGraphics().apply {
            setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR)
            setRenderingHint(RenderingHints.KEY_RENDERING, RenderingHints.VALUE_RENDER_QUALITY)
            drawImage(full, 0, 0, w, h, null)
            // Windows 캡처에는 커서가 안 찍힌다. AI가 지금 가리키는 곳을 볼 수 있게 표시한다.
            if (cursor) MouseInfo.getPointerInfo()?.location?.let { p ->
                val (px, py) = RemoteCoordinates.fromLogical(p.x, p.y, w, h, area.x, area.y, area.width, area.height)
                setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
                color = Color(230, 30, 30)
                stroke = BasicStroke(2f)
                drawOval(px - 8, py - 8, 16, 16)
                drawLine(px - 14, py, px + 14, py)
                drawLine(px, py - 14, px, py + 14)
            }
            dispose()
        }
        var format = "png"
        var bytes = ByteArrayOutputStream().also { ImageIO.write(image, "png", it) }.toByteArray()
        if (bytes.size > MAX_PNG_BYTES) {
            format = "jpeg"
            bytes = jpeg(image)
        }
        RemoteShot(format, Base64.getEncoder().encodeToString(bytes), w, h, region)
    }

    override suspend fun move(x: Int, y: Int) = withContext(Dispatchers.IO) { moveTo(x, y) }

    /** 배율이 다른 모니터 사이에서 mouseMove가 어긋나는 JDK 버그가 있어, 옮긴 뒤 확인하고 한 번 더 옮긴다. */
    private fun moveTo(x: Int, y: Int) {
        val (lx, ly) = logical(x, y)
        robot.mouseMove(lx, ly)
        val p = MouseInfo.getPointerInfo()?.location ?: return
        if (abs(p.x - lx) > 2 || abs(p.y - ly) > 2) robot.mouseMove(lx, ly)
    }

    override suspend fun click(x: Int, y: Int, button: String, count: Int) = withContext(Dispatchers.IO) {
        moveTo(x, y)
        val mask = when (button) {
            "right" -> InputEvent.BUTTON3_DOWN_MASK
            "middle" -> InputEvent.BUTTON2_DOWN_MASK
            else -> InputEvent.BUTTON1_DOWN_MASK
        }
        repeat(count.coerceIn(1, 2)) { i ->
            if (i > 0) robot.delay(80)
            robot.mousePress(mask)
            robot.mouseRelease(mask)
        }
    }

    override suspend fun scroll(x: Int, y: Int, dy: Int) = withContext(Dispatchers.IO) {
        moveTo(x, y)
        robot.mouseWheel(dy)
    }

    override suspend fun type(text: String): Int {
        val clipboard = Toolkit.getDefaultToolkit().systemClipboard
        val saved: Transferable? = runCatching { clipboard.getContents(null) }.getOrNull()
        withContext(Dispatchers.IO) {
            clipboard.setContents(StringSelection(text), null)
            press(listOf(KeyEvent.VK_CONTROL, KeyEvent.VK_V))
        }
        // 붙여넣기가 끝날 때까지 기다린 뒤 원래 클립보드로 되돌린다.
        delay(300)
        if (saved != null) runCatching { clipboard.setContents(saved, null) }
        return text.length
    }

    override suspend fun key(keys: List<String>) = withContext(Dispatchers.IO) { press(keys.map(::keyCode)) }

    private fun press(codes: List<Int>) {
        val pressed = mutableListOf<Int>()
        try {
            for (code in codes) {
                robot.keyPress(code)
                pressed += code
            }
        } finally {
            pressed.asReversed().forEach(robot::keyRelease)
        }
    }

    private fun keyCode(name: String): Int = when (name) {
        "ctrl" -> KeyEvent.VK_CONTROL
        "alt" -> KeyEvent.VK_ALT
        "shift" -> KeyEvent.VK_SHIFT
        "win" -> KeyEvent.VK_WINDOWS
        "enter" -> KeyEvent.VK_ENTER
        "esc" -> KeyEvent.VK_ESCAPE
        "tab" -> KeyEvent.VK_TAB
        "backspace" -> KeyEvent.VK_BACK_SPACE
        "delete" -> KeyEvent.VK_DELETE
        "home" -> KeyEvent.VK_HOME
        "end" -> KeyEvent.VK_END
        "pageup" -> KeyEvent.VK_PAGE_UP
        "pagedown" -> KeyEvent.VK_PAGE_DOWN
        "up" -> KeyEvent.VK_UP
        "down" -> KeyEvent.VK_DOWN
        "left" -> KeyEvent.VK_LEFT
        "right" -> KeyEvent.VK_RIGHT
        "space" -> KeyEvent.VK_SPACE
        "hangul" -> KeyEvent.VK_KANA // Windows 한/영 키(VK_HANGUL = VK_KANA = 0x15)
        else -> when {
            name.length == 1 && name[0] in 'a'..'z' -> KeyEvent.VK_A + (name[0] - 'a')
            name.length == 1 && name[0] in '0'..'9' -> KeyEvent.VK_0 + (name[0] - '0')
            name.startsWith("f") && name.drop(1).toIntOrNull() in 1..12 -> KeyEvent.VK_F1 + name.drop(1).toInt() - 1
            else -> throw RemoteError("bad_args", "모르는 키: $name")
        }
    }

    private fun jpeg(image: BufferedImage): ByteArray {
        val writer = ImageIO.getImageWritersByFormatName("jpeg").next()
        val out = ByteArrayOutputStream()
        ImageIO.createImageOutputStream(out).use { stream ->
            writer.output = stream
            val param = writer.defaultWriteParam.apply {
                compressionMode = ImageWriteParam.MODE_EXPLICIT
                compressionQuality = 0.85f
            }
            writer.write(null, IIOImage(image, null, null), param)
            writer.dispose()
        }
        return out.toByteArray()
    }

    companion object {
        /** PNG가 이보다 크면 JPEG(품질 85)로 보낸다. 서버 한도는 한 프레임 4MB. */
        const val MAX_PNG_BYTES = 1_500_000
    }
}
