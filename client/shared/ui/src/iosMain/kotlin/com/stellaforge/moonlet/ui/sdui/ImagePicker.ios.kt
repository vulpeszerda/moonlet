package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.Composable

/** iOS는 아직 사진 고르기가 없다 — image_picker는 fallback을 그린다. */
@Composable
internal actual fun rememberImagePicker(max: Int, anyFile: Boolean, video: Boolean, onPicked: (List<PickedImage>) -> Unit): (() -> Unit)? = null

/** iOS는 아직 카메라가 없다. */
@Composable
internal actual fun rememberCamera(video: Boolean, onTaken: (PickedImage) -> Unit): (() -> Unit)? = null
