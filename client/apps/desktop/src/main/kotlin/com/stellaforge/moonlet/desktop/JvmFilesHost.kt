package com.stellaforge.moonlet.desktop

import com.stellaforge.moonlet.core.remote.RemoteDiskUsage
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFileList
import com.stellaforge.moonlet.core.remote.RemoteFileRoots
import com.stellaforge.moonlet.core.remote.RemoteFileWriter
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import com.stellaforge.moonlet.core.remote.NetCard
import com.stellaforge.moonlet.core.remote.pickNetwork
import com.sun.jna.platform.win32.Kernel32
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.awt.Desktop
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.URLConnection
import java.nio.ByteBuffer
import java.nio.channels.FileChannel
import java.nio.file.AccessDeniedException
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.DirectoryNotEmptyException
import java.nio.file.FileAlreadyExistsException
import java.nio.file.Files
import java.nio.file.LinkOption
import java.nio.file.NoSuchFileException
import java.nio.file.NotDirectoryException
import java.nio.file.Path
import java.nio.file.Paths
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.nio.file.attribute.BasicFileAttributeView
import java.nio.file.attribute.BasicFileAttributes
import java.security.MessageDigest
import javax.imageio.ImageIO

/**
 * 파일 탐색기의 기기 쪽(설계 AR-51 3-2) — 맥·Windows 공용 `java.nio.file`.
 * 지우기는 휴지통만(`Desktop.moveToTrash`). Windows는 휴지통이 없는 드라이브(이동식·네트워크)에서 휴지통 지우기가
 * 영구 삭제가 되므로, 고정 디스크(`DRIVE_FIXED`)가 아니면 `no_trash`로 거절한다. 휴지통에 못 넣으면 그대로 `no_trash`.
 * 올리기는 `<이름>.moonlet-part`에 쓰고 다 받으면 이름을 바꾼다. 실패하면 조각 파일을 지운다.
 */
class JvmFilesHost : RemoteFilesHost {
    private val windows = "win" in System.getProperty("os.name").lowercase()

    override val hostName: String =
        System.getenv("COMPUTERNAME") ?: runCatching { InetAddress.getLocalHost().hostName.removeSuffix(".local") }.getOrDefault("PC")
    override val os: String = if (windows) "windows" else "macos"

    /** 켜져 있는 실제 카드의 MAC·사설 IPv4(유선 우선) — 꺼진 뒤 깨우기용(LEADER-1361 2번). */
    override fun network(): Pair<String, String>? = pickNetwork(
        NetworkInterface.getNetworkInterfaces().toList().filter { it.isUp && !it.isLoopback && !it.isVirtual }.mapNotNull { n ->
            val mac = n.hardwareAddress?.takeIf { it.size == 6 } ?: return@mapNotNull null
            val ip = n.inetAddresses.toList().filterIsInstance<Inet4Address>().firstOrNull { it.isSiteLocalAddress } ?: return@mapNotNull null
            NetCard(n.name.orEmpty(), n.displayName.orEmpty(), mac.joinToString(":") { "%02x".format(it) }, ip.hostAddress)
        },
    )

    private suspend fun <T> io(block: () -> T): T = withContext(Dispatchers.IO) {
        try {
            block()
        } catch (e: RemoteError) {
            throw e
        } catch (e: NoSuchFileException) {
            throw RemoteError("not_found", "파일이 없어요")
        } catch (e: AccessDeniedException) {
            throw RemoteError("permission", "이 폴더를 열 권한이 없어요")
        } catch (e: SecurityException) {
            throw RemoteError("permission", "이 폴더를 열 권한이 없어요")
        } catch (e: FileAlreadyExistsException) {
            throw RemoteError("exists", "같은 이름이 이미 있어요")
        } catch (e: NotDirectoryException) {
            throw RemoteError("not_dir", "폴더가 아니에요")
        } catch (e: DirectoryNotEmptyException) {
            throw RemoteError("exists", "같은 이름이 이미 있어요")
        } catch (e: IOException) {
            throw RemoteError("failed", e.message ?: "파일을 다루다 실패했어요")
        }
    }

    private fun path(raw: String): Path {
        val p = runCatching { Paths.get(raw) }.getOrNull() ?: throw RemoteError("bad_args", "경로가 올바르지 않아요")
        if (!p.isAbsolute) throw RemoteError("bad_args", "절대 경로여야 해요")
        return p
    }

    override suspend fun roots(): RemoteFileRoots = io {
        val roots = if (windows) {
            File.listRoots().map { it.path to it.path }
        } else {
            buildList {
                add("Macintosh HD" to "/")
                File("/Volumes").listFiles().orEmpty().sortedBy { it.name }.forEach { v ->
                    val real = runCatching { v.toPath().toRealPath().toString() }.getOrNull()
                    if (real != "/" && v.isDirectory) add(v.name to v.path)
                }
            }
        }
        RemoteFileRoots(System.getProperty("user.home"), roots, File.separator, os)
    }

    override suspend fun list(path: String, max: Int): RemoteFileList = io {
        val dir = path(path)
        if (!Files.exists(dir)) throw RemoteError("not_found", "폴더가 없어요")
        if (!Files.isDirectory(dir)) throw RemoteError("not_dir", "폴더가 아니에요")
        val children = Files.newDirectoryStream(dir).use { s -> s.toList() }
            .sortedWith(compareBy<Path>({ it.fileName.toString().lowercase() }, { it.fileName.toString() }))
        val entries = children.take(max).mapNotNull { runCatching { entry(it) }.getOrNull() }
        RemoteFileList(dir.toString(), dir.parent?.toString(), entries, children.size, children.size > max)
    }

    override suspend fun stat(path: String): RemoteFileEntry = io { entry(path(path)) }

    private fun entry(p: Path): RemoteFileEntry {
        val attrs = Files.readAttributes(p, BasicFileAttributes::class.java, LinkOption.NOFOLLOW_LINKS)
        val name = p.fileName?.toString() ?: p.toString()
        var linkTarget: String? = null
        var linkKind: String? = null
        val (kind, size) = when {
            attrs.isSymbolicLink -> {
                linkTarget = runCatching { Files.readSymbolicLink(p).toString() }.getOrDefault("")
                linkKind = when {
                    Files.isDirectory(p) -> "dir"
                    Files.isRegularFile(p) -> "file"
                    else -> "other"
                }
                "link" to (if (linkKind == "file") runCatching { Files.size(p) }.getOrDefault(0L) else 0L)
            }
            attrs.isDirectory -> "dir" to 0L
            attrs.isRegularFile -> "file" to attrs.size()
            else -> "other" to 0L
        }
        return RemoteFileEntry(
            name = name,
            path = p.toString(),
            kind = kind,
            size = size,
            mtime = attrs.lastModifiedTime().toMillis(),
            hidden = name.startsWith(".") || runCatching { Files.isHidden(p) }.getOrDefault(false),
            mime = if (kind == "dir") null else URLConnection.guessContentTypeFromName(name),
            linkTarget = linkTarget,
            linkKind = linkKind,
            readable = Files.isReadable(p),
            writable = Files.isWritable(p),
        )
    }

    /** 홈 디스크 사용량(저장 공간 분석, 파일 메뉴 개선 10번). */
    override suspend fun usage(): RemoteDiskUsage = io {
        val home = File(System.getProperty("user.home"))
        val total = home.totalSpace
        val free = home.usableSpace
        RemoteDiskUsage(total, total - free, free)
    }

    /** 중복 찾기의 내용 해시. 읽은 뒤 연 때(lastAccessTime)를 되돌린다 — "3달 전 엶"이 훑기로 바뀌지 않게. */
    override suspend fun digest(path: String, limit: Long?): String = io {
        val p = path(path)
        val before = runCatching { Files.readAttributes(p, BasicFileAttributes::class.java).lastAccessTime() }.getOrNull()
        try {
            val md = MessageDigest.getInstance("SHA-256")
            Files.newInputStream(p).use { input ->
                val buf = ByteArray(1024 * 1024)
                var left = limit ?: Long.MAX_VALUE
                while (left > 0) {
                    val n = input.read(buf, 0, minOf(buf.size.toLong(), left).toInt())
                    if (n < 0) break
                    md.update(buf, 0, n)
                    left -= n
                }
            }
            md.digest().joinToString("") { "%02x".format(it) }
        } finally {
            if (before != null) runCatching { Files.getFileAttributeView(p, BasicFileAttributeView::class.java).setTimes(null, before, null) }
        }
    }

    override suspend fun readText(path: String, maxBytes: Int): Pair<ByteArray, Long> = io {
        val p = path(path)
        if (Files.isDirectory(p)) throw RemoteError("is_dir", "폴더는 미리 볼 수 없어요")
        val size = Files.size(p)
        val bytes = Files.newInputStream(p).use { it.readNBytes(maxBytes) }
        bytes to size
    }

    override suspend fun thumb(path: String, maxSide: Int): ByteArray {
        // PDF는 첫 장(LEADER-1361 6번). 동영상은 JVM에 장면을 뽑을 길이 없어 그림이 아니다(앱은 아이콘 + 재생)
        if (path.endsWith(".pdf", ignoreCase = true)) return pdfPage(path, 1, maxSide).first
        return io {
            val p = path(path)
            if (!Files.isRegularFile(p)) throw RemoteError("not_found", "파일이 없어요")
            val image = runCatching { ImageIO.read(p.toFile()) }.getOrNull() ?: throw RemoteError("not_image", "그림 파일이 아니에요")
            jpeg(image, maxSide)
        }
    }

    override suspend fun pdfPage(path: String, n: Int, maxSide: Int): Pair<ByteArray, Int> = io {
        withPdf(path) { doc ->
            if (n !in 1..doc.numberOfPages) throw RemoteError("not_found", "그 쪽이 없어요")
            val box = doc.getPage(n - 1).cropBox
            val scale = maxSide / maxOf(box.width, box.height, 1f)
            jpeg(org.apache.pdfbox.rendering.PDFRenderer(doc).renderImage(n - 1, scale, org.apache.pdfbox.rendering.ImageType.RGB), maxSide) to doc.numberOfPages
        }
    }

    override suspend fun pdfPages(path: String): Int = io { withPdf(path) { it.numberOfPages } }

    private fun <T> withPdf(path: String, block: (org.apache.pdfbox.pdmodel.PDDocument) -> T): T {
        val p = path(path)
        if (!Files.isRegularFile(p)) throw RemoteError("not_found", "파일이 없어요")
        val doc = try {
            org.apache.pdfbox.Loader.loadPDF(p.toFile())
        } catch (e: IOException) {
            throw RemoteError("not_image", "PDF를 열 수 없어요")
        }
        return doc.use(block)
    }

    /** 긴 변 [maxSide]px 이하 흰 바탕 JPEG. */
    private fun jpeg(image: BufferedImage, maxSide: Int): ByteArray {
        val scale = minOf(1.0, maxSide.toDouble() / maxOf(image.width, image.height))
        val w = maxOf(1, (image.width * scale).toInt())
        val h = maxOf(1, (image.height * scale).toInt())
        val out = BufferedImage(w, h, BufferedImage.TYPE_INT_RGB)
        val g = out.createGraphics()
        g.setRenderingHint(java.awt.RenderingHints.KEY_INTERPOLATION, java.awt.RenderingHints.VALUE_INTERPOLATION_BILINEAR)
        g.color = java.awt.Color.WHITE
        g.fillRect(0, 0, w, h)
        g.drawImage(image, 0, 0, w, h, null)
        g.dispose()
        return ByteArrayOutputStream().use { ImageIO.write(out, "jpg", it); it.toByteArray() }
    }

    override suspend fun mkdir(path: String): RemoteFileEntry = io {
        val p = path(path)
        Files.createDirectory(p)
        entry(p)
    }

    override suspend fun rename(path: String, name: String): RemoteFileEntry = io {
        val p = path(path)
        checkName(name)
        val target = p.resolveSibling(name)
        if (!Files.exists(p, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("not_found", "파일이 없어요")
        if (Files.exists(target, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("exists", "같은 이름이 이미 있어요")
        Files.move(p, target)
        entry(target)
    }

    override suspend fun move(path: String, toDir: String): RemoteFileEntry = io {
        val p = path(path)
        val dir = path(toDir)
        val name = p.fileName ?: throw RemoteError("bad_args", "드라이브는 옮길 수 없어요")
        if (!Files.exists(p, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("not_found", "파일이 없어요")
        if (!Files.isDirectory(dir)) throw RemoteError("not_dir", "옮길 곳이 폴더가 아니에요")
        if (dir.toAbsolutePath().normalize().startsWith(p.toAbsolutePath().normalize())) throw RemoteError("bad_args", "폴더를 자기 안으로 옮길 수 없어요")
        val target = dir.resolve(name.toString())
        // 같은 이름이 있으면 덮지 않는다(REPLACE_EXISTING 없음 — 있으면 FileAlreadyExistsException → exists)
        if (Files.exists(target, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("exists", "같은 이름이 이미 있어요")
        Files.move(p, target)
        entry(target)
    }

    override suspend fun trash(path: String) = io { trashNow(path(path)); Unit }

    override suspend fun trashTo(path: String): String? = io { trashNow(path(path)) }

    /**
     * 휴지통으로 보내고 휴지통 안 경로를 돌려준다(LEADER-1361 9번 — 되살리기가 쓴다). 못 알면 null(목록에는 보이지만 되살릴 수 없다).
     * 맥: macOS 15+ `/usr/bin/trash -v`가 옮긴 자리를 찍는다(없으면 Desktop.moveToTrash). Windows: 휴지통 `$I` 기록에서 원래 경로가 같은 `$R` 파일.
     */
    private fun trashNow(p: Path): String? {
        if (!Files.exists(p, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("not_found", "파일이 없어요")
        if (windows) {
            val root = p.root?.toString() ?: throw RemoteError("no_trash", NO_TRASH)
            // 휴지통이 없는 드라이브에서는 휴지통 지우기가 영구 삭제가 된다 — 고정 디스크만(AR-51 3-2)
            if (runCatching { Kernel32.INSTANCE.GetDriveType(root) }.getOrNull() != DRIVE_FIXED) throw RemoteError("no_trash", NO_TRASH)
        }
        if (!windows && File(MAC_TRASH).canExecute()) {
            val proc = ProcessBuilder(MAC_TRASH, "-v", p.toString()).redirectErrorStream(true).start()
            val out = proc.inputStream.bufferedReader().readText()
            if (proc.waitFor() != 0) throw RemoteError("no_trash", NO_TRASH)
            return movedTo(out)
        }
        val desktop = runCatching { Desktop.getDesktop() }.getOrNull()
        if (desktop == null || !desktop.isSupported(Desktop.Action.MOVE_TO_TRASH)) throw RemoteError("no_trash", NO_TRASH)
        val started = System.currentTimeMillis()
        if (!desktop.moveToTrash(p.toFile())) throw RemoteError("no_trash", NO_TRASH)
        return if (windows) runCatching { recycled(p, started) }.getOrNull() else null
    }

    /** Windows 휴지통에서 방금 [p]를 넣은 `$R` 파일 — 같은 드라이브 `$Recycle.Bin\<SID>\$I…`(원래 경로 기록) 중 [since] 뒤에 생긴 것. */
    private fun recycled(p: Path, since: Long): String? {
        val bin = p.root?.resolve("\$Recycle.Bin")?.toFile() ?: return null
        val want = p.toAbsolutePath().toString()
        return bin.listFiles().orEmpty().filter { it.isDirectory }.flatMap { it.listFiles().orEmpty().toList() }
            .filter { it.name.startsWith("\$I") && it.lastModified() >= since - 5_000 }
            .sortedByDescending { it.lastModified() }
            .firstOrNull { recycledFrom(it.readBytes()).equals(want, ignoreCase = true) }
            ?.let { File(it.parentFile, "\$R" + it.name.substring(2)).takeIf { r -> r.exists() }?.path }
    }

    override suspend fun restore(trashPath: String, path: String): RemoteFileEntry = io {
        val src = path(trashPath)
        val dest = path(path)
        if (!Files.exists(src, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("not_found", "휴지통에서 찾지 못했어요(휴지통을 비웠을 수 있어요)")
        val name = dest.fileName?.toString() ?: throw RemoteError("bad_args", "경로가 올바르지 않아요")
        dest.parent?.let { Files.createDirectories(it) }  // 원래 폴더가 없으면 만든다
        var target = dest
        var n = 2
        while (Files.exists(target, LinkOption.NOFOLLOW_LINKS)) target = dest.resolveSibling(numbered(name, n++))
        Files.move(src, target)
        // Windows: 짝인 $I 기록도 지운다(남으면 휴지통 창에 빈 줄이 남는다)
        if (windows) src.fileName?.toString()?.takeIf { it.startsWith("\$R") }?.let { Files.deleteIfExists(src.resolveSibling("\$I" + it.substring(2))) }
        entry(target)
    }

    override suspend fun read(path: String, offset: Long, max: Int): ByteArray = io {
        FileChannel.open(path(path), StandardOpenOption.READ).use { ch ->
            val buf = ByteBuffer.allocate(max)
            var pos = offset
            while (buf.hasRemaining()) {
                val n = ch.read(buf, pos)
                if (n <= 0) break
                pos += n
            }
            buf.array().copyOf(buf.position())
        }
    }

    override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = io {
        val final = path(path)
        checkName(final.fileName?.toString().orEmpty())
        val dir = final.parent ?: throw RemoteError("bad_args", "경로가 올바르지 않아요")
        if (!Files.isDirectory(dir)) throw RemoteError("not_found", "폴더가 없어요")
        if (onConflict == "fail" && Files.exists(final, LinkOption.NOFOLLOW_LINKS)) throw RemoteError("exists", "같은 이름이 이미 있어요")
        val part = final.resolveSibling(final.fileName.toString() + PART)
        Files.deleteIfExists(part)
        Writer(final, part, onConflict, FileOutputStream(part.toFile()))
    }

    private inner class Writer(
        private val final: Path,
        private val part: Path,
        private val onConflict: String,
        private val out: FileOutputStream,
    ) : RemoteFileWriter {
        override suspend fun write(bytes: ByteArray) = io { out.write(bytes) }

        override suspend fun commit(): String = io {
            out.close()
            var target = final
            if (Files.exists(target, LinkOption.NOFOLLOW_LINKS)) {
                when (onConflict) {
                    "rename" -> {
                        var n = 2
                        while (Files.exists(target, LinkOption.NOFOLLOW_LINKS)) target = final.resolveSibling(numbered(final.fileName.toString(), n++))
                    }
                    // 있던 파일은 휴지통으로(덮어쓰지 않는다). 못 넣으면 no_trash로 실패
                    "replace" -> trashNow(target)
                    else -> throw RemoteError("exists", "같은 이름이 이미 있어요")
                }
            }
            try {
                Files.move(part, target, StandardCopyOption.ATOMIC_MOVE)
            } catch (e: AtomicMoveNotSupportedException) {
                Files.move(part, target)
            }
            target.toString()
        }

        override suspend fun abort() = io {
            runCatching { out.close() }
            Files.deleteIfExists(part)
            Unit
        }
    }

    private fun checkName(name: String) {
        if (name.isBlank() || name == "." || name == ".." || name.length > 255 || name.any { it in "/\\\u0000" } || name.endsWith(PART)) {
            throw RemoteError("bad_name", "쓸 수 없는 이름이에요")
        }
    }

    companion object {
        const val PART = ".moonlet-part"
        private const val DRIVE_FIXED = 3
        private const val NO_TRASH = "휴지통에 넣을 수 없는 곳이에요(지우지 않았어요)"
        private const val MAC_TRASH = "/usr/bin/trash"

        /** `trash -v` 출력 `# Moved "<원래>" to "<휴지통 안>"`에서 휴지통 안 경로(서버 files_local.moved_to와 같다). */
        fun movedTo(out: String): String? = out.lineSequence().map { it.trim() }
            .firstOrNull { it.startsWith("# Moved ") && it.endsWith("\"") && "\" to \"" in it }
            ?.let { it.substring(it.lastIndexOf("\" to \"") + 6, it.length - 1) }?.ifEmpty { null }

        /**
         * Windows 휴지통 `$I` 기록의 원래 경로. 판 2(Windows 10+): 8 판 · 8 크기 · 8 지운 때 · 4 글자 수 · UTF-16LE 경로.
         * 판 1(Vista~8.1): 24바이트 뒤 520바이트 고정 칸. 못 읽으면 빈 글.
         */
        fun recycledFrom(b: ByteArray): String {
            if (b.size < 28) return ""
            val bb = ByteBuffer.wrap(b).order(java.nio.ByteOrder.LITTLE_ENDIAN)
            return when (bb.getLong(0)) {
                2L -> {
                    val chars = bb.getInt(24).coerceIn(0, (b.size - 28) / 2)
                    String(b, 28, chars * 2, Charsets.UTF_16LE).trimEnd('\u0000')
                }
                1L -> String(b, 24, minOf(520, b.size - 24), Charsets.UTF_16LE).substringBefore('\u0000')
                else -> ""
            }
        }

        /** '보고서.pdf' → '보고서 (2).pdf' (서버 files.numbered와 같다). */
        fun numbered(name: String, n: Int): String {
            val dot = name.lastIndexOf('.')
            return if (dot <= 0) "$name ($n)" else "${name.substring(0, dot)} ($n)${name.substring(dot)}"
        }
    }
}
