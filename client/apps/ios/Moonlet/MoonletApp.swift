import SwiftUI
import MoonletKit

@main
struct MoonletIOSApp: App {
    var body: some Scene {
        WindowGroup {
            ComposeView()
                .ignoresSafeArea()
                .preferredColorScheme(.dark)
        }
    }
}

/// 공통 Compose UI(MoonletKit)를 SwiftUI에 올린다.
struct ComposeView: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> UIViewController {
        let apiBaseUrl = Bundle.main.object(forInfoDictionaryKey: "MoonletApiBaseUrl") as? String
            ?? "http://localhost:8790"
        // TODO: GoogleSignIn SDK로 GoogleSignInProvider를 구현해 googleSignIn에 넘긴다.
        return MainViewControllerKt.MainViewController(apiBaseUrl: apiBaseUrl, googleSignIn: nil)
    }

    func updateUIViewController(_ uiViewController: UIViewController, context: Context) {}
}
