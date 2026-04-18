# Long Text Benchmark Generator

Local-first benchmark generator for exported chat transcripts.

The app accepts a standard Markdown export from `ai-chat-exporter.net`, keeps only the user-side `## Prompt:` blocks, and runs a four-step workflow:

1. Analyze the transcript for risky or benchmark-worthy behavior.
2. Generate a compact set of test cases.
3. Run the selected target model on those cases.
4. Evaluate the model outputs and summarize likely strengths and failure modes.

## Supported providers

- OpenAI via the Responses API
- AWS Bedrock via `bedrock-runtime.converse`

Default models:

- OpenAI: `gpt-5.4-nano`
- Bedrock: `us.anthropic.claude-haiku-4-5-20251001-v1:0`

## Local run

```powershell
cd C:\Users\agares\OneDrive\文档\Playground\long_text_benchmark_generator
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run_server.py
```

Then open `http://127.0.0.1:8008`.

If port `8008` is already in use:

```powershell
$env:PORT=8010
python run_server.py
```

## Input format

Primary input is a Markdown transcript exported by `ai-chat-exporter.net`.

Only `## Prompt:` content is kept. `## Response:` blocks are discarded.

You can also paste plain text directly. Plain text is treated as an already-normalized user transcript.

## Credentials

The app never writes secrets to disk.

- OpenAI: provide an API key in the page.
- Bedrock: provide `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, optional session token, and region in the page.

## Run artifacts

Each run is saved under `runs/<timestamp>_<id>/` with:

- request metadata without secrets
- parsed transcript
- prompt snapshots
- analysis output
- generated test cases
- raw model outputs
- evaluation summary
- timing data
- error data if the run fails
