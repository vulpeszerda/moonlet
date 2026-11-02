package com.stellaforge.moonlet.ui.sdui

/**
 * 이 기기가 복사할 때 스스로 알림을 띄우는지. Android 13(API 33)부터 시스템이 복사 표시를 띄우고 앱이 끌 수 없어서,
 * 그 기기에서는 Moonlet 스낵바를 빼 알림을 하나만 남긴다(집주인 지시, UP-155 · DV-231 선택지 A).
 */
internal expect val systemShowsCopyNotice: Boolean

/** 복사 뒤 Moonlet이 띄울 안내. 시스템이 이미 알려 주면 null. */
internal fun copyNotice(message: String?, systemShows: Boolean = systemShowsCopyNotice): String? =
    message.takeUnless { systemShows }
