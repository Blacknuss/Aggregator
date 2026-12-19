"""Общий модуль приложения: конфигурация, логирование и сборка компонентов."""

from core.config import ConfigError, PROJECT_ROOT, Settings, load_env

__all__ = ["ConfigError", "PROJECT_ROOT", "Settings", "load_env"]
