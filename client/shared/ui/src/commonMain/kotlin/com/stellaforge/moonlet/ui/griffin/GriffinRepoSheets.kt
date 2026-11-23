package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.RepoLine
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.chat.SheetCard
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.keepWords
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/*
 * 레포 관리 화면을 걷고 그 일을 시트로(집주인 지시 LEADER-791, UX-162): 레포 추가 시트 · 새 세션 레포 고르기 시트.
 * 동작은 전용 길이다(DV-957): 추가 `POST /api/cc/repos` · 빼기 `DELETE /api/cc/repos/{id}`. 옛 SDUI 액션(admin.cc/repos add·delete)은 옛 앱이 쓴다.
 */

/** 레포 관리 route. 화면은 옛 앱·옛 링크가 쓰고, 이 앱은 add=1로 여는 것을 레포 추가 시트로 가로챈다([opensRepoAdd]). */
internal const val GRIFFIN_REPOS_ROUTE = "admin.cc/repos"

/** 레포 추가: 등록하고 받은 레포를 저장소에 바로 얹는다(다시 받지 않는다, DV-957) → (알림 글, 레포 id). 거절이면 [ApiException]. */
internal fun interface RepoAdder {
    suspend fun add(path: String, name: String): Pair<String?, String>
}

/** 화면 스택이 주는 [RepoAdder]. 없으면(시험·옛 틀) add=1도 지금처럼 레포 관리 화면을 연다. */
internal val LocalReposAction = staticCompositionLocalOf<RepoAdder?> { null }

/** 그리핀 창구로 등록하고 [store]에 얹는 [RepoAdder]. */
internal fun repoAdder(repo: ChatRepository, store: GriffinData?) = RepoAdder { path, name ->
    val got = repo.addRepo(path, name)
    store?.addRepo(got.repo)
    got.toast to got.repo.id
}

/**
 * 레포 추가를 여는 do인가(서버 cc_view.repo_add — [+ 레포 추가]·새 세션 [레포 추가]·예약 빈 화면 [레포 추가]).
 * 서버는 옛 앱도 받는 레포 관리 route(add=1)를 주고, 이 앱만 시트로 연다 — 옛 앱은 그대로 레포 관리 화면의 '레포 추가' 칸으로 간다.
 */
internal fun ChatDo.opensRepoAdd(): Boolean = route == GRIFFIN_REPOS_ROUTE && params["add"] == "1"

/** 레포 관리 화면 안내 글(서버 repos_page intro와 같다). */
internal const val REPO_ADD_INTRO = "세션을 열 폴더를 등록해요. 홈 폴더 아래만 되고 ~/로 시작해 적어도 돼요. ~/srv 아래(운영 배포 클론)는 안 돼요. " +
    "git 레포가 아닌 폴더는 worktree 없이 그 폴더에 바로 써요."

/**
 * 레포 추가 시트(UX-162 4절): 안내 · '폴더 경로' 칸(열자마자 포커스·키보드) · 이름 칸 · [추가] = [RepoAdder](`POST /api/cc/repos`).
 * 성공하면 시트를 닫고 서버 알림·레포 id를 [onAdded]로(화면이 스낵바로 띄운다 — 레포는 저장소에 이미 얹혔다). 실패하면 시트를 두고 쓴 글 그대로,
 * 서버 이유를 경로 칸 아래 오류 글로 — 시트 뒤 스낵바는 가려진다. 폴더가 있는지·홈 아래인지는 서버만 알아 응답을 기다린다(UX-162 그대로).
 */
@Composable
internal fun RepoAddSheet(action: RepoAdder, onClose: () -> Unit, onAdded: (String?, String?) -> Unit) {
    var path by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val focus = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    LaunchedEffect(Unit) {
        withFrameNanos {} // 칸이 자리를 잡은 뒤에 포커스한다(첫 구성 때는 아직 붙지 않았다 — 레포 관리 add=1과 같다)
        focus.requestFocus()
        keyboard?.show()
    }
    val add = {
        if (!busy) {
            busy = true
            scope.launch {
                try {
                    val (message, rid) = action.add(path, name)
                    onAdded(message, rid)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiException) {
                    error = e.message.ifBlank { "레포를 추가하지 못했어요. 다시 해 주세요" }
                } finally {
                    busy = false
                }
            }
        }
    }
    BottomSheet(onClose) {
        SheetFrame("레포 추가", onClose) {
            Text(REPO_ADD_INTRO.keepWords(), style = MaterialTheme.typography.bodySmall, color = MoonletTheme.colors.textMuted)
            MoonletCard(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                    OutlinedTextField(path, { path = it; error = null },
                        Modifier.fillMaxWidth().focusRequester(focus).testTag("repos-path"),
                        label = { Text("폴더 경로") }, placeholder = { Text("~/workspace/moonlet") }, singleLine = true,
                        isError = error != null, supportingText = error?.let { e -> { Text(e, modifier = Modifier.testTag("repos-error")) } })
                    OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth().testTag("repos-name"),
                        label = { Text("이름(비우면 폴더 이름)") }, singleLine = true)
                    MoonletButton("추가", { add() }, icon = MoonletIcons.named("add"), loading = busy, modifier = Modifier.testTag("repos-add"))
                }
            }
        }
    }
}

/**
 * 새 세션의 레포 줄(UX-162 2절) — 새 대화 "모델" 줄([ModelLineCard])과 같은 모양: 폴더 · 레포 · 이름 · 경로 + [바꾸기].
 */
@Composable
internal fun RepoLineCard(line: RepoLine, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    MoonletCard(Modifier.fillMaxWidth().testTag("new-repo")) {
        ListRow(line.name, supporting = line.path, overline = "레포",
            leading = { Icon(MoonletIcons.Folder, contentDescription = null, tint = c.textMuted) },
            trailing = { Text("바꾸기", style = MaterialTheme.typography.labelLarge, color = c.accent) },
            onClick = onClick)
    }
}

/** 레포 고르기 시트: 레포마다 한 줄(폴더 · 이름 · 경로), 지금 레포에 체크(모델 시트와 같다). 고르면 닫고 [onPick]. */
@Composable
internal fun RepoPickSheet(line: RepoLine, onClose: () -> Unit, onPick: (String) -> Unit) {
    val c = MoonletTheme.colors
    BottomSheet(onClose) {
        SheetFrame("레포", onClose) {
            SheetCard {
                line.items.forEach { r ->
                    ListRow(r.name, supporting = r.path,
                        leading = { Icon(MoonletIcons.Folder, contentDescription = null, tint = c.text) },
                        trailing = if (r.id == line.id) ({ Icon(MoonletIcons.Check, contentDescription = "지금", tint = c.accent) }) else null,
                        onClick = { onClose(); onPick(r.id) },
                        modifier = Modifier.testTag("repo-pick-${r.id}"))
                }
            }
        }
    }
}
