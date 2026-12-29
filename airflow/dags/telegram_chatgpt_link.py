"""Manually send a sample ChatGPT prompt link to a private Telegram chat."""

from __future__ import annotations

import html
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import pendulum
from airflow.sdk import dag, task

from include.config import DEFAULT_TIME_ZONE
from include.oci_vault import get_secret


LOGGER = logging.getLogger(__name__)
CHATGPT_PROMPT = "Explain how daylight saving time can affect B3 market hours."
TELEGRAM_API_TIMEOUT_SECONDS = 15


def chatgpt_prompt_link(prompt: str) -> str:
    """Build a ChatGPT URL that carries the supplied prompt as a query value."""
    return f"https://chatgpt.com/?{urllib.parse.urlencode({'q': prompt})}"


def send_telegram_message(bot_token: str, chat_id: str, message: str) -> None:
    """Send one Telegram message without exposing credentials in error details."""
    request_body = json.dumps(
        {"chat_id": chat_id, "text": message, "parse_mode": "HTML"}
    ).encode("utf-8")
    request = urllib.request.Request(
        url=f"https://api.telegram.org/bot{bot_token}/sendMessage",
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=TELEGRAM_API_TIMEOUT_SECONDS) as response:
            response_body: Any = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Telegram sendMessage returned HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError):
        raise RuntimeError("Telegram sendMessage request failed") from None
    except json.JSONDecodeError:
        raise RuntimeError("Telegram sendMessage returned an invalid response") from None

    if not isinstance(response_body, dict) or not response_body.get("ok"):
        raise RuntimeError("Telegram sendMessage returned an unsuccessful response")


@task(retries=0)
def send_sample_message() -> None:
    """Send a visible sample prompt and its ChatGPT link to Telegram."""
    bot_token = get_secret("TELEGRAM_BOT_TOKEN")
    chat_id = get_secret("TELEGRAM_CHAT_ID")
    prompt_link = chatgpt_prompt_link(CHATGPT_PROMPT)
    message = (
        f"Sample message from Airflow.\n\nChatGPT prompt: {html.escape(CHATGPT_PROMPT)}\n"
        f'<a href="{html.escape(prompt_link, quote=True)}">Analyze</a>'
    )

    send_telegram_message(bot_token, chat_id, message)
    LOGGER.info("Sent the sample ChatGPT prompt message to Telegram")


@dag(
    dag_id="telegram_chatgpt_link",
    description="Manually send a sample ChatGPT prompt link to Telegram",
    start_date=pendulum.datetime(2026, 12, 14, tz=DEFAULT_TIME_ZONE),
    schedule=None,
    catchup=False,
    tags=["telegram", "chatgpt", "manual"],
)
def telegram_chatgpt_link() -> None:
    """Build the manual Telegram sample-message DAG."""
    send_sample_message()


telegram_chatgpt_link()
