package com.stellaforge.moonlet.ui

import coil3.PlatformContext
import coil3.network.CacheStrategy
import coil3.network.NetworkHeaders
import coil3.network.NetworkRequest
import coil3.network.NetworkResponse
import coil3.request.Options
import kotlinx.coroutines.runBlocking
import kotlin.test.Test
import kotlin.test.assertNotNull
import kotlin.test.assertSame

/** 이미지 로더가 서버의 Cache-Control을 지킨다: 미디어 스튜디오 비공개 기록(no-store)은 디스크 캐시에 쓰지 않는다(설계 AR-19 3.4). */
class ImageCacheTest {
    private fun write(cacheControl: String) = runBlocking {
        val response = NetworkResponse(
            code = 200,
            requestMillis = 0,
            responseMillis = 1,
            headers = NetworkHeaders.Builder().set("Cache-Control", cacheControl).set("Content-Type", "image/jpeg").build(),
        )
        imageCacheStrategy().write(null, NetworkRequest("https://moonlet.example/api/studio/file?s=1"), response, Options(PlatformContext.INSTANCE))
    }

    @Test
    fun privateStudioFileIsNotWrittenToDisk() {
        // 서버 routers/studio.py가 nsfw 응답에 붙이는 머리 그대로
        assertSame(CacheStrategy.WriteResult.DISABLED, write("private, no-store"))
    }

    @Test
    fun familyStudioFileIsStillCached() {
        // sfw 응답(private, max-age=3600)과 tf 첨부는 지금처럼 디스크에 남아 다시 받지 않는다
        assertNotNull(write("private, max-age=3600").response)
    }
}
