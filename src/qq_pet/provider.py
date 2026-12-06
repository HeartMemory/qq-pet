# 模型调用的统一存放位置

import os

import openai
from dotenv import load_dotenv
from openai.types.chat import ChatCompletionMessageParam


async def ask(message: list[ChatCompletionMessageParam]) -> str:
    # 读 .env 拿 key 和模型名，按 OpenAI 协议调一次，只要正文
    load_dotenv()

    api_key = os.environ.get("LLM_API_KEY")
    base_url = os.environ.get("LLM_BASE_URL")
    model = os.environ.get("LLM_MODEL")
    judge = api_key and base_url
    if not judge:
        raise SystemExit("LLM_API_KEY 或 LLM_BASE_URL 没有配置，请在 .env 中设置")
    if not model:
        raise SystemExit("LLM_MODEL 没有配置，请在 .env 中设置")

    client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url)

    answer = await client.chat.completions.create(
        model=model,
        messages=message,
    )
    content = answer.choices[0].message.content
    if content is None:
        raise ValueError("模型返回的内容为空，请检查模型配置或网络连接。")
    return content
