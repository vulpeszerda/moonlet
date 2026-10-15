import SwiftUI
import GoogleSignIn
import MoonletKit

@main
struct MoonletIOSApp: App {
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            ComposeView()
                .ignoresSafeArea()
                .preferredColorScheme(.dark)
                // Google 로그인 후 앱으로 돌아오는 리다이렉트 URL 처리
                .onOpenURL { GIDSignIn.sharedInstance.handle($0) }
        }
        .onChange(of: scenePhase) { phase in
            // 포그라운드로 오면 끊겨 있던 웹소켓을 바로 다시 붙인다.
            if phase == .active { MainViewControllerKt.onAppForeground() }
        }
    }
}

/// 공통 Compose UI(MoonletKit)를 SwiftUI에 올린다.
struct ComposeView: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> UIViewController {
        let apiBaseUrl = Bundle.main.object(forInfoDictionaryKey: "MoonletApiBaseUrl") as? String
            ?? "http://localhost:8790"
        return MainViewControllerKt.MainViewController(apiBaseUrl: apiBaseUrl, googleSignIn: GoogleSignInBridge())
    }

    func updateUIViewController(_ uiViewController: UIViewController, context: Context) {}
}

/// Kotlin의 IosGoogleSignIn을 GoogleSignIn SDK로 구현한다. 서버에는 ID 토큰만 넘긴다(aud = iOS 클라이언트 ID).
final class GoogleSignInBridge: IosGoogleSignIn {
    func signIn(completion: @escaping (String?, String?) -> Void) {
        DispatchQueue.main.async {
            guard let presenter = Self.topViewController() else {
                completion(nil, "화면이 준비되지 않았습니다")
                return
            }
            GIDSignIn.sharedInstance.signIn(withPresenting: presenter) { result, error in
                if let error = error as NSError? {
                    if error.code == GIDSignInError.canceled.rawValue {
                        completion(nil, nil)
                    } else {
                        completion(nil, error.localizedDescription)
                    }
                    return
                }
                completion(result?.user.idToken?.tokenString, nil)
            }
        }
    }

    private static func topViewController() -> UIViewController? {
        let root = UIApplication.shared.connectedScenes
            .compactMap { ($0 as? UIWindowScene)?.keyWindow }
            .first?.rootViewController
        var top = root
        while let presented = top?.presentedViewController { top = presented }
        return top
    }
}
