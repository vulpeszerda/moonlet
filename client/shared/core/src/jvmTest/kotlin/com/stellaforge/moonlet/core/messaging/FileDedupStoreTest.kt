package com.stellaforge.moonlet.core.messaging

import kotlinx.coroutines.test.runTest
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse

class FileDedupStoreTest {
    @Test
    fun persistsAcrossInstances() = runTest {
        val dir = Files.createTempDirectory("moonlet-dedup")
        val path = dir.resolve("nested/dedup.ring").toString()

        MessageDeduplicator(FileDedupStore(path), capacity = 2).apply {
            markIfNew("a"); markIfNew("b"); markIfNew("c")
        }
        assertEquals(listOf("b", "c"), FileDedupStore(path).load())
        assertFalse(MessageDeduplicator(FileDedupStore(path), capacity = 2).markIfNew("c"))
    }
}
