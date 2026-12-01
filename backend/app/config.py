from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "mysql+pymysql://inventory_user:change-me@127.0.0.1:3307/shree_shyam_medical_store?charset=utf8mb4"
    app_username: str = ""
    app_password_hash: str = ""
    token_secret: str = ""
    token_ttl_minutes: int = 480
    password_reset_email: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_use_ssl: bool = False
    smtp_starttls: bool = True
    cors_origins: str = ""
    app_env: str = "development"
    setup_key: str = ""
    registration_key: str = ""
    allow_public_register: bool = True
    aws_region: str = "ap-south-1"
    aws_sns_topic_arn: str = ""
    sns_expiry_window_days: int = 30
    gemini_api_key: str = ""
    gemini_api_keys: str = ""
    gemini_vision_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_models: str = "gemini-3.1-flash-lite,gemini-3.6-flash,gemini-2.5-flash-lite,gemini-2.5-flash"
    auto_import_default_expiry_days: int = 365
    import_watch_dir: str = ""
    import_watch_poll_seconds: int = 10
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
