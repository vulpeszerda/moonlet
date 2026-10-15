from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MOONLET_",
        env_file=SERVER_ROOT / ".env",
        extra="ignore",
    )

    # 집주인(최초 Captain) 계정. 서버 시작 시 이 이메일이 Captain으로 보장된다.
    owner_email: str = ""
    # 세션 토큰(JWT) 서명 키. 운영에서는 반드시 .env에 긴 랜덤 값으로 설정한다.
    jwt_secret: str = "dev-only-insecure-secret-change-me-please"
    jwt_ttl_days: int = 30
    # Google ID 토큰의 aud로 허용할 OAuth 클라이언트 ID들(쉼표 구분: android,ios,web,desktop).
    google_client_ids: str = ""
    # 개발용 이메일 로그인(/api/auth/dev) 허용 여부. 운영에서는 끈다.
    dev_auth: bool = False
    database_url: str = f"sqlite:///{SERVER_ROOT / 'data' / 'moonlet.db'}"
    # 웹 클라이언트 개발 서버 등 브라우저 Origin 허용 목록(쉼표 구분).
    cors_origins: str = "http://localhost:8080"

    @property
    def google_client_id_list(self) -> list[str]:
        return [c.strip() for c in self.google_client_ids.split(",") if c.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
