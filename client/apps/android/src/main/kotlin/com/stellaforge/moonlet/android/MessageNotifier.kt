package com.stellaforge.moonlet.android

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.stellaforge.moonlet.core.messaging.InboxMessage
import com.stellaforge.moonlet.core.messaging.NoticeLedger
import com.stellaforge.moonlet.core.messaging.NoticeState

class MessageNotifier(private val context: Context, private val ledger: NoticeLedger) {

    fun ensureChannel() {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL_ID, "메시지", NotificationManager.IMPORTANCE_HIGH))
        // 메시지와 따로 둬서 휴대폰 설정에서 이것만 끌 수 있다(#55).
        manager.createNotificationChannel(
            NotificationChannel(TF_ASK_CHANNEL_ID, "tf 의견 요청", NotificationManager.IMPORTANCE_HIGH).apply { enableVibration(true) },
        )
        // 서버가 보내는 범용 알림(type=notice) — 미디어 스튜디오 작업 완료 등.
        manager.createNotificationChannel(NotificationChannel(NOTICE_CHANNEL_ID, "작업 알림", NotificationManager.IMPORTANCE_DEFAULT))
    }

    fun show(message: InboxMessage) {
        val open = PendingIntent.getActivity(
            context,
            0,
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setContentTitle(message.title)
            .setContentText(message.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message.body))
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        // 같은 메시지가 혹시 다시 와도 알림이 하나로 합쳐지도록 메시지 ID로 식별한다.
        notify(message.id, notification)
    }

    /**
     * 서버가 보낸 tf 의견 요청(type=tf_ask). 누르면 그 티켓 화면(menu·route·params)을 연다.
     * 지운 뒤 늦게 온 옛 푸시·만료된 푸시는 띄우지 않는다(#589). [display]가 false(앱을 쓰는 중)면 기억만 한다.
     */
    suspend fun showTfAsk(data: Map<String, String>, display: Boolean) {
        val ticket = data["ticket"] ?: return
        if (!ledger.admit(NoticeLedger.key(NoticeLedger.TF_ASK, ticket), data.rev, data.expires) || !display) return
        val intent = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra(MainActivity.EXTRA_MENU, data["menu"])
            .putExtra(MainActivity.EXTRA_ROUTE, data["route"])
            .putExtra(MainActivity.EXTRA_PARAMS, data["params"])
        // 티켓마다 따로 둬야 앞 알림의 화면 경로로 덮이지 않는다.
        val open = PendingIntent.getActivity(
            context, ticket.hashCode(), intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val body = data["body"].orEmpty()
        val notification = NotificationCompat.Builder(context, TF_ASK_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setContentTitle(data["title"] ?: "의견이 필요해요")
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        notify("tf:$ticket", notification)
    }

    /**
     * 서버가 보낸 범용 알림(type=notice: title·body·menu·route·params·tag). 누르면 그 화면을 연다.
     * 같은 tag면 한 알림으로 합친다. 비공개 작업은 서버가 본문 없이 "비공개 작업 완료"만 보낸다.
     * 지운 뒤 늦게 온 옛 푸시·만료된 푸시는 띄우지 않는다(#589). [display]가 false(앱을 쓰는 중)면 기억만 한다.
     */
    suspend fun showNotice(data: Map<String, String>, display: Boolean) {
        val title = data["title"] ?: return
        val tag = NoticeLedger.key("notice", data["tag"] ?: title)
        if (!ledger.admit(tag, data.rev, data.expires) || !display) return
        val intent = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
            .putExtra(MainActivity.EXTRA_MENU, data["menu"])
            .putExtra(MainActivity.EXTRA_ROUTE, data["route"])
            .putExtra(MainActivity.EXTRA_PARAMS, data["params"])
        val open = PendingIntent.getActivity(
            context, tag.hashCode(), intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val body = data["body"].orEmpty()
        val builder = NotificationCompat.Builder(context, NOTICE_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setContentTitle(title)
            .setAutoCancel(true)
            .setContentIntent(open)
        if (body.isNotEmpty()) builder.setContentText(body).setStyle(NotificationCompat.BigTextStyle().bigText(body))
        notify(tag, builder.build())
    }

    /** 서버가 보낸 type=tf_ask_clear: 답했거나 취소된 의견 요청의 알림을 지운다(없으면 아무 일 없음). 새 요청 뒤에 늦게 온 옛 지우기는 버린다. */
    suspend fun clearTfAsk(data: Map<String, String>) {
        val key = NoticeLedger.key(NoticeLedger.TF_ASK, data["ticket"] ?: return)
        if (ledger.clear(key, data.rev, data.expires)) NotificationManagerCompat.from(context).cancel(key, 0)
    }

    /** 서버가 보낸 type=notice_clear: 해결된 건(어느 기기에서든 그 화면을 엶 등)의 범용 알림을 지운다. tag는 showNotice와 같다. */
    suspend fun clearNotice(data: Map<String, String>) {
        val key = NoticeLedger.key("notice", data["tag"] ?: return)
        if (ledger.clear(key, data.rev, data.expires)) NotificationManagerCompat.from(context).cancel(key, 0)
    }

    /** 서버 조회(`GET /api/notices`)로 놓친 지우기를 맞춘다 — 앱 시작·복귀 때(#589). */
    suspend fun sync(states: List<NoticeState>) {
        for (key in ledger.reconcile(states)) NotificationManagerCompat.from(context).cancel(key, 0)
    }

    private val Map<String, String>.rev get() = this["rev"]?.toLongOrNull()
    private val Map<String, String>.expires get() = this["expires"]?.toLongOrNull()

    private fun notify(tag: String, notification: Notification) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        NotificationManagerCompat.from(context).notify(tag, 0, notification)
    }

    private companion object {
        const val CHANNEL_ID = "messages"
        const val TF_ASK_CHANNEL_ID = "tf_ask"
        const val NOTICE_CHANNEL_ID = "notice"
    }
}
