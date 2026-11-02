package com.stellaforge.moonlet.ui.sdui

import android.os.Build

/** Android 13(API 33)부터 시스템이 복사 표시를 띄운다. */
internal actual val systemShowsCopyNotice: Boolean = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
