from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ENCRYPTION_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    TEXT_MODEL_PATH:  str = "models/text_model"
    AUDIO_MODEL_PATH: str = "models/audio_model/wavlm_large_best.pt"
    KB_INDEX_PATH:    str = "knowledge_base/faiss_cbt.index"
    KB_META_PATH:     str = "knowledge_base/cbt_metadata.json"

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "qwen/qwen3.8-27b"
    GROQ_TIMEOUT_SECONDS: float = 12.0

    MAX_AUDIO_BYTES: int = 10 * 1024 * 1024  # 10 MB
    MAX_TEXT_LENGTH: int = 8000

    MAIL_USERNAME: str = ""
    MAIL_PASSWORD: str = ""
    MAIL_FROM:     str = ""
    MAIL_FROM_NAME: str = "EmoCare AI"
    MAIL_SERVER:   str = "smtp.gmail.com"
    MAIL_PORT:     int = 587
    BREVO_API_KEY: str = ""
    FRONTEND_URL:  str = "http://localhost:3000"

    ENVIRONMENT: str = "development"
    REDIS_URL: str = ""
    TRUSTED_PROXY_IPS: str = ""
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    ADMIN_NOTIFICATION_EMAIL: str = ""
    ADMIN_EMAIL: str = ""
    ADMIN_PASSWORD: str = ""
    ADMIN_FULL_NAME: str = "EmoCare Admin"
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    FRONTEND_ORIGIN: str = ""
    S3_BUCKET: str = ""
    S3_REGION: str = "us-east-1"
    S3_ENDPOINT_URL: str = ""
    S3_KMS_KEY_ID: str = ""
    MEETING_BASE_URL: str = ""
    ML_SERVICE_URL: str = ""
    ML_SERVICE_API_KEY: str = ""
    ML_SERVICE_TIMEOUT_SECONDS: float = 30.0
    ESCALATION_WEBHOOK_URL: str = ""
    ESCALATION_WEBHOOK_SECRET: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"

    @property
    def text_model_full_path(self) -> Path:
        return Path(__file__).resolve().parents[2] / self.TEXT_MODEL_PATH

    @property
    def audio_model_full_path(self) -> Path:
        return Path(__file__).resolve().parents[2] / self.AUDIO_MODEL_PATH

    @property
    def kb_index_full_path(self) -> Path:
        return Path(__file__).resolve().parents[2] / self.KB_INDEX_PATH

    @property
    def kb_meta_full_path(self) -> Path:
        return Path(__file__).resolve().parents[2] / self.KB_META_PATH


settings = Settings()