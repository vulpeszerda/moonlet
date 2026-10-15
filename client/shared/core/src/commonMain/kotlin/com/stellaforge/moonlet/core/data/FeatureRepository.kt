package com.stellaforge.moonlet.core.data

import com.stellaforge.moonlet.core.model.FeatureContent
import com.stellaforge.moonlet.core.network.MoonletApi

/** 더미 기능 화면의 내용. 실제 기능이 생기면 기능별 리포지토리로 분리한다. */
class FeatureRepository(private val api: MoonletApi) {
    suspend fun content(key: String): FeatureContent = api.feature(key)
}
