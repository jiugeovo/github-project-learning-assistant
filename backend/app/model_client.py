"""JSON model transport, usage counters and user-safe service errors."""
import asyncio
import json
import time
from typing import Any

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import SystemMessage
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from .config import Settings
from .domain import AppError


class ModelClient:
    def __init__(self, settings: Settings, *, chat_model: Any = None):
        self.settings = settings
        self._chat_model = chat_model

    def update_settings(self, settings: Settings):
        self.settings = settings
        self._chat_model = None

    def _live_model(self):
        if self._chat_model is not None:
            return self._chat_model
        missing = [
            name for name, value in (
                ("OPENAI_BASE_URL", self.settings.openai_base_url),
                ("OPENAI_MODEL", self.settings.openai_model),
            ) if not value.strip()
        ]
        if missing:
            raise AppError(
                "model_not_configured",
                "请在页面右上角模型设置中配置服务，或填写 .env：" + "、".join(missing) + "。",
                503,
            )
        output_limit = ({'max_tokens': self.settings.model_max_output_tokens}
                        if self.settings.model_max_output_tokens is not None else {})
        self._chat_model = ChatOpenAI(
            model=self.settings.openai_model,
            api_key=self.settings.openai_api_key or "ollama",
            base_url=self.settings.openai_base_url,
            timeout=self.settings.model_timeout,
            max_retries=0,
            temperature=0,
            extra_body={'chat_template_kwargs': {'enable_thinking': False}} if self.settings.model_thinking_mode == 'off' else None,
            **output_limit,
        )
        return self._chat_model

    async def invoke_json(self, instructions: str, payload: dict, offline_response: dict, *, calls: list, purpose: str) -> dict:
        # Offline responses still traverse the exact prompt/model/parser chain.
        model = (
            FakeListChatModel(responses=[json.dumps(offline_response, ensure_ascii=False)])
            if self.settings.mode == "offline" else self._live_model()
        )
        prompt = ChatPromptTemplate.from_messages([
            SystemMessage(content=instructions), ("human", "{payload}"),
        ])
        chain = prompt | model
        call = {"purpose": purpose, "status": "failed", "duration_ms": 0,
                "input_tokens": None, "output_tokens": None, "cache_read_tokens": None,
                "mode": self.settings.mode}
        calls.append(call)
        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                chain.ainvoke({"payload": json.dumps(payload, ensure_ascii=False)}),
                timeout=self.settings.model_timeout,
            )
            call.update(_usage(response))
            if response.response_metadata.get('finish_reason') == 'length':
                limit = self.settings.model_max_output_tokens
                message = (f'模型输出达到当前 {limit} Token 上限，未完成回答。请在设置中提高最大输出 Token 后重新发起。'
                           if limit is not None else '模型输出达到服务端生成上限，未完成回答。请检查模型服务的输出限制后手动重试。')
                raise AppError('model_output_truncated',
                               message, 502)
            result = JsonOutputParser().invoke(response)
            call['status'] = 'succeeded'
            if self.settings.mode == 'live':
                self.settings.model_last_request = 'succeeded'
        except (TimeoutError, asyncio.TimeoutError):
            if self.settings.mode == 'live':
                self.settings.model_last_request = 'failed'
            raise AppError("model_timeout", "模型请求超时，请手动重试。", 504) from None
        except AppError:
            if self.settings.mode == 'live':
                self.settings.model_last_request = 'failed'
            raise
        except Exception as exc:
            if self.settings.mode == 'live':
                self.settings.model_last_request = 'failed'
            # Never send raw upstream exceptions (which may include credentials) to the client.
            name = type(exc).__name__
            if name in {"APITimeoutError", "ReadTimeout", "ConnectTimeout"}:
                raise AppError("model_timeout", "模型请求超时，请手动重试。", 504) from None
            if name in {"AuthenticationError", "PermissionDeniedError"}:
                raise AppError("model_auth", "模型服务认证失败，请检查密钥和模型权限。", 502) from None
            if name == "RateLimitError":
                raise AppError("model_rate_limited", "模型服务限流或额度不足，请检查后手动重试。", 429) from None
            if name in {"OutputParserException", "JSONDecodeError"}:
                raise AppError("model_invalid_response", "模型未返回有效 JSON，请手动重试。", 502) from None
            raise AppError("model_failed", "模型请求失败，请检查服务配置和连接后手动重试。", 502) from None
        finally:
            call['duration_ms'] = round((time.perf_counter() - started) * 1000)
        if not isinstance(result, dict):
            _invalid()
        return result


def _usage(response) -> dict:
    """Only provider-reported counters; unknown is null, never an estimate."""
    usage = getattr(response, 'usage_metadata', None) or {}
    metadata = getattr(response, 'response_metadata', None) or {}
    raw = metadata.get('token_usage') or {}
    details = usage.get('input_token_details') or {}
    raw_details = raw.get('prompt_tokens_details') or {}
    values = {
        'input_tokens': usage.get('input_tokens', raw.get('prompt_tokens')),
        'output_tokens': usage.get('output_tokens', raw.get('completion_tokens')),
        'cache_read_tokens': details.get('cache_read', raw_details.get('cached_tokens')),
    }
    return {key: value if type(value) is int and value >= 0 else None for key, value in values.items()}


def _invalid():
    raise AppError("model_invalid_response", "模型返回内容不符合预期格式，请手动重试。", 502)
