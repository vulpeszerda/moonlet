package com.stellaforge.moonlet.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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

@Composable
fun ScreenScaffold(
    title: String,
    loading: Boolean,
    error: String?,
    onRefresh: () -> Unit,
    navigation: (@Composable () -> Unit)? = null,
    actions: @Composable () -> Unit = {},
    content: @Composable () -> Unit,
) {
    Column(Modifier.fillMaxSize().padding(horizontal = 20.dp, vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            navigation?.invoke()
            Text(title, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
            if (loading) CircularProgressIndicator(Modifier.padding(8.dp).padding(end = 4.dp), strokeWidth = 2.dp)
            IconButton(onClick = onRefresh) { Icon(MoonletIcons.Refresh, contentDescription = "새로고침") }
            actions()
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
