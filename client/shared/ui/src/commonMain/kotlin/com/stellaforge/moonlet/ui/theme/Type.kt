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
