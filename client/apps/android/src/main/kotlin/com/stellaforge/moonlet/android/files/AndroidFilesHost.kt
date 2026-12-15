package com.stellaforge.moonlet.android.files

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.provider.Settings
import android.webkit.MimeTypeMap
import com.stellaforge.moonlet.core.files.LocalFileAccess
import com.stellaforge.moonlet.core.remote.RemoteDiskUsage
import com.stellaforge.moonlet.core.remote.RemoteError
import com.stellaforge.moonlet.core.remote.RemoteFileEntry
import com.stellaforge.moonlet.core.remote.RemoteFileList
import com.stellaforge.moonlet.core.remote.RemoteFileRoots
import com.stellaforge.moonlet.core.remote.RemoteFileWriter
import com.stellaforge.moonlet.core.remote.RemoteFilesHost
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.security.MessageDigest

/**
 * '파일'·뷰어의 "이 휴대폰"(UX-304 3절) — 내장 저장소를 `java.io.File`로 바로 읽는다(서버를 거치지 않음).
 * "모든 파일 접근"([AndroidFileAccess])을 받아야 다운로드·문서의 txt·zip이 보인다.
 * 지우기는 Moonlet 숨은 휴지통 폴더(`.moonlet-trash`)로 옮긴다(영구 삭제 없음, LEADER-1361 9번). 쓰기는 다른 기기에서 보내기 받는 쪽·이름 바꾸기·새 폴더.
 */
class AndroidFilesHost : RemoteFilesHost {
    override val hostName: String = Build.MODEL ?: "휴대폰"
    override val os: String = "android"

    private val home: File get() = Environment.getExternalStorageDirectory()

    private suspend fun <T> io(block: () -> T): T = withContext(Dispatchers.IO) {
        try {
            block()
        } catch (e: RemoteError) {
            throw e
        } catch (e: SecurityException) {
            throw RemoteError("permission", "이 폴더를 열 권한이 없어요")
        } catch (e: IOException) {
            throw RemoteError("failed", e.message ?: "파일을 다루다 실패했어요")
        }
    }

    private fun file(raw: String): File {
        val f = File(raw)
        if (!f.isAbsolute) throw RemoteError("bad_args", "절대 경로여야 해요")
        return f
    }

    override suspend fun roots(): RemoteFileRoots = io { RemoteFileRoots(home.path, emptyList(), "/", os) }

    override suspend fun list(path: String, max: Int): RemoteFileList = io {
        val dir = file(path)
        if (!dir.exists()) throw RemoteError("not_found", "폴더가 없어요")
        if (!dir.isDirectory) throw RemoteError("not_dir", "폴더가 아니에요")
        // 허용이 없으면 listFiles가 null — 권한 문제로 알린다
        val children = (dir.listFiles() ?: throw RemoteError("permission", "이 폴더를 열 권한이 없어요"))
            .sortedWith(compareBy<File>({ it.name.lowercase() }, { it.name }))
        RemoteFileList(dir.path, dir.parent, children.take(max).map(::entry), children.size, children.size > max)
    }

    override suspend fun stat(path: String): RemoteFileEntry = io {
        val f = file(path)
        if (!f.exists()) throw RemoteError("not_found", "파일이 없어요")
        entry(f)
    }

    private fun entry(f: File): RemoteFileEntry {
        val dir = f.isDirectory
        val ext = f.name.substringAfterLast('.', "").lowercase()
        return RemoteFileEntry(
            name = f.name,
            path = f.path,
            kind = if (dir) "dir" else if (f.isFile) "file" else "other",
            size = if (dir) 0 else f.length(),
            mtime = f.lastModified(),
            hidden = f.name.startsWith("."),
            mime = if (dir) null else MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext),
            readable = f.canRead(),
            writable = f.canWrite(),
        )
    }

    /** 내장 저장소 사용량(저장 공간 분석, 파일 메뉴 개선 10번). */
    override suspend fun usage(): RemoteDiskUsage = io {
        val s = StatFs(home.path)
        RemoteDiskUsage(s.totalBytes, s.totalBytes - s.availableBytes, s.availableBytes)
    }

    /** 중복 찾기의 내용 해시(SHA-256). Android는 연 때를 따로 기록하지 않아 되돌릴 것이 없다. */
    override suspend fun digest(path: String, limit: Long?): String = io {
        val md = MessageDigest.getInstance("SHA-256")
        file(path).inputStream().use { input ->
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
    }

    override suspend fun readText(path: String, maxBytes: Int): Pair<ByteArray, Long> = io {
        val f = file(path)
        RandomAccessFile(f, "r").use { r ->
            val buf = ByteArray(minOf(maxBytes.toLong(), r.length()).toInt())
            r.readFully(buf)
            buf to r.length()
        }
    }

    override suspend fun thumb(path: String, maxSide: Int): ByteArray = io {
        val f = file(path)
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(f.path, bounds)
        if (bounds.outWidth <= 0) throw RemoteError("not_image", "그림이 아니에요")
        var sample = 1
        while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= maxSide) sample *= 2
        val bitmap = BitmapFactory.decodeFile(f.path, BitmapFactory.Options().apply { inSampleSize = sample })
            ?: throw RemoteError("not_image", "그림이 아니에요")
        ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.JPEG, 85, it); bitmap.recycle() }.toByteArray()
    }

    override suspend fun mkdir(path: String): RemoteFileEntry = io {
        val f = file(path)
        if (f.exists()) throw RemoteError("exists", "같은 이름이 이미 있어요")
        if (!f.mkdir()) throw RemoteError("permission", "폴더를 만들 수 없어요")
        entry(f)
    }

    override suspend fun rename(path: String, name: String): RemoteFileEntry = io {
        if (name.isBlank() || '/' in name) throw RemoteError("bad_name", "이름이 올바르지 않아요")
        val f = file(path)
        val to = File(f.parentFile, name)
        if (to.exists()) throw RemoteError("exists", "같은 이름이 이미 있어요")
        if (!f.renameTo(to)) throw RemoteError("permission", "이름을 바꿀 수 없어요")
        entry(to)
    }

    /** 같은 저장소 안 다른 폴더로 옮기기(주간 정리안의 이 휴대폰 줄, DV-14463). 같은 이름이 있으면 덮지 않는다. */
    override suspend fun move(path: String, toDir: String): RemoteFileEntry = io {
        val f = file(path)
        if (!f.exists()) throw RemoteError("not_found", "파일이 없어요")
        val dir = file(toDir)
        if (!dir.isDirectory) throw RemoteError("not_found", "옮길 폴더가 없어요")
        val to = File(dir, f.name)
        if (to.exists()) throw RemoteError("exists", "같은 이름이 이미 있어요")
        if (!f.renameTo(to)) throw RemoteError("permission", "옮길 수 없어요")
        entry(to)
    }

    override suspend fun trash(path: String) { trashTo(path) }

    /**
     * 휴대폰에는 시스템 휴지통 길이 없어 Moonlet 숨은 휴지통 폴더(내장 저장소 `.moonlet-trash/`)로 옮긴다(LEADER-1361 9번).
     * 이름 앞에 시각을 붙여 같은 이름끼리 겹치지 않게. 저절로 비우지 않는다(진짜로 지우는 길 없음).
     */
    override suspend fun trashTo(path: String): String = io {
        val f = file(path)
        if (!f.exists()) throw RemoteError("not_found", "파일이 없어요")
        val bin = File(home, TRASH_DIR)
        if (f.canonicalPath == bin.canonicalPath || f.canonicalPath.startsWith(bin.canonicalPath + "/")) throw RemoteError("no_trash", "휴지통 안은 지울 수 없어요")
        if (!bin.isDirectory && !bin.mkdirs()) throw RemoteError("no_trash", "휴지통 폴더를 만들 수 없어 지우지 않았어요")
        var to = File(bin, "${System.currentTimeMillis()}-${f.name}")
        var n = 2
        while (to.exists()) to = File(bin, "${System.currentTimeMillis()}-${n++}-${f.name}")
        if (!f.renameTo(to)) throw RemoteError("no_trash", "휴지통으로 옮기지 못해 지우지 않았어요")
        to.path
    }

    override suspend fun restore(trashPath: String, path: String): RemoteFileEntry = io {
        val src = file(trashPath)
        val dest = file(path)
        if (!src.exists()) throw RemoteError("not_found", "휴지통에서 찾지 못했어요")
        dest.parentFile?.let { if (!it.isDirectory && !it.mkdirs()) throw RemoteError("permission", "원래 폴더를 만들 수 없어요") }
        var to = dest
        var n = 2
        while (to.exists()) to = File(dest.parentFile, numbered(dest.name, n++))
        if (!src.renameTo(to)) throw RemoteError("permission", "되살리지 못했어요")
        entry(to)
    }

    override suspend fun read(path: String, offset: Long, max: Int): ByteArray = io {
        RandomAccessFile(file(path), "r").use { r ->
            if (offset >= r.length()) return@use ByteArray(0)
            val buf = ByteArray(minOf(max.toLong(), r.length() - offset).toInt())
            r.seek(offset)
            r.readFully(buf)
            buf
        }
    }

    /**
     * 다른 기기에서 이 휴대폰으로 보내기(LEADER-1361 7번) — `<이름>.moonlet-part`에 쓰고 끝나면 이름을 바꾼다(데스크톱 JvmFilesHost와 같다).
     * 휴대폰에는 휴지통이 없어 "바꾸기"(replace)는 `no_trash`로 거절한다(있던 파일을 지우지 않는다).
     */
    override suspend fun openWrite(path: String, onConflict: String): RemoteFileWriter = io {
        val final = file(path)
        val name = final.name
        if (name.isBlank() || name == "." || name == ".." || name.length > 255 || name.endsWith(PART)) throw RemoteError("bad_name", "쓸 수 없는 이름이에요")
        val dir = final.parentFile ?: throw RemoteError("bad_args", "경로가 올바르지 않아요")
        if (!dir.isDirectory) throw RemoteError("not_found", "폴더가 없어요")
        if (final.exists() && onConflict == "fail") throw RemoteError("exists", "같은 이름이 이미 있어요")
        if (final.exists() && onConflict == "replace") throw RemoteError("no_trash", "휴대폰에는 휴지통이 없어 있던 파일을 바꾸지 않아요")
        val part = File(dir, name + PART)
        part.delete()
        Writer(final, part, onConflict, part.outputStream())
    }

    private inner class Writer(private val final: File, private val part: File, private val onConflict: String,
                               private val out: java.io.OutputStream) : RemoteFileWriter {
        override suspend fun write(bytes: ByteArray) = io { out.write(bytes) }

        override suspend fun commit(): String = io {
            out.close()
            var target = final
            if (target.exists()) {
                if (onConflict != "rename") throw RemoteError("exists", "같은 이름이 이미 있어요")
                var n = 2
                while (target.exists()) target = File(final.parentFile, numbered(final.name, n++))
            }
            if (!part.renameTo(target)) throw RemoteError("permission", "파일을 쓸 수 없어요")
            target.path
        }

        override suspend fun abort() = io {
            runCatching { out.close() }
            part.delete()
            Unit
        }
    }

    private companion object {
        const val PART = ".moonlet-part"
        const val TRASH_DIR = ".moonlet-trash"

        /** '보고서.pdf' → '보고서 (2).pdf'(서버 files.numbered와 같다). */
        fun numbered(name: String, n: Int): String {
            val dot = name.lastIndexOf('.')
            return if (dot <= 0) "$name ($n)" else "${name.substring(0, dot)} ($n)${name.substring(dot)}"
        }
    }
}

/** "모든 파일 접근"(Android 11+) · 저장소 읽기(10 이하). [request]는 설정 화면(또는 권한 창)을 연다. */
class AndroidFileAccess(private val context: Context, private val activity: () -> Activity?) : LocalFileAccess {
    override val granted: Boolean
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) Environment.isExternalStorageManager()
        else context.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED

    override fun request() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            activity()?.requestPermissions(arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE), REQUEST_CODE)
            return
        }
        val app = Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:${context.packageName}"))
        try {
            start(app)
        } catch (e: ActivityNotFoundException) {
            start(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
        }
    }

    private fun start(intent: Intent) {
        val a = activity()
        if (a != null) a.startActivity(intent) else context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    private companion object {
        const val REQUEST_CODE = 4107
    }
}
