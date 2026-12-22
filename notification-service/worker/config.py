from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    rabbitmq_url: str
    exchange_name: str = "tracking"
    queue_name: str = "events.raw"


settings = Settings()
