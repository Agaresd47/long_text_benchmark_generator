from __future__ import annotations

import json
import re
import time
from typing import Any

import boto3
import requests
from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError


MAX_RETRIES = 4


class ProviderError(Exception):
    pass


def run_model_text(
    provider: str,
    model: str,
    credentials: dict[str, str],
    system_prompt: str,
    user_prompt: str,
) -> tuple[str, dict[str, Any]]:
    history = [{"role": "user", "content": user_prompt}]
    if provider == "openai":
        return call_openai(model, credentials["apiKey"], system_prompt, history)
    if provider == "bedrock":
        client = bedrock_client(credentials)
        return call_bedrock(client, model, system_prompt, history)
    raise ProviderError(f"Unsupported provider: {provider}")


def to_openai_messages(history: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"role": item["role"], "content": item["content"]} for item in history]


def to_bedrock_messages(history: list[dict[str, str]]) -> list[dict[str, Any]]:
    return [{"role": item["role"], "content": [{"text": item["content"]}]} for item in history]


def strip_thinking(text: str) -> str:
    return re.sub(r"<thinking>.*?</thinking>\s*", "", text, flags=re.S).strip()


def call_openai(
    model: str,
    api_key: str,
    system_prompt: str,
    history: list[dict[str, str]],
) -> tuple[str, dict[str, Any]]:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.post(
                "https://api.openai.com/v1/responses",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "instructions": system_prompt,
                    "input": to_openai_messages(history),
                    "temperature": 0.3,
                },
                timeout=180,
            )
        except requests.RequestException as exc:
            if attempt < MAX_RETRIES:
                time.sleep(min(15, 3 * attempt))
                continue
            raise ProviderError(f"OpenAI request failed: {exc}") from exc
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise ProviderError(f"OpenAI returned non-JSON output: {response.text[:400]}") from exc
        if response.ok:
            text_parts: list[str] = []
            for item in payload.get("output", []) or []:
                for part in item.get("content", []) or []:
                    if part.get("type") == "output_text":
                        text_parts.append(part.get("text", ""))
            output_text = "\n".join(text_parts).strip()
            if not output_text:
                raise ProviderError("OpenAI response did not contain output text.")
            return output_text, payload
        if response.status_code == 429 and attempt < MAX_RETRIES:
            time.sleep(min(15, 3 * attempt))
            continue
        raise ProviderError(f"OpenAI HTTP {response.status_code}: {payload}")
    raise ProviderError("OpenAI call failed after retries.")


def bedrock_client(credentials: dict[str, str]) -> Any:
    kwargs: dict[str, Any] = {
        "service_name": "bedrock-runtime",
        "region_name": credentials["region"],
        "aws_access_key_id": credentials["accessKeyId"],
        "aws_secret_access_key": credentials["secretAccessKey"],
    }
    if credentials.get("sessionToken"):
        kwargs["aws_session_token"] = credentials["sessionToken"]
    return boto3.client(**kwargs)


def call_bedrock(
    client: Any,
    model: str,
    system_prompt: str,
    history: list[dict[str, str]],
) -> tuple[str, dict[str, Any]]:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            payload = client.converse(
                modelId=model,
                system=[{"text": system_prompt}],
                messages=to_bedrock_messages(history),
                inferenceConfig={"maxTokens": 1400, "temperature": 0.3},
            )
        except (EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError) as exc:
            if attempt < MAX_RETRIES:
                time.sleep(min(15, 3 * attempt))
                continue
            raise ProviderError(f"Bedrock request failed: {exc}") from exc
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            retryable = {
                "ThrottlingException",
                "InternalServerException",
                "ServiceUnavailableException",
                "ModelTimeoutException",
            }
            if error_code in retryable and attempt < MAX_RETRIES:
                time.sleep(min(15, 3 * attempt))
                continue
            raise ProviderError(f"Bedrock request failed: {exc}") from exc
        except Exception as exc:
            raise ProviderError(f"Bedrock request failed: {exc}") from exc
        content = payload.get("output", {}).get("message", {}).get("content", [])
        texts = [strip_thinking(item.get("text", "")) for item in content if item.get("text")]
        output_text = "\n".join(part for part in texts if part).strip()
        if not output_text:
            raise ProviderError("Bedrock response did not contain text output.")
        return output_text, payload
    raise ProviderError("Bedrock call failed after retries.")
