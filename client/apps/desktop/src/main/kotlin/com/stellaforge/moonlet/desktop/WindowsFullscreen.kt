package com.stellaforge.moonlet.desktop

import java.awt.Point
import java.awt.Rectangle
import java.awt.Window
import javax.swing.RootPaneContainer

/**
 * Windows 전체화면에서 그리는 자리를 화면 끝까지 넓힌다(issue #1107).
 *
 * 제목 줄을 앱이 그리게 한 창(JetBrains Runtime 사용자 정의 제목 표시줄, DV-658)은 전체화면이어도
 * 왼쪽·오른쪽·아래에 OS의 보이지 않는 크기 조절 테두리(약 7~8픽셀)가 남는다.
 * 창은 화면 크기인데 그리는 자리는 그 테두리만큼 안쪽이라, 틈으로 뒤 창·작업 표시줄이 비쳤다.
 * Windows가 최대화한 창을 화면 밖으로 테두리만큼 내미는 것처럼, 창을 그 틈만큼 화면 밖으로 넓힌다.
 * 전체화면에서 나오면 AWT가 전체화면 전 창 위치·크기로 되돌린다.
 *
 * 창 크기를 바꿔 청했으면 그 값을 돌려준다. 이미 덮었거나, 앞서 청한 값([asked])과 같으면(OS가 받아 주지 않음) 아무것도 않고 null.
 */
internal fun coverScreen(window: Window, asked: Rectangle? = null): Rectangle? {
    val content = (window as? RootPaneContainer)?.contentPane ?: return null
    if (!window.isShowing || !content.isShowing) return null
    val screen = window.graphicsConfiguration?.bounds ?: return null
    val at: Point = content.locationOnScreen
    val next = coverScreenBounds(window.bounds, Rectangle(at.x, at.y, content.width, content.height), screen)
    if (next == window.bounds || next == asked) return null
    window.bounds = next
    return next
}

/**
 * 그리는 자리([content], 화면 좌표)가 [screen]을 꼭 덮도록 창([window]) 위치·크기를 고친 값.
 * 그리는 자리가 이미 화면을 덮으면 [window] 그대로.
 */
internal fun coverScreenBounds(window: Rectangle, content: Rectangle, screen: Rectangle): Rectangle {
    val left = content.x - screen.x
    val top = content.y - screen.y
    val right = (screen.x + screen.width) - (content.x + content.width)
    val bottom = (screen.y + screen.height) - (content.y + content.height)
    return Rectangle(window.x - left, window.y - top, window.width + left + right, window.height + top + bottom)
}
