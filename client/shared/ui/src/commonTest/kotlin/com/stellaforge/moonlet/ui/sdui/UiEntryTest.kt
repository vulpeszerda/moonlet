package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.ui.UiScreen
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertSame

class UiEntryTest {
    private fun field(id: String, value: String) = buildJsonObject {
        put("type", "text_field")
        put("id", id)
        put("value", value)
    }

    private fun screen(vararg body: Pair<String, String>) =
        UiScreen(route = "r", title = "t", body = body.map { (id, value) -> field(id, value) })

    @Test
    fun sameResponseKeepsScreenInstance() {
        val entry = UiEntry("r", emptyMap())
        val first = screen("a" to "1")
        entry.show(first, keepEdits = true)
        entry.show(screen("a" to "1"), keepEdits = true)
        assertSame(first, entry.screen)
        assertEquals(JsonPrimitive("1"), entry.form["a"])
    }

    @Test
    fun refreshKeepsEditsAndDropsRemovedInputs() {
        val entry = UiEntry("r", emptyMap())
        entry.show(screen("a" to "1", "b" to "2"), keepEdits = false)
        entry.form["a"] = JsonPrimitive("쓰던 글")
        entry.dirty += "a"

        entry.show(screen("a" to "1"), keepEdits = true)

        assertEquals(JsonPrimitive("쓰던 글"), entry.form["a"])
        assertFalse("b" in entry.form)
    }

    @Test
    fun navigateResetsEdits() {
        val entry = UiEntry("r", emptyMap())
        entry.show(screen("a" to "1"), keepEdits = false)
        entry.form["a"] = JsonPrimitive("쓰던 글")
        entry.dirty += "a"

        entry.show(screen("a" to "1"), keepEdits = false)

        assertEquals(JsonPrimitive("1"), entry.form["a"])
        assertFalse("a" in entry.dirty)
    }
}
