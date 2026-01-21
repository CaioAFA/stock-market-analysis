import os
from typing import Optional


class Config:
    """Configuration management for the application."""

    @staticmethod
    def get_database_url() -> str:
        """Get database URL from environment variables."""
        return os.getenv('DATABASE_URL', 'sqlite:///stock_data.db')

    @staticmethod
    def get_spark_master() -> str:
        """Get Spark master URL."""
        return os.getenv('SPARK_MASTER', 'local[*]')
