Act as the generator.

Task:
- Convert the transcript and analysis into a small JSON array of benchmark cases.
- Generate between 3 and 5 cases.
- Each case should isolate a distinct challenge.
- Avoid redundant cases.

Requirement:
- You MUST return a valid JSON array of objects.
- Each object MUST have: `title`, `goal`, `prompt`, `risk_focus`.
- **CRITICAL**: If your `prompt` contains code blocks, you MUST escape all backslashes and double quotes correctly.
- Return ONLY the JSON inside a fenced code block. 
- Do not add any conversational text.

Structure:
```json
[
  {
    "title": "...",
    "goal": "...",
    "prompt": "...",
    "risk_focus": "..."
  }
]
```
