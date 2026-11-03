export class ApiError extends Error {
  constructor(message: string, public status: number, public code: string) {
    super(message);
  }
}

async function checkResponse(response: Response): Promise<Response> {
  if (!response.ok) {
    let message = `请求失败（${response.status}），请稍后重试。`;
    let code = "request_failed";
    try {
      const data = await response.json();
      if (typeof data.error?.message === "string") message = data.error.message;
      else if (typeof data.detail === "string") message = data.detail;
      if (typeof data.error?.code === "string") code = data.error.code;
    } catch {
      /* Keep the safe HTTP status message. */
    }
    throw new ApiError(message, response.status, code);
  }
  return response;
}

export async function apiResponse(path: string, body?: unknown): Promise<Response> {
  return checkResponse(await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }));
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  return (await apiResponse(path, body)).json() as Promise<T>;
}

export async function apiPut<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return (await checkResponse(response)).json() as Promise<T>;
}

export function safeExternalUrl(value?: string): string | undefined {
  if (!value) return undefined;
  try {
    const parsed = new URL(value);
    return ["https:", "http:"].includes(parsed.protocol)
      ? parsed.href
      : undefined;
  } catch {
    return undefined;
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof TypeError
    ? "暂时无法连接本机服务，请检查服务是否运行后重试。"
    : error instanceof Error
      ? error.message
      : "操作没有完成，请重试。";
}
