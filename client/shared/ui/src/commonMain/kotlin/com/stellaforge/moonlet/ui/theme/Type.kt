package com.stellaforge.moonlet.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.runtime.Composable
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.ui.resources.Res
import com.stellaforge.moonlet.ui.resources.pretendard_bold
import com.stellaforge.moonlet.ui.resources.pretendard_regular
import com.stellaforge.moonlet.ui.resources.pretendard_semibold
import org.jetbrains.compose.resources.Font

/**
 * 글자: Material 3 크기·줄 높이 그대로, 글꼴만 Pretendard(사람 결정 UP-57·UP-59).
 * 바꾸는 크기는 가장 작은 label_small 하나(11 → 12sp). 굵기는 400·600·700만 넣었으므로 500(Medium)은 600으로 그린다.
 */
@Composable
internal fun moonletTypography(): Typography {
    val pretendard = FontFamily(
        Font(Res.font.pretendard_regular, FontWeight.Normal),
        Font(Res.font.pretendard_semibold, FontWeight.SemiBold),
        Font(Res.font.pretendard_bold, FontWeight.Bold),
    )
    val base = Typography()
    fun TextStyle.moonlet(): TextStyle = copy(
        fontFamily = pretendard,
        fontWeight = if (fontWeight == FontWeight.Medium) FontWeight.SemiBold else fontWeight,
    )
    return Typography(
        displayLarge = base.displayLarge.moonlet(),
        displayMedium = base.displayMedium.moonlet(),
        displaySmall = base.displaySmall.moonlet(),
        headlineLarge = base.headlineLarge.moonlet(),
        headlineMedium = base.headlineMedium.moonlet(),
        headlineSmall = base.headlineSmall.moonlet(),
        titleLarge = base.titleLarge.moonlet(),
        titleMedium = base.titleMedium.moonlet(),
        titleSmall = base.titleSmall.moonlet(),
        bodyLarge = base.bodyLarge.moonlet(),
        bodyMedium = base.bodyMedium.moonlet(),
        bodySmall = base.bodySmall.moonlet(),
        labelLarge = base.labelLarge.moonlet(),
        labelMedium = base.labelMedium.moonlet(),
        labelSmall = base.labelSmall.moonlet().copy(fontSize = 12.sp, lineHeight = 16.sp),
    )
}

private const val WORD_JOINER = '⁠'

private fun Char.isHangul(): Boolean = this in '가'..'힣' || this in 'ᄀ'..'ᇿ' || this in '㄰'..'㆏'

/**
 * 한글을 띄어쓰기 자리에서만 줄바꿈하게 한다(issue #151 — "로그아 / 웃" 끊김).
 * 한글은 글자마다 끊을 수 있어서, 한글이 낀 이어진 글자(한글·영문·숫자) 사이에 WORD JOINER(U+2060)를 넣어 묶는다.
 * Compose `LineBreak`의 단어 단위 설정(`WordBreak.Phrase`)은 Android에만 있고 데스크톱·iOS·웹(skiko)에는 없어서 이 방법을 쓴다.
 * 한 줄보다 긴 단어는 그리는 쪽이 글자 단위로 끊으므로 넘치지 않는다. 화면에 그릴 글에만 쓴다(입력칸 값에는 쓰지 않는다).
 */
fun String.keepWords(): String {
    if (none { it.isHangul() }) return this
    val out = StringBuilder(length + length / 2)
    for (i in indices) {
        val c = this[i]
        if (i > 0) {
            val p = this[i - 1]
            if (p.isLetterOrDigit() && c.isLetterOrDigit() && (p.isHangul() || c.isHangul())) out.append(WORD_JOINER)
        }
        out.append(c)
    }
    return out.toString()
}
