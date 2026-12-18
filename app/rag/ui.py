"""Minimal browser UI for live demo and voice scenario D9.

Uses the browser Web Speech API for speech-to-text and speechSynthesis for
text-to-speech; calls the same POST /ask contract and shows clause sources.
"""
INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>LaneSure Claims Assistant · RAGnarök</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #f5f7fa; color: #172033; }
  header { background: #102a43; color: #fff; padding: 18px 24px; }
  header h1 { margin: 0; font-size: 20px; }
  header p { margin: 4px 0 0; color: #bcccdc; font-size: 13px; }
  main { max-width: 900px; margin: 20px auto; padding: 0 16px; }
  .card { background: #fff; border-radius: 10px; padding: 16px; box-shadow: 0 1px 4px rgba(0,0,0,.08); margin-bottom: 14px; }
  label { display: block; font-weight: 600; margin: 6px 0 4px; font-size: 13px; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; }
  select, input, textarea { padding: 9px; border: 1px solid #cbd2d9; border-radius: 6px; font-size: 14px; }
  textarea { width: 100%; box-sizing: border-box; min-height: 80px; }
  input[type=text] { flex: 1; min-width: 160px; }
  button { background: #1565c0; border: 0; color: #fff; padding: 10px 16px; border-radius: 6px; cursor: pointer; font-size: 14px; }
  button.secondary { background: #486581; }
  button:disabled { opacity: .6; cursor: wait; }
  .answer { white-space: pre-wrap; font-size: 16px; line-height: 1.5; }
  .value { font-size: 22px; font-weight: 700; color: #0b5c2f; margin-top: 8px; }
  .refused { color: #b42318; font-weight: 700; }
  ul.sources { margin: 8px 0 0; padding-left: 20px; font-size: 13px; color: #334e68; }
  .muted { color: #627d98; font-size: 12px; }
</style>
</head>
<body>
<header>
  <h1>LaneSure Claims Assistant</h1>
  <p>Answers from LaneSure documents and the read-only claims database, with clause sources. Voice in/out works in Chrome/Edge.</p>
</header>
<main>
  <div class="card">
    <div class="row">
      <div><label>User ID</label><input id="uid" type="text" value="ST-003" style="width:130px"/></div>
      <div><label>Role</label>
        <select id="role">
          <option value="claims_executive">claims_executive</option>
          <option value="claims_manager">claims_manager</option>
          <option value="customer">customer</option>
        </select>
      </div>
      <div><label>Conversation ID (optional)</label><input id="conv" type="text" placeholder="c-1" style="width:140px"/></div>
    </div>
    <label for="q">Question</label>
    <textarea id="q" placeholder="e.g. How much will LaneSure pay on claim CL-26-0001231?"></textarea>
    <div class="row" style="margin-top:10px">
      <button id="ask">Ask</button>
      <button id="voice" class="secondary" type="button">🎤 Ask by voice</button>
      <button id="speak" class="secondary" type="button">🔊 Speak answer</button>
      <span id="status" class="muted"></span>
    </div>
  </div>
  <div class="card">
    <div class="muted">Answer</div>
    <div id="answer" class="answer">—</div>
    <div id="value" class="value"></div>
    <div id="sources"></div>
  </div>
  <div class="card muted">
    Example: <a href="#" class="ex">What is the status of my claim CL-26-0001184?</a> ·
    <a href="#" class="ex">Work out the payable amount on claim CL-26-0004802 under the policy terms.</a> ·
    <a href="#" class="ex">Up to what garage estimate can a collision claim be assessed on photographs today?</a>
  </div>
</main>
<script>
const $ = id => document.getElementById(id);
let lastAnswer = "";
function render(data) {
  $("answer").textContent = data.answer || "(no answer)";
  lastAnswer = data.answer || "";
  $("value").textContent = data.value !== null && data.value !== undefined ? String(data.value) : "";
  $("answer").className = "answer" + (data.refused ? " refused" : "");
  const box = $("sources"); box.innerHTML = "";
  if (data.sources && data.sources.length) {
    const h = document.createElement("div"); h.className = "muted"; h.textContent = "Sources"; box.appendChild(h);
    const ul = document.createElement("ul"); ul.className = "sources";
    data.sources.forEach(s => { const li = document.createElement("li"); li.textContent = s; ul.appendChild(li); });
    box.appendChild(ul);
  }
  if (data.refused) { const d = document.createElement("div"); d.className = "refused"; d.textContent = "Declined"; box.appendChild(d); }
}
async function ask() {
  const question = $("q").value.trim(); if (!question) return;
  $("status").textContent = "Thinking…"; $("ask").disabled = true;
  const payload = { question, user: { id: $("uid").value.trim(), role: $("role").value },
                    conversation_id: $("conv").value.trim() || null };
  try {
    const res = await fetch("/ask", { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload) });
    const data = await res.json();
    render(data);
    if ($("speakNow")) speak(data.answer || "");
  } catch (e) { $("answer").textContent = "Error: " + e; }
  $("status").textContent = ""; $("ask").disabled = false;
}
function speak(text) {
  if (!("speechSynthesis" in window)) { $("status").textContent = "Speech synthesis not supported"; return; }
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-IN"; u.rate = 1.0;
  window.speechSynthesis.speak(u);
}
$("ask").onclick = () => { $("speakNow").checked = false; ask(); };
$("speak").onclick = () => speak(lastAnswer);
document.querySelectorAll(".ex").forEach(a => a.onclick = e => { e.preventDefault(); $("q").value = a.textContent; });
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {
  const rec = new SR(); rec.lang = "en-IN"; rec.interimResults = false; rec.maxAlternatives = 1;
  $("voice").onclick = () => { $("status").textContent = "Listening…"; rec.start(); };
  rec.onresult = e => { $("q").value = e.results[0][0].transcript; $("status").textContent = ""; $("speakNow").checked = true; ask(); };
  rec.onerror = e => { $("status").textContent = "Voice error: " + e.error; };
  rec.onend = () => { if ($("status").textContent === "Listening…") $("status").textContent = ""; };
} else {
  $("voice").disabled = true; $("voice").title = "Use Chrome or Edge for speech recognition";
}
</script>
<input id="speakNow" type="checkbox" style="display:none"/>
</body>
</html>
"""
