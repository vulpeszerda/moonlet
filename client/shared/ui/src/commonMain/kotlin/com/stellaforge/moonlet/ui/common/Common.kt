package com.stellaforge.moonlet.ui.common

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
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
 * 좁은 화면(폰)의 상단 바 상태. 화면 위 고정 영역은 이 상단 바 하나뿐이다 — 화면(ScreenScaffold)이
 * 제목·뒤로 가기·새로고침·화면 고유 동작을 여기에 올리고, 그 아래에 고정된 제목·버튼 줄을 따로 두지 않는다.
 * 넓은 화면(상단 바 없음)에서는 제공되지 않아 null이고, 그때는 화면 머리 한 줄에 같은 것을 그린다.
 */
class TopBarState {
    var title by mutableStateOf<String?>(null)
    var onBack by mutableStateOf<(() -> Unit)?>(null)
    var onRefresh by mutableStateOf<(() -> Unit)?>(null)
    var loading by mutableStateOf(false)
    var actions by mutableStateOf<(@Composable () -> Unit)?>(null)
    /** 제목을 누르면 할 일(예: tf 티켓 번호 복사, moonlet #163). 없으면 제목은 누를 수 없다. */
    var onTitleClick by mutableStateOf<(() -> Unit)?>(null)
}

val LocalTopBar = staticCompositionLocalOf<TopBarState?> { null }

/** 폰 상단 바. 화면이 올린 제목·동작을 그리고, 아무 화면도 올리지 않았으면 [fallbackTitle](없으면 Moonlet)을 띄운다. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MoonletTopBar(state: TopBarState, fallbackTitle: String? = null, fallbackBack: (() -> Unit)? = null) {
    val c = MoonletTheme.colors
    TopAppBar(
        title = {
            val title = state.title ?: fallbackTitle
            if (title != null) Text(title, Modifier.titleClick(state.onTitleClick), maxLines = 1, overflow = TextOverflow.Ellipsis)
            else Text("Moonlet", color = c.accent, fontWeight = FontWeight.Bold)
        },
        navigationIcon = {
            (state.onBack ?: fallbackBack)?.let { back ->
                IconButton(onClick = back) { Icon(MoonletIcons.Back, contentDescription = "뒤로") }
            }
        },
        actions = {
            state.onRefresh?.let { refresh ->
                if (state.loading) CircularProgressIndicator(Modifier.padding(8.dp).size(20.dp), strokeWidth = 2.dp)
                IconButton(onClick = refresh) { Icon(MoonletIcons.Refresh, contentDescription = "새로고침") }
            }
            state.actions?.invoke()
        },
        colors = TopAppBarDefaults.topAppBarColors(containerColor = c.bg, titleContentColor = c.text),
    )
}

/**
 * 화면 틀. 제목·새로고침·[actions](화면 고유 버튼)는 폰에서는 상단 바에 올리고 본문 위에 따로 줄을 두지 않는다.
 * 상단 바가 없는 넓은 화면에서만 본문 머리에 한 줄로 그린다. [onTitleClick]이 있으면 그 제목을 누를 수 있다.
 */
@Composable
fun ScreenScaffold(
    title: String,
    loading: Boolean,
    error: String?,
    onRefresh: () -> Unit,
    onBack: (() -> Unit)? = null,
    actions: (@Composable () -> Unit)? = null,
    onTitleClick: (() -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    val topBar = LocalTopBar.current
    if (topBar != null) {
        // 상단 바에 제목·뒤로 가기·새로고침·동작을 올린다(화면을 떠나면 원래대로).
        // 동작은 매번 새 람다라, 상단 바에는 늘 최신 것을 부르는 고정 람다를 둔다.
        val currentActions by rememberUpdatedState(actions)
        val currentTitleClick by rememberUpdatedState(onTitleClick)
        val hasActions = actions != null
        val hasTitleClick = onTitleClick != null
        DisposableEffect(topBar, onBack, title, onRefresh, hasActions, hasTitleClick) {
            topBar.onBack = onBack
            topBar.title = title
            topBar.onRefresh = onRefresh
            topBar.actions = if (hasActions) ({ currentActions?.invoke() }) else null
            topBar.onTitleClick = if (hasTitleClick) ({ currentTitleClick?.invoke() }) else null
            onDispose {
                topBar.onBack = null
                topBar.title = null
                topBar.onRefresh = null
                topBar.actions = null
                topBar.onTitleClick = null
                topBar.loading = false
            }
        }
        // 컴포지션 중에 다른 상태를 바로 쓰지 않도록 SideEffect로 넘긴다.
        SideEffect { topBar.loading = loading }
    }
    // 위·아래 여백은 바깥에 두지 않는다. 바깥에 두면 상단 바 아래·하단 막대 위에 스크롤 안 되는 빈 띠가 생긴다(#172).
    // 본문은 스크롤 안쪽에 [ScreenContentPadding]을 준다.
    Column(Modifier.fillMaxSize().padding(horizontal = 20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (topBar == null) Row(Modifier.padding(top = ScreenEdge), verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) {
                // 아이콘을 본문 왼쪽 선에 맞춘다(IconButton 안쪽 여백만큼 당김).
                IconButton(onClick = onBack, modifier = Modifier.offset(x = (-12).dp)) {
                    Icon(MoonletIcons.Back, contentDescription = "뒤로")
                }
            }
            Box(Modifier.weight(1f)) { Text(title, Modifier.titleClick(onTitleClick), style = MaterialTheme.typography.headlineSmall) }
            if (loading) CircularProgressIndicator(Modifier.padding(8.dp).padding(end = 4.dp), strokeWidth = 2.dp)
            IconButton(onClick = onRefresh) { Icon(MoonletIcons.Refresh, contentDescription = "새로고침") }
            actions?.invoke()
        }
        error?.let { Text(it, Modifier.padding(top = if (topBar == null) 0.dp else ScreenEdge), color = MoonletTheme.colors.danger) }
        Box(Modifier.fillMaxWidth().weight(1f)) { content() }
    }
}

private val ScreenEdge = 16.dp

/** [ScreenScaffold] 본문의 위·아래 여백. 스크롤 목록의 contentPadding(또는 스크롤 안쪽 padding)으로 준다. */
val ScreenContentPadding = PaddingValues(vertical = ScreenEdge)

/** 제목 누르기. 크기·여백은 그대로 두고 누르는 동작만 더한다(상단 바 높이가 바뀌지 않게). */
private fun Modifier.titleClick(onClick: (() -> Unit)?): Modifier = if (onClick != null) clickable(onClick = onClick) else this
