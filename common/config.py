from ipaddress import ip_network

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    auth_url: str = "http://identity-router:8081"
    acl_allow_cidrs: str = "0.0.0.0/0,::/0"
    acl_deny_cidrs: str = ""
    prometheus_ip: str = "172.29.85.11"
    trusted_proxy: str = "172.29.85.2"


def networks(value: str):
    return tuple(ip_network(item.strip()) for item in value.split(",") if item.strip())


settings = Settings()
allowed = networks(settings.acl_allow_cidrs)
denied = networks(settings.acl_deny_cidrs)
