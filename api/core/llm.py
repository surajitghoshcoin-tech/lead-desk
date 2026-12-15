import logging
import os

from .configs import Draft

logger = logging.getLogger(__name__)


def rate_limited(error):
    for name in ("status_code", "code"):
        value = getattr(error, name, None)
        value = value() if callable(value) else value
        if value == 429 or getattr(value, "name", "") == "RESOURCE_EXHAUSTED":
            return True
    return "429" in str(error) or "RESOURCE_EXHAUSTED" in str(error)


async def gemini(key, messages):
    from langchain_google_genai import ChatGoogleGenerativeAI

    model = ChatGoogleGenerativeAI(
        api_key=key, model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        vertexai=False, timeout=12, max_retries=0,
    )
    return await model.with_structured_output(Draft, method="json_schema").ainvoke(messages)


async def groq(key, messages):
    from langchain_groq import ChatGroq

    model = ChatGroq(api_key=key, model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
                     timeout=12, max_retries=0)
    return await model.with_structured_output(Draft, method="json_schema").ainvoke(messages)


async def generate(messages, fallback):
    key = os.getenv("GEMINI_API_KEY")
    if key:
        try:
            return Draft.model_validate(await gemini(key, messages)), "gemini"
        except Exception as error:
            logger.warning("Gemini request failed (%s)", type(error).__name__)
            if not rate_limited(error):
                return fallback, "rules"
    key = os.getenv("GROQ_API_KEY")
    if key:
        try:
            return Draft.model_validate(await groq(key, messages)), "groq"
        except Exception as error:
            logger.warning("Groq request failed (%s)", type(error).__name__)
    return fallback, "rules"

