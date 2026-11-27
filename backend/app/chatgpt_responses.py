"""JSON responses using the selected ChatGPT plan."""
import asyncio
import json
import time

from httpx import TransportError
from langchain_core.utils.json import parse_json_markdown
from openai import APIError, APIStatusError, APITimeoutError, AsyncOpenAI

from .chatgpt_auth import RESOURCE, inference_error
from .domain import AppError
from .review_guard import check_question_payload


class ChatGPTModelClient:
    def __init__(self, connection, profile_id, model, settings, *, task='审阅'):
        self.connection = connection
        self.profile_id = profile_id
        self.model = model
        self.settings = settings
        self.task = task

    async def invoke_json(self, instructions, payload, offline_response, *, calls, purpose):
        if self.task == '问答':
            check_question_payload(payload)
        call = dict(purpose=purpose, status='failed', duration_ms=0, input_tokens=None,
                    output_tokens=None, cache_read_tokens=None, mode='live')
        calls.append(call)
        started = time.perf_counter()
        stream_started = False
        try:
            self.connection.check_model(self.profile_id, self.model)
            token = await self.connection.access_token(self.profile_id)
            timeout = self.settings.model_timeout
            parts = []
            completed = None
            async with asyncio.timeout(timeout), self.connection.http(timeout) as http:
                client = AsyncOpenAI(api_key=token, base_url=RESOURCE, max_retries=0,
                                     http_client=http, timeout=timeout)
                async with await client.responses.create(
                    model=self.model, instructions=instructions,
                    input=[{'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                    stream=True, store=False,
                ) as stream:
                    stream_started = True
                    async for event in stream:
                        if event.type == 'response.output_text.delta':
                            parts.append(event.delta)
                        elif event.type == 'response.completed':
                            completed = event.response
                            break
                        elif event.type in {'response.failed', 'response.incomplete'}:
                            raise AppError('chatgpt_incomplete', f'ChatGPT {self.task}未完成，请手动重试。', 502)
            if completed is None:
                raise AppError('chatgpt_incomplete', f'ChatGPT {self.task}连接提前结束，请手动重试。', 502)
            if usage := completed.usage:
                call.update(input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                            cache_read_tokens=usage.input_tokens_details.cached_tokens if usage.input_tokens_details else None)
            result = parse_json_markdown(''.join(parts) or completed.output_text, parser=json.loads)
            if not isinstance(result, dict):
                raise AppError('model_invalid_response', f'ChatGPT {self.task}结果格式不正确，请手动重试。', 502)
            call['status'] = 'succeeded'
            return result
        except (TimeoutError, APITimeoutError):
            raise AppError('model_timeout', f'ChatGPT {self.task}超时，请手动重试。', 504) from None
        except APIStatusError as exc:
            details = exc.body if isinstance(exc.body, dict) else {}
            error = details.get('error', details)
            raise inference_error(exc.status_code, error.get('code') if isinstance(error, dict) else None,
                                  exc.request_id) from None
        except ValueError:
            raise AppError('model_invalid_response', f'ChatGPT 未返回有效的{self.task} JSON，请手动重试。', 502) from None
        except (APIError, TransportError):
            if stream_started:
                raise AppError('chatgpt_stream_failed', f'ChatGPT 已开始响应，{self.task}结果流未完成。请手动重试。', 502) from None
            raise AppError('chatgpt_request_failed', '无法完成 ChatGPT 请求，请检查连接后手动重试。', 502) from None
        finally:
            call['duration_ms'] = round((time.perf_counter() - started) * 1000)
