from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ExportSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PLANT_CARE_")

    service_name: str = "plant-care-kb-export"
    log_level: str = "INFO"
    database_url: SecretStr
    aws_region: str = "us-east-1"
    kb_documents_bucket: str
    kb_id: str
    kb_data_source_id: str
    kb_ingestion_poll_seconds: float = Field(default=5.0, gt=0)
    kb_ingestion_timeout_seconds: float = Field(default=900.0, gt=0)
