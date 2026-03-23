from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    bedrock_model_id: str = "twelvelabs.pegasus-1-2-v1:0"
    aws_region: str = "us-east-1"
    aws_account_id: str = "163720405317"
    s3_bucket: str = "logistics-safety-assets"
    dynamodb_table: str = "SafetyComplianceResults"
    temp_dir: str = "/tmp/videos"

    class Config:
        env_file = ".env"


settings = Settings()
