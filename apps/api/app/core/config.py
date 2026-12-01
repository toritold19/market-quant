"""Environment configuration."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    api_host: str = "0.0.0.0"
    api_port: int = 8741
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:8742,http://127.0.0.1:8742"
    lighter_rest_base_url: str = "https://mainnet.zklighter.elliot.ai"
    lighter_ws_url: str = "wss://mainnet.zklighter.elliot.ai/stream"
    instrument_cache_seconds: int = 60
    initial_instrument_exchange: str = "lighter"
    initial_instrument_symbol: str = "XAU"
    candle_default_limit: int = 300
    candle_max_limit: int = 500
    web_dist_dir: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
