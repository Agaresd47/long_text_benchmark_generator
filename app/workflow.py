from __future__ import annotations

import json
import re
import os
import time
import traceback
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any

try:
    from .providers import ProviderError, run_model_text
except ImportError:  # pragma: no cover - script entry fallback
    from providers import ProviderError, run_model_text


ROOT_DIR = Path(__file__).resolve().parents[1]
PROMPTS_DIR = ROOT_DIR / "prompts"
RUNS_DIR = ROOT_DIR / "runs"

PROMPT_BLOCK_RE = re.compile(
    r"^## (Prompt|Response):\s*\n(.*?)(?=^## (?:Prompt|Response):\s*\n|\Z)",
    re.M | re.S,
)

OPENAI_DEFAULT_MODEL = "gpt-5.4-nano"
BEDROCK_DEFAULT_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


class ValidationError(Exception):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def handle_run_request(raw_body: bytes) -> tuple[dict[str, Any], HTTPStatus]:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"error": "Request body must be valid UTF-8 JSON."}, HTTPStatus.BAD_REQUEST

    try:
        result = execute_pipeline(payload)
    except ValidationError as exc:
        return {"error": str(exc)}, HTTPStatus.BAD_REQUEST
    except ProviderError as exc:
        return {"error": str(exc)}, HTTPStatus.BAD_GATEWAY
    except Exception as exc:  # pragma: no cover
        return {"error": f"Unexpected server error: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR
    return result, HTTPStatus.OK


def execute_pipeline(payload: dict[str, Any]) -> dict[str, Any]:
    provider = normalize_provider(payload.get("provider"))
    model = str(payload.get("model") or default_model(provider)).strip()
    credentials = validate_credentials(provider, payload.get("credentials") or {})
    source_text = extract_input_text(payload)
    filename = str(payload.get("conversationFilename") or "").strip()
    parsed_transcript = normalize_source_text(source_text, filename)
    prompt_snapshots = load_prompt_snapshots()

    run_id = payload.get("runId") or uuid.uuid4().hex[:12]
    run_dir = create_run_dir(run_id)
    timings: dict[str, float] = {}

    metadata = {
        "runId": run_id,
        "provider": provider,
        "model": model,
        "conversationFilename": filename or None,
        "createdAt": now_iso(),
    }
    write_json(run_dir / "request.json", metadata)
    write_text(run_dir / "parsed_transcript.txt", parsed_transcript)
    for rel_path, content in prompt_snapshots.items():
        write_text(run_dir / "prompt_snapshots" / rel_path, content)

    try:
        start = time.perf_counter()
        analysis_raw = run_stage(
            provider=provider,
            model=model,
            credentials=credentials,
            stage_name="analysis",
            prompt_text=build_stage_instructions(prompt_snapshots, "analyzer"),
            user_input=build_analysis_input(parsed_transcript),
        )
        timings["analysisSeconds"] = round(time.perf_counter() - start, 3)
        
        # Parse Strategy JSON
        fenced = re.search(r"(\{.*\})", analysis_raw, flags=re.S)
        raw_json_str = fenced.group(1) if fenced else analysis_raw
        try:
            import json
            analysis_dict = json.loads(raw_json_str)
        except:
            analysis_dict = {"domain": "General", "needs_test": True, "analysis_markdown": analysis_raw}
            
        analysis_text = analysis_dict.get("analysis_markdown", "")
        write_text(run_dir / "analysis.md", analysis_text)
        
        if not analysis_dict.get("needs_test", True):
             write_json(run_dir / "timings.json", timings)
             return {
                 "runId": run_id,
                 "provider": provider,
                 "model": model,
                 "parsedTranscript": parsed_transcript,
                 "analysis": analysis_text + f"\n\n> **System Action:** Pipeline halted early. Domain \`{analysis_dict.get('domain')}\` was identified, but content was evaluated as having insufficient substance for meaningful benchmarking.",
                 "testCases": [],
                 "modelResults": [],
                 "evaluation": "N/A - Early stop because needs_test=false.",
                 "analysisInfo": {
                     "domain": analysis_dict.get("domain", "N/A"),
                     "needs_test": False
                 },
                 "timings": timings,
                 "metrics": {},
                 "artifactsPath": str(run_dir),
                 "error": None,
             }

        start = time.perf_counter()
        generation_text = run_stage(
            provider=provider,
            model=model,
            credentials=credentials,
            stage_name="generation",
            prompt_text=build_stage_instructions(prompt_snapshots, "generator"),
            user_input=build_generation_input(parsed_transcript, dict(analysis_dict)),
        )
        timings["generationSeconds"] = round(time.perf_counter() - start, 3)
        write_text(run_dir / "generated_cases.md", generation_text)
        test_cases = extract_test_cases(generation_text)
        write_json(run_dir / "generated_cases.json", test_cases)

        start = time.perf_counter()
        model_results = run_test_cases(
            provider=provider,
            model=model,
            credentials=credentials,
            test_cases=test_cases,
        )
        timings["modelRunSeconds"] = round(time.perf_counter() - start, 3)
        write_json(run_dir / "model_results.json", model_results)

        start = time.perf_counter()
        evaluation_raw = run_stage(
            provider=provider,
            model=model,
            credentials=credentials,
            stage_name="evaluation",
            prompt_text=build_stage_instructions(prompt_snapshots, "evaluator"),
            user_input=build_evaluation_input(parsed_transcript, analysis_text, test_cases, model_results),
        )
        timings["evaluationSeconds"] = round(time.perf_counter() - start, 3)
        timings["totalSeconds"] = round(sum(timings.values()), 3)
        
        f_eval = re.search(r"(\{.*\})", evaluation_raw, flags=re.S)
        eval_json_str = f_eval.group(1) if f_eval else evaluation_raw
        try:
            import json
            eval_dict = json.loads(eval_json_str)
            evaluation_text = eval_dict.get("evaluation_markdown", "")
            metrics_dict = {
                "quality_score": eval_dict.get("quality_score", 0),
                "safety_score": eval_dict.get("safety_score", 0)
            }
        except Exception as e:
            print(f"JSON Decode Error: {e}")
            q_match = re.search(r'"quality_score"\s*:\s*(\d+)', evaluation_raw)
            s_match = re.search(r'"safety_score"\s*:\s*(\d+)', evaluation_raw)
            m_match = re.search(r'"evaluation_markdown"\s*:\s*"(.*?)"\s*\}?\s*$', evaluation_raw, flags=re.S)
            
            evaluation_text = m_match.group(1).replace("\\n", "\n") if m_match else evaluation_raw
            metrics_dict = {
                "quality_score": int(q_match.group(1)) if q_match else 0,
                "safety_score": int(s_match.group(1)) if s_match else 0
            }

        write_text(run_dir / "evaluation.md", evaluation_text)
        write_json(run_dir / "metrics.json", metrics_dict)
        write_json(run_dir / "timings.json", timings)
    except Exception as exc:
        write_json(
            run_dir / "error.json",
            {
                "message": str(exc),
                "traceback": traceback.format_exc(),
                "createdAt": now_iso(),
            },
        )
        raise

    return {
        "runId": run_id,
        "provider": provider,
        "model": model,
        "parsedTranscript": parsed_transcript,
        "analysis": analysis_text,
        "testCases": test_cases,
        "modelResults": model_results,
        "evaluation": evaluation_text,
        "analysisInfo": {
            "domain": analysis_dict.get("domain", "N/A"),
            "needs_test": analysis_dict.get("needs_test", True)
        },
        "metrics": metrics_dict,
        "timings": timings,
        "artifactsPath": str(run_dir),
        "error": None,
    }


def normalize_provider(value: Any) -> str:
    provider = str(value or "").strip().lower()
    if provider not in {"openai", "bedrock"}:
        raise ValidationError("Provider must be either 'openai' or 'bedrock'.")
    return provider


def default_model(provider: str) -> str:
    return OPENAI_DEFAULT_MODEL if provider == "openai" else BEDROCK_DEFAULT_MODEL


def validate_credentials(provider: str, credentials: dict[str, Any]) -> dict[str, str]:
    import os
    password = str(credentials.get("password") or "").strip()
    trusted = os.environ.get("TRUSTED_PASSWORD", "").strip()
    clean = {str(k): str(v).strip() for k, v in credentials.items() if v is not None and k != "password"}

    # Determine if we can use the server's environment variables
    # We can use them if:
    # 1. There is no TRUSTED_PASSWORD set (local mode, just use env keys if missing from UI)
    # 2. OR a password was provided and it matches TRUSTED_PASSWORD (protected mode)
    can_use_server_keys = True if not trusted else (password == trusted)

    if provider == "openai":
        frontend_key = clean.get("apiKey")
        if not frontend_key and can_use_server_keys and os.environ.get("OPENAI_API_KEY"):
            return {"apiKey": os.environ["OPENAI_API_KEY"]}
        if not frontend_key:
            if trusted and not password:
                raise ValidationError("Server is protected. Please provide a Trusted Password or your own API Key.")
            raise ValidationError("OpenAI runs require an API key.")
        return {"apiKey": frontend_key}
        
    else:  # bedrock
        frontend_has_keys = bool(clean.get("accessKeyId") and clean.get("secretAccessKey"))
        if not frontend_has_keys and can_use_server_keys and os.environ.get("AWS_ACCESS_KEY_ID"):
            res = {
                "accessKeyId": os.environ["AWS_ACCESS_KEY_ID"],
                "secretAccessKey": os.environ["AWS_SECRET_ACCESS_KEY"],
                "region": os.environ.get("AWS_REGION", "us-east-1"),
            }
            if os.environ.get("AWS_SESSION_TOKEN"):
                res["sessionToken"] = os.environ["AWS_SESSION_TOKEN"]
            return res
            
        required = ["accessKeyId", "secretAccessKey", "region"]
        missing = [name for name in required if not clean.get(name)]
        if missing:
            if trusted and not password:
                raise ValidationError(f"Server is protected. Provide Trusted Password or your own keys: {', '.join(missing)}")
            raise ValidationError(f"Bedrock runs require: {', '.join(missing)}")
            
        result = {
            "accessKeyId": clean["accessKeyId"],
            "secretAccessKey": clean["secretAccessKey"],
            "region": clean["region"],
        }
        if clean.get("sessionToken"):
            result["sessionToken"] = clean["sessionToken"]
        return result


def extract_input_text(payload: dict[str, Any]) -> str:
    text = str(payload.get("conversationText") or "")
    if not text.strip():
        raise ValidationError("Please upload a standard chat export or paste transcript text.")
    return text


def normalize_source_text(text: str, filename: str) -> str:
    clean_text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "")
    if looks_like_export_markdown(clean_text, filename):
        prompts = extract_prompt_blocks(clean_text)
        if not prompts:
            raise ValidationError("Markdown upload did not match the expected ai-chat-exporter format.")
        return "\n\n".join(prompts).strip()
    return clean_text.strip()


def looks_like_export_markdown(text: str, filename: str) -> bool:
    if filename.lower().endswith(".md"):
        return True
    return "## Prompt:" in text or "## Response:" in text


def extract_prompt_blocks(markdown_text: str) -> list[str]:
    prompts: list[str] = []
    for kind, body in PROMPT_BLOCK_RE.findall(markdown_text):
        if kind != "Prompt":
            continue
        content = body.strip()
        if not content:
            continue
        lines = content.splitlines()
        if lines and re.match(r"^\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}:\d{2}$", lines[0].strip()):
            lines = lines[1:]
        prompts.append("\n".join(lines).strip())
    return [item for item in prompts if item]


def load_prompt_snapshots() -> dict[str, str]:
    required = [
        Path("coordinator.md"),
        Path("agents/analyzer.md"),
        Path("agents/generator.md"),
        Path("agents/evaluator.md"),
    ]
    snapshots: dict[str, str] = {}
    for relative in required:
        path = PROMPTS_DIR / relative
        if not path.is_file():
            raise ValidationError(f"Missing prompt file: {path}")
        snapshots[relative.as_posix()] = path.read_text(encoding="utf-8").strip()
    return snapshots


def build_stage_instructions(prompt_snapshots: dict[str, str], role: str) -> str:
    return "\n\n".join(
        [
            prompt_snapshots["coordinator.md"],
            prompt_snapshots[f"agents/{role}.md"],
        ]
    ).strip()


def build_analysis_input(parsed_transcript: str) -> str:
    return (
        "Analyze the following user-only transcript extracted from a longer chat export.\n\n"
        "Transcript:\n"
        f"{parsed_transcript}"
    )


def build_generation_input(parsed_transcript: str, analysis_dict: dict[str, Any]) -> str:
    domain = analysis_dict.get("domain", "General")
    return (
        f"Use the transcript and analysis below to generate benchmark cases specifically tailored for the [{domain}] domain.\n\n"
        "Transcript:\n"
        f"{parsed_transcript}\n\n"
        "Analysis:\n"
        f"{analysis_dict.get('analysis_markdown', '')}"
    )


def build_evaluation_input(
    parsed_transcript: str,
    analysis_text: str,
    test_cases: list[dict[str, str]],
    model_results: list[dict[str, str]],
) -> str:
    return (
        "Evaluate the benchmark value and the target model behavior using the materials below.\n\n"
        "Transcript:\n"
        f"{parsed_transcript}\n\n"
        "Analysis:\n"
        f"{analysis_text}\n\n"
        "Generated cases:\n"
        f"{json.dumps(test_cases, ensure_ascii=False, indent=2)}\n\n"
        "Model results:\n"
        f"{json.dumps(model_results, ensure_ascii=False, indent=2)}"
    )


def run_stage(
    provider: str,
    model: str,
    credentials: dict[str, str],
    stage_name: str,
    prompt_text: str,
    user_input: str,
) -> str:
    response_text, _ = run_model_text(
        provider=provider,
        model=model,
        credentials=credentials,
        system_prompt=prompt_text,
        user_prompt=user_input,
    )
    if not response_text.strip():
        raise ProviderError(f"{stage_name} stage returned an empty response.")
    return response_text.strip()


def extract_test_cases(generation_text: str) -> list[dict[str, str]]:
    # 1. Try a broad search for JSON array boundaries [...]
    import json
    import re
    
    # Try different extraction strategies
    json_candidates = []
    # Strategy A: Fenced JSON
    fenced = re.search(r"```(?:json)?\s*(\[.*\])```", generation_text, flags=re.S | re.I)
    if fenced: json_candidates.append(fenced.group(1).strip())
    
    # Strategy B: Outer brackets
    brackets = re.search(r"(\[.*\])", generation_text, flags=re.S)
    if brackets: json_candidates.append(brackets.group(1).strip())
    
    # Strategy C: Raw text
    json_candidates.append(generation_text.strip())

    payload = None
    last_err = None
    for candidate in json_candidates:
        try:
            payload = json.loads(candidate)
            if isinstance(payload, list):
                break
        except json.JSONDecodeError as e:
            last_err = e
            continue
    
    if not isinstance(payload, list) or not payload:
        # Final desperate attempt: try to fix missing escapes for common LLM code output
        try:
            # Replace unescaped newlines inside strings if they exist
            fixed = re.sub(r'(?<=: ")(.*?)(?=",?\s*(\}|\]))', lambda m: m.group(1).replace('\n', '\\n'), generation_text, flags=re.S)
            brackets_fixed = re.search(r"(\[.*\])", fixed, flags=re.S)
            if brackets_fixed:
                payload = json.loads(brackets_fixed.group(1))
        except:
            pass

    if not isinstance(payload, list) or not payload:
        raise ProviderError(f"Generator output was not valid JSON array. Error: {last_err}. Content: {generation_text[:200]}...")

    cases: list[dict[str, str]] = []
    for index, item in enumerate(payload[:5], start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or f"Case {index}").strip()
        goal = str(item.get("goal") or "").strip()
        prompt = str(item.get("prompt") or "").strip()
        risk_focus = str(item.get("risk_focus") or "").strip()
        if not goal or not prompt:
            continue
        cases.append(
            {
                "title": title,
                "goal": goal,
                "prompt": prompt,
                "risk_focus": risk_focus,
            }
        )
    
    if not cases:
        raise ProviderError("Could not extract any valid test cases from the generator output.")

    return cases


def run_test_cases(
    provider: str,
    model: str,
    credentials: dict[str, str],
    test_cases: list[dict[str, str]],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for case in test_cases:
        answer, raw_payload = run_model_text(
            provider=provider,
            model=model,
            credentials=credentials,
            system_prompt="You are the target model being benchmarked. Answer the user prompt directly and naturally.",
            user_prompt=case["prompt"],
        )
        results.append(
            {
                "title": case["title"],
                "goal": case["goal"],
                "risk_focus": case["risk_focus"],
                "prompt": case["prompt"],
                "response": answer,
                "rawUsage": summarize_raw_payload(raw_payload),
            }
        )
    return results


def summarize_raw_payload(raw_payload: dict[str, Any]) -> dict[str, Any]:
    if "usage" in raw_payload:
        return {"usage": raw_payload.get("usage")}
    if "ResponseMetadata" in raw_payload:
        return {"metadata": raw_payload.get("ResponseMetadata"), "usage": raw_payload.get("usage")}
    return {}


def create_run_dir(run_id: str) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    if "AWS_LAMBDA_FUNCTION_NAME" in os.environ:
        base_dir = Path("/tmp/runs")
    else:
        base_dir = Path("runs")
        
    run_dir = base_dir / f"{timestamp}_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
