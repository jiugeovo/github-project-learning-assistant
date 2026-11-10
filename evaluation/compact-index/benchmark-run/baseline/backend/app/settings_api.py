"""Local model configuration; saving never probes the provider."""
import shutil
import uuid
from dataclasses import replace
from urllib.parse import urlsplit

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .config import Settings, save_model_settings, validate_model_settings, validate_model_options
from .domain import AppError


class ModelSettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    base_url: str = Field(default='', max_length=2048)
    model: str = Field(default='', max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False
    timeout: float = Field(default=45, ge=1, le=300)
    source_name: str | None = Field(default=None, max_length=80)
    models: list[str] | None = Field(default=None, max_length=50)


def settings_router(settings: Settings, engine, running):
    router = APIRouter(prefix='/api/settings')

    def public():
        return dict(mode=settings.mode, base_url=settings.openai_base_url,
                    model=settings.openai_model, timeout=settings.model_timeout,
                    api_key_configured=bool(settings.openai_api_key),
                    config_error=settings.model_config_error,
                    last_request=settings.model_last_request,
                    source_name=settings.model_source_name or urlsplit(settings.openai_base_url).hostname or '自定义来源',
                    models=list(dict.fromkeys([*settings.model_options, *([settings.openai_model] if settings.openai_model else [])])))

    @router.get('/model')
    async def get_model_settings():
        return public()

    @router.put('/model')
    async def put_model_settings(body: ModelSettingsInput):
        if running:
            raise AppError('tasks_running', '当前有任务正在运行，请完成后再保存模型配置。', 409)
        try:
            base_url, model, timeout = validate_model_settings(body.base_url, body.model, body.timeout)
        except (TypeError, ValueError) as exc:
            raise AppError('invalid_model_settings', str(exc)) from None
        key = body.api_key.strip() if body.api_key else ''
        if body.clear_api_key and key:
            raise AppError('invalid_model_settings', '请选择填写密钥或无密钥其中一项。')
        old_url = settings.openai_base_url.strip().rstrip('/')
        if base_url != old_url and settings.openai_api_key and not key and not body.clear_api_key:
            raise AppError('endpoint_key_required', '服务地址已改变，请重新填写 API Key，或明确选择无密钥。', 409)
        try:
            models = validate_model_options(body.models if body.models is not None else settings.model_options if base_url == old_url else [])
        except ValueError as exc:
            raise AppError('invalid_model_settings', str(exc)) from None
        if model and model not in models:
            models.append(model)
        if len(models) > 50:
            raise AppError('invalid_model_settings', '默认模型也计入列表，最多配置 50 个模型。')
        source_name = body.source_name.strip() if body.source_name is not None else settings.model_source_name if base_url == old_url else ''
        updated = replace(settings, openai_base_url=base_url, openai_model=model,
                          openai_api_key='' if body.clear_api_key else key or settings.openai_api_key,
                          model_timeout=timeout, model_config_error=None, model_last_request='not_run',
                          model_source_name=source_name, model_options=models)
        try:
            if settings.model_config_error and settings.settings_path.exists():
                backup = settings.settings_path.with_name('model-settings.corrupt-' + uuid.uuid4().hex + '.json')
                shutil.copy2(settings.settings_path, backup)
            save_model_settings(updated)
        except OSError:
            raise AppError('model_settings_write_failed', '无法在本机保存模型设置，请检查数据目录权限。', 500) from None
        settings.openai_base_url, settings.openai_model = base_url, model
        settings.openai_api_key, settings.model_timeout = updated.openai_api_key, timeout
        settings.model_config_error, settings.model_last_request = None, 'not_run'
        settings.model_source_name, settings.model_options = source_name, models
        if hasattr(engine, 'update_settings'):
            engine.update_settings(settings)
        return public()

    return router
