package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable

/** iOS는 아직 사진 고르기가 없다 — image_picker는 fallback을 그린다. */
@Composable
internal actual fun rememberImagePicker(max: Int, anyFile: Boolean, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? = null
