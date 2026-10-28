package com.stellaforge.moonlet.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import kotlinx.coroutines.launch

/** 로딩·에러 상태를 공통으로 다루는 화면용 ViewModel. */
abstract class ScreenViewModel : ViewModel() {
    var loading by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        protected set

    protected fun launch(block: suspend () -> Unit) {
        viewModelScope.launch {
            loading = true
            error = null
            try {
                block()
            } catch (e: ApiException) {
                error = e.message
            } finally {
                loading = false
            }
        }
    }

    fun dismissError() {
        error = null
    }
}

/**
 * 좁은 화면(폰)의 상단 바. 하위 화면이 열려 있으면 메뉴 버튼 자리에 뒤로 가기와 화면 제목을 띄운다.
 * 넓은 화면(상단 바 없음)에서는 제공되지 않아 null이고, 그때는 화면 머리에 뒤로 가기를 그린다.
 */
class TopBarState {
    var title by mutableStateOf<String?>(null)
    var onBack by mutableStateOf<(() -> Unit)?>(null)
    var onRefresh by mutableStateOf<(() -> Unit)?>(null)
    var loading by mutableStateOf(false)
}

val LocalTopBar = staticCompositionLocalOf<TopBarState?> { null }

@Composable
fun ScreenScaffold(
    title: String,
    loading: Boolean,
    error: String?,
    onRefresh: () -> Unit,
    onBack: (() -> Unit)? = null,
    actions: (@Composable () -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    val topBar = LocalTopBar.current
    // 상단 바가 있으면 뒤로 가기·제목을 그쪽에 맡긴다(화면을 떠나면 원래대로).
    if (topBar != null) {
        DisposableEffect(topBar, onBack, title, onRefresh) {
            topBar.onBack = onBack
            topBar.title = if (onBack != null) title else null
            topBar.onRefresh = if (onBack != null) onRefresh else null
            onDispose {
                topBar.onBack = null
                topBar.title = null
                topBar.onRefresh = null
                topBar.loading = false
            }
        }
        // 컴포지션 중에 다른 상태를 바로 쓰지 않도록 SideEffect로 넘긴다.
        SideEffect { topBar.loading = onBack != null && loading }
    }
    val backInTopBar = topBar != null && onBack != null
    Column(Modifier.fillMaxSize().padding(horizontal = 20.dp, vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        // 하위 화면(폰)은 제목·뒤로 가기·새로고침이 상단 바에 있으니, 화면 고유 동작이 없으면 머리 줄을 그리지 않는다.
        if (!backInTopBar || actions != null) Row(verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null && topBar == null) {
                // 아이콘을 본문 왼쪽 선에 맞춘다(IconButton 안쪽 여백만큼 당김).
                IconButton(onClick = onBack, modifier = Modifier.offset(x = (-12).dp)) {
                    Icon(MoonletIcons.Back, contentDescription = "뒤로")
                }
            }
            Text(
                if (backInTopBar) "" else title,
                style = MaterialTheme.typography.headlineSmall,
                modifier = Modifier.weight(1f),
            )
            if (!backInTopBar) {
                if (loading) CircularProgressIndicator(Modifier.padding(8.dp).padding(end = 4.dp), strokeWidth = 2.dp)
                IconButton(onClick = onRefresh) { Icon(MoonletIcons.Refresh, contentDescription = "새로고침") }
            }
            actions?.invoke()
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        Box(Modifier.fillMaxWidth().weight(1f)) { content() }
    }
}

@Composable
fun Badge(text: String, color: Color = MaterialTheme.colorScheme.secondaryContainer) {
    Surface(color = color, shape = MaterialTheme.shapes.small) {
        Text(text, style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp))
    }
}
