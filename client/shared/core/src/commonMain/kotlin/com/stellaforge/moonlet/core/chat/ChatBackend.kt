package com.stellaforge.moonlet.core.chat

import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.StagedFile
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/**
 * 채팅 화면 하나가 그 기능의 서버와 이야기하는 계약(#584). 공통 채팅 상태(대화 받기·보내기·다시 보내기·첨부·초안)는 이것만 부르고
 * 그리핀 route·tf 모델·브랜치 같은 기능 사정은 모른다. 기능마다 adapter가 이 계약을 채운다 — 그리핀은
 * [com.stellaforge.moonlet.core.griffin.GriffinRepository]가 그대로 adapter다.
 *
 * 대화 형식은 지금 서버 대화 데이터([GriffinView] — 타임라인 줄·입력창 모양)를 그대로 쓴다. 기능 차이(입력창 [+]·도구 칩·대기열·중지·카드 동작)는
 * 서버가 그 데이터로 내려주니, 공통 상태에 기능 이름별 조건문을 두지 않는다. 실제 권한 검증은 서버가 한다.
 */
interface ChatBackend {
    /** 이 기능·대상 — 기기에 두는 초안·대화 기억의 이름이 된다. 같은 sid라도 공간이 다르면 다른 세션이다. */
    val space: ChatSpace

    /** 대화 한 화면. [since]를 주면(앞서 받은 [GriffinView.seq]) 대화 줄은 바뀐 것만 온다. */
    suspend fun view(sid: Int, pages: Int, since: Int? = null): GriffinView

    /**
     * [since]와 함께 가진 줄의 지문([GriffinView.have])을 주면 지금 턴 줄도 같은 것은 [com.stellaforge.moonlet.core.griffin.ChatItem.same]으로 온다
     * (SDUI 지문 방식, LEADER-880). 지문을 모르는 adapter는 [since]만으로.
     */
    suspend fun view(sid: Int, pages: Int, since: Int?, have: List<String>): GriffinView = view(sid, pages, since)

    /** 서버가 데이터에 실어 준 동작(op) 하나 — 카드 버튼·메뉴·대기 글 취소 등. */
    suspend fun op(sid: Int, name: String, args: JsonObject): OpResult

    /** 내 말 하나 보내기. 서버는 같은 [ChatMessage.cid]를 한 번만 받는다. 기본은 서버 채팅 액션 send. */
    suspend fun send(sid: Int, message: ChatMessage) {
        op(sid, "send", message.toArgs())
    }

    /** 붙인 파일(또는 그 조각 하나)을 맡긴다. 못 받았으면 null. 기본은 서버 채팅 액션 upload. */
    suspend fun upload(sid: Int, file: JsonObject): StagedFile? = op(sid, "upload", buildJsonObject { put("file", file) }).file

    /**
     * 세션 목록 한 화면([GriffinList] — 줄·줄 [⋮]·밀기·떠 있는 버튼). [params]는 그 기능이 정한 거르기(그리핀은 r·b·archive·소속), [q]는 대화 내용 찾기.
     * 줄 동작은 [op]로 간다. 기본은 목록이 없는 기능(꺼짐).
     */
    suspend fun list(params: Map<String, String>, q: String = ""): GriffinList = GriffinList(off = true)
}

/** 보낼 내 말: 다시 보내기에도 같은 [cid] · 글 · 맡긴 파일. */
data class ChatMessage(val cid: String, val text: String, val files: List<ChatFileRef> = emptyList())

/** 맡겨 둔 파일 하나(맡긴 id · 이름 · 형식). */
data class ChatFileRef(val fileId: String, val name: String, val mime: String)

/** 서버 채팅 액션 send의 인자 꼴. */
fun ChatMessage.toArgs(): JsonObject = buildJsonObject {
    put("cid", JsonPrimitive(cid))
    put("text", JsonPrimitive(text))
    put("files", JsonArray(files.map { f ->
        buildJsonObject { put("file_id", JsonPrimitive(f.fileId)); put("name", JsonPrimitive(f.name)); put("mime", JsonPrimitive(f.mime)) }
    }))
}
