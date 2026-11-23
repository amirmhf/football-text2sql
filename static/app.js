const state = {
  history: [],
  currentTraceId: null,
  lastSql: "",
};

const PERSIAN_RE = /[\u0600-\u06FF]/;

function isPersian(text) {
  return PERSIAN_RE.test(text || "");
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// Tab switching
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const target = document.getElementById(btn.dataset.tab);
    if (target) target.classList.add("active");
    if (btn.dataset.tab === "tracesTab") loadTraces();
    if (btn.dataset.tab === "schemaTab") loadSchema();
  });
});

// Auto-direction on input
const questionInput = document.getElementById("questionInput");
questionInput.addEventListener("input", () => {
  questionInput.dir = isPersian(questionInput.value) ? "rtl" : "ltr";
});

// Sample chips
document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    questionInput.value = chip.dataset.q || "";
    questionInput.dir = isPersian(questionInput.value) ? "rtl" : "ltr";
    questionInput.focus();
  });
});

// Reset conversation
document.getElementById("resetChatBtn").addEventListener("click", () => {
  state.history = [];
  renderHistory();
  questionInput.value = "";
  document.getElementById("resultArea").classList.add("hidden");
  document.getElementById("errorBox").classList.add("hidden");
});

function renderHistory() {
  const box = document.getElementById("conversationHistory");
  if (!state.history.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = state.history
    .map((m) => {
      const dir = isPersian(m.content) ? "rtl" : "ltr";
      return `<div class="history-turn" dir="${dir}"><strong>${escapeHtml(m.role)}:</strong> ${escapeHtml(m.content)}</div>`;
    })
    .join("");
  box.scrollTop = box.scrollHeight;
}

// Copy SQL
document.getElementById("copySqlBtn").addEventListener("click", async () => {
  if (!state.lastSql) return;
  try {
    await navigator.clipboard.writeText(state.lastSql);
    const btn = document.getElementById("copySqlBtn");
    btn.textContent = "Copied!";
    setTimeout(() => (btn.textContent = "Copy SQL"), 1500);
  } catch (_) {}
});

// Feedback buttons (Data Flywheel)
async function sendFeedback(rating) {
  if (!state.currentTraceId) return;
  const res = await fetch(`/api/traces/${encodeURIComponent(state.currentTraceId)}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rating }),
  });
  if (res.ok) {
    document.getElementById("fbUpBtn").classList.toggle("active", rating === "up");
    document.getElementById("fbDownBtn").classList.toggle("active", rating === "down");
    document.getElementById("fbStatus").textContent = "Saved to trace log ✓";
  }
}

document.getElementById("fbUpBtn").addEventListener("click", () => sendFeedback("up"));
document.getElementById("fbDownBtn").addEventListener("click", () => sendFeedback("down"));

// Ask submit
document.getElementById("askForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const question = questionInput.value.trim();
  if (!question) return;

  const submitBtn = document.getElementById("askSubmitBtn");
  const loadingBox = document.getElementById("loadingBox");
  const errorBox = document.getElementById("errorBox");
  const resultArea = document.getElementById("resultArea");

  submitBtn.disabled = true;
  loadingBox.classList.remove("hidden");
  errorBox.classList.add("hidden");

  try {
    const resp = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history: state.history }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || `Request failed (${resp.status})`);
    }

    // Update short-term history for clarification follow-ups
    state.history.push({ role: "user", content: question });
    state.history.push({ role: "assistant", content: data.answer || "" });
    if (state.history.length > 6) state.history = state.history.slice(-6);
    renderHistory();

    renderResult(data);
    resultArea.classList.remove("hidden");
    loadHealth();
  } catch (err) {
    errorBox.textContent = err.message || "Unexpected error.";
    errorBox.classList.remove("hidden");
  } finally {
    submitBtn.disabled = false;
    loadingBox.classList.add("hidden");
  }
});

function capabilityPillClass(cap) {
  if (cap === "answer_from_query") return "pill pill-green";
  if (cap === "ask_clarifying_question") return "pill pill-amber";
  return "pill pill-red";
}

function renderResult(data) {
  state.currentTraceId = data.trace_id;
  state.lastSql = data.sql || "";

  document.getElementById("fbUpBtn").classList.remove("active");
  document.getElementById("fbDownBtn").classList.remove("active");
  document.getElementById("fbStatus").textContent = "";

  const ansEl = document.getElementById("answerBody");
  ansEl.textContent = data.answer || "";
  ansEl.dir = data.language === "fa" || isPersian(data.answer) ? "rtl" : "ltr";

  const capBadge = document.getElementById("capabilityBadge");
  capBadge.textContent = data.capability;
  capBadge.className = capabilityPillClass(data.capability);

  document.getElementById("latencyBadge").textContent = `${data.total_latency_ms || 0} ms`;
  document.getElementById("traceIdBadge").textContent = `trace: ${data.trace_id}`;

  const sqlEl = document.getElementById("sqlBody");
  sqlEl.textContent = data.sql
    ? data.sql
    : `-- No SQL generated or executed (${data.capability})`;

  // Rows table
  const exec = data.execution || {};
  const rowsCard = document.getElementById("rowsCard");
  const rowsTable = document.getElementById("rowsTable");
  const cols = exec.columns || [];
  const rows = exec.rows || [];

  if (exec.executed && cols.length) {
    rowsCard.classList.remove("hidden");
    document.getElementById("rowCountBadge").textContent =
      `${exec.row_count} row(s)` + (exec.truncated ? " (truncated)" : "");
    const thead = `<thead><tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>`;
    const tbody = rows.length
      ? `<tbody>${rows
          .map(
            (r) =>
              `<tr>${r
                .map((cell) => {
                  const s = cell === null ? "NULL" : String(cell);
                  const dir = isPersian(s) ? "rtl" : "ltr";
                  return `<td dir="${dir}">${escapeHtml(s)}</td>`;
                })
                .join("")}</tr>`
          )
          .join("")}</tbody>`
      : `<tbody><tr><td colspan="${cols.length}">0 rows returned.</td></tr></tbody>`;
    rowsTable.innerHTML = thead + tbody;
  } else {
    rowsCard.classList.add("hidden");
    rowsTable.innerHTML = "";
  }

  // Creative Auto-Chart (pure inline SVG, zero external CDN)
  renderAutoChart(cols, rows);

  // Explainability panel
  document.getElementById("metaIntent").textContent = data.intent || "";
  document.getElementById("metaCapability").textContent = data.capability || "";
  const val = data.validation || {};
  const checks = val.checks || {};
  document.getElementById("metaValidation").innerHTML =
    val.status === "skipped"
      ? `<span class="pill pill-amber">Skipped (${escapeHtml(data.capability)})</span>`
      : `single: ${checks.single_statement ? "✓" : "✗"} · read-only AST: ${
          checks.read_only_ast ? "✓" : "✗"
        } · schema: ${checks.schema_check ? "✓" : "✗"} · dry-run: ${
          checks.dry_run ? "✓" : "✗"
        }` + (val.repair_attempts ? ` · repairs: ${val.repair_attempts}` : "");

  const ver = data.verification || {};
  document.getElementById("metaVerification").innerHTML = ver.passed
    ? `<span class="pill pill-green">Grounded ✓</span>`
    : `<span class="pill pill-amber">Unmatched numbers: ${escapeHtml((ver.unmatched_numbers || []).join(", "))}</span>`;

  const tcList = (data.columns_used && data.columns_used.length)
    ? data.columns_used
    : data.tables_used || [];
  document.getElementById("metaTablesCols").textContent = tcList.length ? tcList.join(", ") : "none";

  const ge = data.grounded_entities || {};
  const entityTags = [
    ...(ge.teams || []).map((t) => `${t.name} (${t.team_id})`),
    ...(ge.players || []).map((p) => `${p.name_fa} (${p.player_id})`),
    ...(ge.coaches || []).map((c) => `${c.name_fa} (${c.coach_id})`),
    ...(ge.referees || []).map((r) => `${r.name_fa} (${r.referee_id})`),
    ...(ge.stadiums || []).map((s) => `${s.name_fa} (${s.stadium_id})`),
  ];
  document.getElementById("metaEntities").textContent = entityTags.length ? entityTags.join(" · ") : "none";

  // 6-step loop timeline
  const timeline = document.getElementById("loopTimeline");
  timeline.innerHTML = (data.control_loop || [])
    .map(
      (st) => `
      <div class="loop-step ${escapeHtml(st.status)}">
        <div class="loop-step-title">${escapeHtml(st.step)}</div>
        <div>${escapeHtml(st.detail)}</div>
      </div>`
    )
    .join("");

  document.getElementById("dryRunBody").textContent = JSON.stringify(
    {
      dry_run_plan: val.dry_run_plan || [],
      validation_error: val.error,
      repair_errors: val.repair_errors || [],
      llm_usage: data.llm_usage || {},
    },
    null,
    2
  );
}

function renderAutoChart(cols, rows) {
  const card = document.getElementById("chartCard");
  const container = document.getElementById("chartContainer");
  if (!rows || rows.length < 2 || rows.length > 20 || cols.length < 2) {
    card.classList.add("hidden");
    container.innerHTML = "";
    return;
  }

  // Pick first text column as label and last numeric column (that isn't an ID/round) as value
  let labelIdx = -1;
  let valueIdx = -1;
  for (let c = 0; c < cols.length; c++) {
    const colLow = cols[c].toLowerCase();
    const isNum = rows.every((r) => typeof r[c] === "number" && !Number.isNaN(r[c]));
    if (!isNum && labelIdx === -1) labelIdx = c;
    if (isNum && !colLow.endsWith("_id") && colLow !== "round" && colLow !== "match_id") {
      valueIdx = c;
    }
  }
  if (labelIdx === -1 || valueIdx === -1) {
    card.classList.add("hidden");
    container.innerHTML = "";
    return;
  }

  const items = rows.map((r) => ({ label: String(r[labelIdx]), value: Number(r[valueIdx]) }));
  const maxVal = Math.max(...items.map((x) => Math.abs(x.value)), 1);
  const rowH = 30;
  const width = 620;
  const labelW = 190;
  const barMaxW = 340;
  const height = items.length * rowH + 24;

  const bars = items
    .map((it, idx) => {
      const y = 14 + idx * rowH;
      const bw = Math.max(2, Math.round((Math.max(0, it.value) / maxVal) * barMaxW));
      const shortLabel = it.label.length > 24 ? it.label.slice(0, 23) + "…" : it.label;
      return `
        <text x="${labelW - 10}" y="${y + 15}" text-anchor="end" font-size="12" fill="#0f172a">${escapeHtml(shortLabel)}</text>
        <rect x="${labelW}" y="${y + 2}" width="${bw}" height="18" rx="4" fill="#2563eb" />
        <text x="${labelW + bw + 8}" y="${y + 15}" font-size="12" font-weight="600" fill="#1e293b">${escapeHtml(it.value)}</text>
      `;
    })
    .join("");

  container.innerHTML = `<svg width="100%" viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">${bars}</svg>`;
  card.classList.remove("hidden");
}

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    if (!res.ok) return;
    const h = await res.json();
    document.getElementById("modelBadge").textContent =
      `Model: ${h.llm_model}` + (h.llm_configured ? "" : " (KEY MISSING)");
    document.getElementById("traceCountBadge").textContent = String(
      (h.trace_stats && h.trace_stats.total_traces) || 0
    );
  } catch (_) {}
}

async function loadTraces() {
  const res = await fetch("/api/traces?limit=40");
  if (!res.ok) return;
  const data = await res.json();
  const st = data.stats || {};
  const byCap = st.by_capability || {};
  document.getElementById("traceStatsBar").innerHTML = `
    <span class="pill pill-blue">Total: ${st.total_traces || 0}</span>
    <span class="pill pill-green">answer_from_query: ${byCap.answer_from_query || 0}</span>
    <span class="pill pill-amber">ask_clarifying_question: ${byCap.ask_clarifying_question || 0}</span>
    <span class="pill pill-red">refuse_write: ${byCap.refuse_write || 0}</span>
    <span class="pill pill-red">refuse_out_of_scope: ${byCap.refuse_out_of_scope || 0}</span>
    <span class="pill pill-muted">👍 ${st.feedback_up || 0} · 👎 ${st.feedback_down || 0}</span>
  `;
  const list = document.getElementById("tracesList");
  list.innerHTML = (data.traces || [])
    .map(
      (t) => `
      <div class="trace-item">
        <div class="card-head">
          <strong>${escapeHtml(t.question)}</strong>
          <div>
            <span class="${capabilityPillClass(t.capability)}">${escapeHtml(t.capability)}</span>
            <span class="pill pill-muted">${escapeHtml(t.intent)}</span>
            <span class="pill pill-muted">${t.execution ? t.execution.row_count : 0} rows</span>
          </div>
        </div>
        ${t.sql ? `<pre class="sql-code">${escapeHtml(t.sql)}</pre>` : ""}
        <div style="margin-top:6px;font-size:0.86rem;color:#334155;">${escapeHtml(t.answer)}</div>
      </div>`
    )
    .join("");
}

document.getElementById("refreshTracesBtn").addEventListener("click", loadTraces);

let schemaLoaded = false;
async function loadSchema() {
  if (schemaLoaded) return;
  const res = await fetch("/api/schema");
  if (!res.ok) return;
  const data = await res.json();
  schemaLoaded = true;
  document.getElementById("schemaGrid").innerHTML = (data.relations || [])
    .map(
      (rel) => `
      <div class="schema-box">
        <h4><span>${escapeHtml(rel.name)}</span><span class="pill pill-muted">${escapeHtml(rel.type)}</span></h4>
        <div>${rel.columns.map((c) => `<code>${escapeHtml(c)}</code>`).join(", ")}</div>
      </div>`
    )
    .join("");
}

loadHealth();