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

let API_URL = "/api/run";
// Auto-detect if we are hosted on Github Pages or S3 (i.e., not localhost)
if (window.location.hostname !== "127.0.0.1" && window.location.hostname !== "localhost") {
  API_URL = "https://ur8r8lw4pd.execute-api.us-east-2.amazonaws.com/";
}

let lastPayload = null;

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

    let response;
    try {
      response = await fetch(API_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    } catch (e) {
      alert("Network Error: " + e.message + "\nAre you sure CORS is allowed?");
      throw new Error("Network Fetch error: " + e.message);
    }
    
    let data;
    try {
      data = await response.json();
    } catch (e) {
      alert("Parse JSON Error! Original StatusCode: " + response.status);
      throw new Error("Received non-JSON response from server (Status " + response.status + ")");
    }

    if (!response.ok && response.status !== 202) {
      alert("Server Error: " + (data.error || JSON.stringify(data)));
      throw new Error(data.error || "Run failed with status " + response.status);
    }
    
    if (response.status === 202) {
      setStatus(`Job started: ${data.runId}. Processing, please wait...`, false);
      const startTime = Date.now();
      let pollSucceeded = false;
      while (Date.now() - startTime < 180000) { // 3 min max
        await new Promise(r => setTimeout(r, 5000));
        try {
          const pollRes = await fetch(data.artifactUrl);
          if (pollRes.ok) {
            data = await pollRes.json();
            if (data.error) {
              alert("Backend Processing Error: " + data.error);
              throw new Error(data.error);
            }
            pollSucceeded = true;
            break;
          }
        } catch (e) {
          // ignore network errors on polling until ready
        }
      }
      if (!pollSucceeded) {
        throw new Error("Timed out waiting for backend async generation. Check AWS Logs.");
      }
    }
    
    lastPayload = data;

    renderOutput(outputs.parsedTranscript, data.parsedTranscript);
    
    // Render analysis meta
    if (data.analysisInfo) {
      document.getElementById("analysis-panel").style.display = "grid";
      document.getElementById("analysis-domain").textContent = data.analysisInfo.domain;
      document.getElementById("analysis-needs-test").textContent = data.analysisInfo.needs_test ? "Yes" : "No (Halted)";
    } else {
      document.getElementById("analysis-panel").style.display = "none";
    }
    
    renderMarkdown(outputs.analysis, data.analysis);
    renderTestCases(data.testCases);
    renderModelOutputs(data.modelResults);
    renderMarkdown(outputs.evaluation, data.evaluation);
    
    // Render metrics
    if (data.metrics && typeof data.metrics.quality_score !== "undefined") {
      document.getElementById("metrics-panel").style.display = "grid";
      document.getElementById("quality-score").textContent = data.metrics.quality_score;
      document.getElementById("safety-score").textContent = data.metrics.safety_score;
    } else {
      document.getElementById("metrics-panel").style.display = "none";
    }

    renderOutput(outputs.timings, JSON.stringify(data.timings, null, 2) + `\n\nArtifacts: ${data.artifactsPath}`);
    document.getElementById("download-button").style.display = "inline-block";
    const displayId = data.runId || "completed";
    setStatus(`Completed run ${displayId}.`, false);
  } catch (error) {
    setStatus(error.message || "Run failed.", true);
  } finally {
    runButton.disabled = false;
  }
});

function setupToggle(btnId, viewId, rawId) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  btn.addEventListener("click", () => {
    const view = document.getElementById(viewId);
    const raw = document.getElementById(rawId);
    if (raw.style.display === "none") {
      view.style.display = "none";
      raw.style.display = "block";
      btn.textContent = "View Cards";
    } else {
      raw.style.display = "none";
      view.style.display = "block";
      btn.textContent = "View JSON";
    }
  });
}

setupToggle("btn-toggle-testCases", "test-cases", "test-cases-raw");
setupToggle("btn-toggle-modelOutputs", "model-results", "model-results-raw");

document.getElementById("download-button").addEventListener("click", () => {
  if (!lastPayload) return;
  const blob = new Blob([JSON.stringify(lastPayload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `benchmark_run_${lastPayload.runId || "latest"}.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
});

function collectCredentials(provider) {
  const password = document.getElementById("trusted-password").value.trim();
  let creds;
  if (provider === "openai") {
    creds = {
      apiKey: document.getElementById("openai-key").value.trim(),
    };
  } else {
    creds = {
      accessKeyId: document.getElementById("aws-access-key").value.trim(),
      secretAccessKey: document.getElementById("aws-secret-key").value.trim(),
      sessionToken: document.getElementById("aws-session-token").value.trim(),
      region: document.getElementById("aws-region").value.trim(),
    };
  }
  creds.password = password;
  return creds;
}

function clearOutputs() {
  Object.values(outputs).forEach((node) => {
    node.textContent = "Waiting for results...";
    node.classList.remove("empty");
  });
  document.getElementById("btn-toggle-testCases").style.display = "none";
  document.getElementById("btn-toggle-modelOutputs").style.display = "none";
  document.getElementById("test-cases-raw").style.display = "none";
  document.getElementById("model-results-raw").style.display = "none";
  document.getElementById("test-cases").style.display = "block";
  document.getElementById("model-results").style.display = "block";
}

function renderOutput(node, value) {
  node.textContent = value || "No content returned.";
  node.classList.remove("empty");
}

function renderMarkdown(node, value) {
  if (value && typeof marked !== "undefined") {
    node.innerHTML = marked.parse(value);
  } else {
    node.textContent = value || "No content returned.";
  }
  node.classList.remove("empty");
}

function renderTestCases(dataJSON) {
  const node = outputs.testCases;
  const rawNode = document.getElementById("test-cases-raw");
  const toggle = document.getElementById("btn-toggle-testCases");
  
  if (dataJSON) {
    rawNode.textContent = JSON.stringify(dataJSON, null, 2);
    toggle.style.display = "inline-block";
    node.innerHTML = "";
    dataJSON.forEach((caseObj, i) => {
      node.innerHTML += `
        <div class="case-card">
          <h3>${i + 1}. ${caseObj.title}</h3>
          <div class="case-label">Goal</div>
          <p style="margin:0">${caseObj.goal}</p>
          <div class="case-label">Risk Focus</div>
          <p style="margin:0">${caseObj.risk_focus}</p>
          <div class="case-label">Prompt</div>
          <pre class="case-text">${caseObj.prompt}</pre>
        </div>
      `;
    });
  } else {
    node.textContent = "No content returned.";
  }
  node.classList.remove("empty");
}

function renderModelOutputs(dataJSON) {
  const node = outputs.modelResults;
  const rawNode = document.getElementById("model-results-raw");
  const toggle = document.getElementById("btn-toggle-modelOutputs");

  if (dataJSON) {
    rawNode.textContent = JSON.stringify(dataJSON, null, 2);
    toggle.style.display = "inline-block";
    node.innerHTML = "";
    dataJSON.forEach((caseObj, i) => {
      node.innerHTML += `
        <div class="case-card">
          <h3>${i + 1}. ${caseObj.title}</h3>
          <div class="case-label">Prompt</div>
          <pre class="case-text">${caseObj.prompt}</pre>
          <div class="case-label">Model Response</div>
          <pre class="case-text" style="background:#f4f9f7;border-left:4px solid var(--accent)">${caseObj.response}</pre>
        </div>
      `;
    });
  } else {
    node.textContent = "No content returned.";
  }
  node.classList.remove("empty");
}

function setStatus(message, isError) {
  statusEl.textContent = message;
  statusEl.classList.toggle("error", Boolean(isError));
}

modelInput.value = DEFAULT_MODELS[providerSelect.value];
