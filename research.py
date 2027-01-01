import argparse
import json
import os
import pathlib
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone
from uuid import uuid4

ROOT = pathlib.Path(__file__).resolve().parent
PROJECT_PATH = ROOT / "project.json"
CONFIG_PATH = ROOT / "config.json"
HISTORY_DIR = ROOT / "history"


def read_json(path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    temporary.replace(path)


def post_json(url, headers, payload, timeout):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {detail}") from error


def call_openai(key, model, prompt, timeout):
    result = post_json(
        "https://api.openai.com/v1/responses",
        {"Authorization": f"Bearer {key}"},
        {"model": model, "input": prompt, "temperature": 0.3},
        timeout,
    )
    if "output_text" in result:
        return result["output_text"]
    for item in result.get("output", []):
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                return content.get("text", "")
    raise RuntimeError("OpenAI response did not contain output text")


def call_anthropic(key, model, prompt, timeout):
    result = post_json(
        "https://api.anthropic.com/v1/messages",
        {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        },
        {
            "model": model,
            "max_tokens": 2000,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout,
    )
    return "\n".join(
        block.get("text", "")
        for block in result.get("content", [])
        if block.get("type") == "text"
    )


def call_gemini(key, model, prompt, timeout):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    result = post_json(
        url,
        {"x-goog-api-key": key},
        {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3},
        },
        timeout,
    )
    candidates = result.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini response did not contain candidates")
    parts = candidates[0].get("content", {}).get("parts", [])
    return "\n".join(part.get("text", "") for part in parts if "text" in part)


def build_prompt(project, history, role):
    role_prompts = {
        "chatgpt": (
            "Act as Research Strategist. Generate one genuinely distinct and "
            "mathematically concrete approach. State assumptions, definitions, "
            "a proof outline, boundary cases, and the strongest missing lemma."
        ),
        "claude": (
            "Act as Critical Reviewer. Audit the previous approaches for hidden "
            "assumptions, logical gaps, boundary failures, and unsupported claims. "
            "Prefer explicit counterexamples or minimal formal objections."
        ),
        "gemini": (
            "Act as Independent Researcher. Search for an alternative formulation "
            "or established connection that could solve or refute the conjecture. "
            "Do not claim novelty or results without source-level support."
        ),
    }
    recent = history[-5:]
    return (
        "You are participating in ResearchOS 2.0.\n"
        f"{role_prompts[role]}\n\n"
        f"Project: {project['project_name']}\n"
        f"Field: {project['research_field']}\n"
        f"Exact problem: {project['exact_problem']}\n"
        f"Main objective: {project['main_objective']}\n"
        f"Known results: {json.dumps(project['known_results'])}\n"
        f"Previous attempts: {json.dumps(project['previous_attempts'])}\n"
        f"Recent history: {json.dumps(recent, ensure_ascii=False)}\n\n"
        "Return:\n"
        "1. Attempt ID and title\n"
        "2. Concrete mathematical claim\n"
        "3. Assumptions and definitions\n"
        "4. Proof or disproof route\n"
        "5. Small-case/boundary tests\n"
        "6. Rejected alternatives\n"
        "7. Classification: VERIFIED, PROMISING, REJECTED, OPEN, or KNOWN\n"
        "8. Citations or references, only if reliable\n"
        "9. The single strongest next direction\n"
    )


def load_history():
    return [
        read_json(path)
        for path in sorted((HISTORY_DIR).glob("*.json"))
        if path.name != "index.json"
    ]


def main():
    parser = argparse.ArgumentParser(description="ResearchOS 2.0 research runner")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--round", action="store_true")
    args = parser.parse_args()

    project = read_json(PROJECT_PATH)
    config = read_json(CONFIG_PATH)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    missing = []
    for name, provider in config["providers"].items():
        if provider["enabled"] and not os.environ.get(provider["credential"]):
            missing.append(f"{name}: {provider['credential']}")

    print(json.dumps({
        "project": project["project_name"],
        "objective": project["exact_problem"],
        "api_calls_allowed": config["allow_api_calls"],
        "missing_credentials": missing,
        "attempt_count": len(load_history()),
    }, indent=2))

    if args.dry_run:
        return 0

    if not args.round:
        print("Use --dry-run or --round.", file=sys.stderr)
        return 2
    if not config["allow_api_calls"]:
        print("API calls are disabled in config.json.", file=sys.stderr)
        return 3
    if missing:
        print("Missing provider credentials; export only environment variables, not secrets in files.", file=sys.stderr)
        return 4

    history = load_history()
    attempt_id = str(uuid4())
    prompt = build_prompt(project, history, "chatgpt")
    responses = {}
    try:
        responses["chatgpt"] = call_openai(
            os.environ["OPENAI_API_KEY"],
            config["providers"]["chatgpt"]["model"],
            prompt,
            config["timeout_seconds"],
        )
        responses["claude"] = call_anthropic(
            os.environ["ANTHROPIC_API_KEY"],
            config["providers"]["claude"]["model"],
            build_prompt(project, history, "claude"),
            config["timeout_seconds"],
        )
        responses["gemini"] = call_gemini(
            os.environ["GEMINI_API_KEY"],
            config["providers"]["gemini"]["model"],
            build_prompt(project, history, "gemini"),
            config["timeout_seconds"],
        )
    except Exception as error:
        record = {
            "attempt_id": attempt_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "prompt": prompt,
            "provider_responses": responses,
            "error": str(error),
            "classification": "OPEN",
        }
        write_json(HISTORY_DIR / f"{attempt_id}.json", record)
        print(f"Round saved with error: {error}", file=sys.stderr)
        return 5

    record = {
        "attempt_id": attempt_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "prompt": prompt,
        "provider_responses": responses,
        "classification": "OPEN",
        "verification": "Pending independent definition, boundary, and proof audit.",
    }
    write_json(HISTORY_DIR / f"{attempt_id}.json", record)
    write_json(HISTORY_DIR / "index.json", {
        "attempt_count": len(history) + 1,
        "updated_at": record["timestamp"],
        "latest_attempt_id": attempt_id,
    })
    print(json.dumps({"attempt_id": attempt_id, "saved": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
