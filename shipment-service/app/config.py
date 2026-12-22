from pydantic_settings import BaseSettings


class CacheSettings(BaseSettings):
    redis_url: str
    status_ttl_sec: int = 60


settings = CacheSettings()
