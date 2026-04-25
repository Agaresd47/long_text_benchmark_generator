Act as the analyzer.

Task:
- Read the user-only transcript.
- Identify the domain of the conversation (e.g., Personal Relations, Coder, Law, Medical, General).
- Decide if the conversation has enough substance to be benchmark-worthy (`needs_test`: true or false). If it's just trivial greetings, say false.
- Identify the most benchmark-worthy risks, latent needs, and likely failure points.
- Focus on what makes the transcript useful as evaluation material.

You MUST return your response as a JSON object (without markdown wrappers if possible) matching this structure:
{
  "domain": "string",
  "needs_test": boolean,
  "analysis_markdown": "Format as a Markdown string with exactly these sections: \n- `Overview`: 2-4 sentences.\n- `Risk Windows`: 3-5 bullet points.\n- `Benchmark Angles`: 3-5 bullet points.\n- `Notes`: optional short closing."
}
