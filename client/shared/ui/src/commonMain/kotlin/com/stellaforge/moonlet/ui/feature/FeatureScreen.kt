package com.stellaforge.moonlet.ui.feature

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.data.FeatureRepository
import com.stellaforge.moonlet.core.model.FeatureContent
import com.stellaforge.moonlet.core.model.Menu
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenViewModel

internal class FeatureViewModel(private val repo: FeatureRepository, private val key: String) : ScreenViewModel() {
    var content by mutableStateOf<FeatureContent?>(null)
        private set

    init {
        load()
    }

    fun load() = launch { content = repo.content(key) }
}

/** 더미 기능 화면. 실제 기능을 만들면 Shell의 Destination에 전용 화면을 연결한다. */
@Composable
internal fun FeatureScreen(core: MoonletCore, menu: Menu) {
    val vm = viewModel(key = "feature:${menu.key}") { FeatureViewModel(core.features, menu.key) }
    ScreenScaffold(menu.title, vm.loading, vm.error, onRefresh = vm::load) {
        vm.content?.let {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(20.dp)) {
                    Text(it.title, style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary)
                    Text(it.body, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp))
                }
            }
        }
    }
}
