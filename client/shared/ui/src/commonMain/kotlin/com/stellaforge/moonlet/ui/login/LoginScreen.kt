package com.stellaforge.moonlet.ui.login

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.MoonletCore
import com.stellaforge.moonlet.core.auth.SessionState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.moonletButtonColors
import kotlinx.coroutines.launch

@Composable
internal fun LoginScreen(core: MoonletCore, state: SessionState.SignedOut) {
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    fun run(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch { try { block() } finally { busy = false } }
    }

    Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
        Column(
            Modifier.widthIn(max = 360.dp).fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text("Moonlet", style = MaterialTheme.typography.displayMedium, color = MaterialTheme.colorScheme.primary)
            Text(
                "초대받은 가족만 탑승할 수 있어요",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            if (state.googleAvailable) {
                Button(onClick = { run { core.session.signInWithGoogle() } }, enabled = !busy, modifier = Modifier.fillMaxWidth(), colors = moonletButtonColors()) {
                    Text("Google로 로그인")
                }
            }

            if (state.serverConfig?.devAuth == true) {
                DevLogin(enabled = !busy, onSubmit = { email -> run { core.session.signInDev(email) } })
            }

            if (state.serverConfig == null) {
                OutlinedButton(onClick = { run { core.session.restore() } }, enabled = !busy) { Text("다시 연결") }
            }

            state.error?.let {
                Text(it, color = MoonletTheme.colors.danger, textAlign = TextAlign.Center)
            }
        }
    }
}

@Composable
private fun DevLogin(enabled: Boolean, onSubmit: (String) -> Unit) {
    var email by rememberSaveable { mutableStateOf("") }
    HorizontalDivider()
    Text("개발용 로그인", style = MaterialTheme.typography.labelLarge, color = MoonletTheme.colors.warning)
    OutlinedTextField(
        value = email,
        onValueChange = { email = it },
        label = { Text("초대된 이메일") },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
        modifier = Modifier.fillMaxWidth(),
    )
    OutlinedButton(onClick = { onSubmit(email) }, enabled = enabled && email.isNotBlank(), modifier = Modifier.fillMaxWidth()) {
        Text("이메일로 로그인")
    }
}
