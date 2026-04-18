const DEFAULT_MODELS = {
  openai: "gpt-5.4-nano",
  bedrock: "us.anthropic.claude-haiku-4-5-20251001-v1:0",
};

const form = document.getElementById("run-form");
const providerSelect = document.getElementById("provider");
const modelInput = document.getElementById("model");
const statusEl = document.getElementById("status");
const runButton = document.getElementById("run-button");
const fileInput = document.getElementById("file-input");

const outputs = {
  parsedTranscript: document.getElementById("parsed-transcript"),
  analysis: document.getElementById("analysis"),
  testCases: document.getElementById("test-cases"),
  modelResults: document.getElementById("model-results"),
  evaluation: document.getElementById("evaluation"),
  timings: document.getElementById("timings"),
};

providerSelect.addEventListener("change", () => {
  modelInput.value = DEFAULT_MODELS[providerSelect.value];
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  setStatus("Running benchmark...", false);
  runButton.disabled = true;
  clearOutputs();

  try {
    const file = fileInput.files[0];
    const conversationText = file ? await file.text() : document.getElementById("conversation-text").value;
    const payload = {
      provider: providerSelect.value,
      model: modelInput.value.trim() || DEFAULT_MODELS[providerSelect.value],
      conversationText,
      conversationFilename: file ? file.name : "",
      credentials: collectCredentials(providerSelect.value),
    };

    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "Run failed.");
    }

    renderOutput(outputs.parsedTranscript, data.parsedTranscript);
    renderOutput(outputs.analysis, data.analysis);
    renderOutput(outputs.testCases, JSON.stringify(data.testCases, null, 2));
    renderOutput(outputs.modelResults, JSON.stringify(data.modelResults, null, 2));
    renderOutput(outputs.evaluation, data.evaluation);
    renderOutput(outputs.timings, JSON.stringify(data.timings, null, 2) + `\n\nArtifacts: ${data.artifactsPath}`);
    setStatus(`Completed run ${data.runId}.`, false);
  } catch (error) {
    setStatus(error.message || "Run failed.", true);
  } finally {
    runButton.disabled = false;
  }
});

function collectCredentials(provider) {
  if (provider === "openai") {
    return {
      apiKey: document.getElementById("openai-key").value.trim(),
    };
  }
  return {
    accessKeyId: document.getElementById("aws-access-key").value.trim(),
    secretAccessKey: document.getElementById("aws-secret-key").value.trim(),
    sessionToken: document.getElementById("aws-session-token").value.trim(),
    region: document.getElementById("aws-region").value.trim(),
  };
}

function clearOutputs() {
  Object.values(outputs).forEach((node) => {
    node.textContent = "Waiting for results...";
    node.classList.remove("empty");
  });
}

function renderOutput(node, value) {
  node.textContent = value || "No content returned.";
  node.classList.remove("empty");
}

function setStatus(message, isError) {
  statusEl.textContent = message;
  statusEl.classList.toggle("error", Boolean(isError));
}

modelInput.value = DEFAULT_MODELS[providerSelect.value];
