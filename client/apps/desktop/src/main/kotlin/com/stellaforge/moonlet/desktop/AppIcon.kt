package com.stellaforge.moonlet.desktop

import androidx.compose.ui.graphics.painter.BitmapPainter
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.graphics.toComposeImageBitmap
import java.awt.Taskbar
import java.awt.image.BufferedImage
import javax.imageio.ImageIO

/**
 * Moonlet 앱 아이콘(빌드가 그린 `moonlet-icon.png`, build.gradle.kts `moonletIcons`).
 * 창 아이콘을 안 주면 Windows 작업 표시줄에 실행 환경의 기본 아이콘(JetBrains Runtime의 'JB')이 뜬다(DV-687).
 */
internal val MoonletAppIconImage: BufferedImage? by lazy {
    IconAnchor::class.java.getResourceAsStream("/moonlet-icon.png")?.use(ImageIO::read)
}

internal val MoonletAppIcon: Painter? by lazy { MoonletAppIconImage?.let { BitmapPainter(it.toComposeImageBitmap()) } }

/** macOS Dock 아이콘. 패키지한 앱은 .icns가 맡고, 패키지 없이 돌릴 때(run)도 Java 기본 아이콘 대신 이것을 쓴다. */
internal fun setDockIcon() {
    val image = MoonletAppIconImage ?: return
    runCatching {
        if (Taskbar.isTaskbarSupported() && Taskbar.getTaskbar().isSupported(Taskbar.Feature.ICON_IMAGE)) {
            Taskbar.getTaskbar().iconImage = image
        }
    }
}

private object IconAnchor
