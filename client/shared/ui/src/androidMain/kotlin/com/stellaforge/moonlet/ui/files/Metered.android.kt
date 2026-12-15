package com.stellaforge.moonlet.ui.files

import android.content.Context
import android.net.ConnectivityManager
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext

@Composable
internal actual fun rememberMeteredCheck(): () -> Boolean {
    val context = LocalContext.current.applicationContext
    return remember(context) {
        {
            runCatching { (context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager).isActiveNetworkMetered }
                .getOrDefault(true)
        }
    }
}
