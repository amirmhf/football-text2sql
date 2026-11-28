const state = {
  history: [],
  currentTraceId: null,
  lastSql: "",
  schemaRelations: [],
  loadedTraces: [],
};

const PERSIAN_RE = /[\u0600-\u06FF]/;

function isPersian(text) {
  return PERSIAN_RE.test(text || "");
}

function formatSqlForDisplay(sql) {
  if (!sql) return "";
  if (sql.includes("\n")) return sql;
  if (sql.length < 72) return sql;
  return sql.replace(
    /\s+(FROM|LEFT JOIN|INNER JOIN|RIGHT JOIN|JOIN|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT)\b/g,
    "\n$1"
  );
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

// Auto-direction on input + Ctrl+Enter submit shortcut
const questionInput = document.getElementById("questionInput");
function syncInputDirection() {
  const val = questionInput.value || "";
  questionInput.dir = val.trim() ? (isPersian(val) ? "rtl" : "ltr") : "ltr";
}
syncInputDirection();
questionInput.addEventListener("input", syncInputDirection);
questionInput.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    document.getElementById("askForm").requestSubmit();
  }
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
  questionInput.dir = "ltr";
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
      const roleClass = m.role === "user" ? "user" : "assistant";
      const roleLabel = m.role === "user" ? "You" : "Assistant";
      return `
        <div class="chat-bubble ${roleClass}">
          <div class="chat-role-row">
            <span class="chat-role-badge">${roleLabel}</span>
          </div>
          <div class="chat-msg-text" dir="${dir}">${escapeHtml(m.content)}</div>
        </div>`;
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
    btn.textContent = "Copied ✓";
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

    // Update short-term history and clear input for easy follow-ups
    state.history.push({ role: "user", content: question });
    state.history.push({ role: "assistant", content: data.answer || "" });
    if (state.history.length > 6) state.history = state.history.slice(-6);
    renderHistory();

    questionInput.value = "";
    questionInput.dir = "ltr";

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
  if (cap === "answer_from_query") return "pill pill-emerald";
  if (cap === "ask_clarifying_question") return "pill pill-amber";
  return "pill pill-red";
}

function answerCardAccentClass(cap) {
  if (cap === "answer_from_query") return "card answer-card cap-query";
  if (cap === "ask_clarifying_question") return "card answer-card cap-clarify";
  return "card answer-card cap-refuse";
}

function renderResult(data) {
  state.currentTraceId = data.trace_id;
  state.lastSql = data.sql || "";

  document.getElementById("fbUpBtn").classList.remove("active");
  document.getElementById("fbDownBtn").classList.remove("active");
  document.getElementById("fbStatus").textContent = "";

  document.getElementById("answerCard").className = answerCardAccentClass(data.capability);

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
    ? formatSqlForDisplay(data.sql)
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

  // Native HTML/CSS Auto-Chart (supports Persian & English cleanly)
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
    ? `<span class="pill pill-emerald">Grounded ✓</span>`
    : `<span class="pill pill-amber">Unmatched numbers: ${escapeHtml((ver.unmatched_numbers || []).join(", "))}</span>`;

  const tcList =
    data.columns_used && data.columns_used.length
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
  document.getElementById("metaEntities").textContent = entityTags.length
    ? entityTags.join(" · ")
    : "none";

  // 6-step loop timeline
  const timeline = document.getElementById("loopTimeline");
  timeline.innerHTML = (data.control_loop || [])
    .map(
      (st) => `
      <div class="loop-step ${escapeHtml(st.status)}">
        <div class="loop-step-title">
          <span>${escapeHtml(st.step)}</span>
          <span class="loop-step-status">${escapeHtml(st.status)}</span>
        </div>
        <div dir="${isPersian(st.detail) ? 'rtl' : 'ltr'}">${escapeHtml(st.detail)}</div>
      </div>`
    )
    .join("");

  document.getElementById("dryRunBody").textContent = JSON.stringify(
    {
      prompt_versions: data.prompt_versions || {},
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

  // Pick text label columns (combine player + team if 2 text cols) and last numeric metric
  const textIndices = [];
  let valueIdx = -1;
  for (let c = 0; c < cols.length; c++) {
    const colLow = cols[c].toLowerCase();
    const isNum = rows.every((r) => typeof r[c] === "number" && !Number.isNaN(r[c]));
    if (!isNum && textIndices.length < 2) textIndices.push(c);
    if (
      isNum &&
      !colLow.endsWith("_id") &&
      colLow !== "round" &&
      colLow !== "match_id" &&
      colLow !== "added_time"
    ) {
      valueIdx = c;
    }
  }
  if (!textIndices.length || valueIdx === -1) {
    card.classList.add("hidden");
    container.innerHTML = "";
    return;
  }

  const items = rows.map((r) => {
    const label =
      textIndices.length === 2
        ? `${r[textIndices[0]]} · ${r[textIndices[1]]}`
        : String(r[textIndices[0]]);
    return { label, value: Number(r[valueIdx]) };
  });
  const maxVal = Math.max(...items.map((x) => Math.abs(x.value)), 1);

  container.innerHTML = items
    .map((it, idx) => {
      const pct = Math.max(4, Math.round((Math.max(0, it.value) / maxVal) * 100));
      const dir = isPersian(it.label) ? "rtl" : "ltr";
      return `
        <div class="bar-row">
          <span class="bar-rank">#${idx + 1}</span>
          <span class="bar-label" dir="${dir}" title="${escapeHtml(it.label)}">${escapeHtml(it.label)}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
          <span class="bar-val">${escapeHtml(it.value)}</span>
        </div>`;
    })
    .join("");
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
    if (h.stats) {
      document.getElementById("statTeams").textContent = String(h.stats.teams ?? 18);
      document.getElementById("statPlayed").textContent = String(h.stats.finished_matches ?? 95);
      document.getElementById("statTotalMatches").textContent = String(h.stats.total_matches ?? 306);
      document.getElementById("statPlayers").textContent = String(h.stats.players ?? 531);
    }
  } catch (_) {}
}

async function loadTraces() {
  const res = await fetch("/api/traces?limit=40");
  if (!res.ok) return;
  const data = await res.json();
  const st = data.stats || {};
  const byCap = st.by_capability || {};
  document.getElementById("traceStatsBar").innerHTML = `
    <span class="pill pill-sky">Total: ${st.total_traces || 0}</span>
    <span class="pill pill-emerald">answer_from_query: ${byCap.answer_from_query || 0}</span>
    <span class="pill pill-amber">ask_clarifying_question: ${byCap.ask_clarifying_question || 0}</span>
    <span class="pill pill-red">refuse_write: ${byCap.refuse_write || 0}</span>
    <span class="pill pill-red">refuse_out_of_scope: ${byCap.refuse_out_of_scope || 0}</span>
    <span class="pill pill-muted">👍 ${st.feedback_up || 0} · 👎 ${st.feedback_down || 0}</span>
  `;

  const traces = data.traces || [];
  state.loadedTraces = traces;
  const list = document.getElementById("tracesList");
  if (!traces.length) {
    list.innerHTML = `<p style="color:#64748b;font-size:0.9rem;">No queries executed yet. Ask a question in the first tab to populate traces.</p>`;
    return;
  }

  list.innerHTML = traces
    .map((t, idx) => {
      const qDir = isPersian(t.question) ? "rtl" : "ltr";
      const aDir = isPersian(t.answer) ? "rtl" : "ltr";
      const fbBadge =
        t.feedback && t.feedback.rating
          ? `<span class="pill pill-sky">${t.feedback.rating === "up" ? "👍 Accurate" : "👎 Issue"}</span>`
          : "";
      const sqlBlock = t.sql
        ? `<div class="sql-window" style="margin-top:8px;">
             <div class="sql-window-bar">
               <span class="dot red"></span><span class="dot amber"></span><span class="dot green"></span>
               <span class="sql-lang-tag">SQLite · Read-Only</span>
               <button type="button" class="btn-copy-inline" data-trace-copy="${idx}">Copy SQL</button>
             </div>
             <pre class="sql-code">${escapeHtml(formatSqlForDisplay(t.sql))}</pre>
           </div>`
        : "";
      return `
        <div class="trace-item">
          <div class="trace-question" dir="${qDir}">${escapeHtml(t.question)}</div>
          <div class="trace-meta-row">
            <span class="${capabilityPillClass(t.capability)}">${escapeHtml(t.capability)}</span>
            <span class="pill pill-muted">${escapeHtml(t.intent)}</span>
            <span class="pill pill-muted">${t.execution ? t.execution.row_count : 0} rows</span>
            <span class="pill pill-muted">${t.total_latency_ms || 0} ms</span>
            ${fbBadge}
          </div>
          ${sqlBlock}
          <div class="trace-answer" dir="${aDir}">${escapeHtml(t.answer)}</div>
        </div>`;
    })
    .join("");

  list.querySelectorAll("[data-trace-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = Number(btn.dataset.traceCopy);
      const rawSql = state.loadedTraces[idx] && state.loadedTraces[idx].sql;
      if (!rawSql) return;
      try {
        await navigator.clipboard.writeText(rawSql);
        btn.textContent = "Copied ✓";
        setTimeout(() => (btn.textContent = "Copy SQL"), 1500);
      } catch (_) {}
    });
  });
}

document.getElementById("refreshTracesBtn").addEventListener("click", loadTraces);

function renderSchema(filterText = "") {
  const q = filterText.trim().toLowerCase();
  const filtered = state.schemaRelations.filter(
    (rel) =>
      !q ||
      rel.name.toLowerCase().includes(q) ||
      rel.columns.some((c) => c.toLowerCase().includes(q))
  );
  const tables = filtered.filter((r) => r.type === "table");
  const views = filtered.filter((r) => r.type === "view");

  document.getElementById("tablesCountPill").textContent = String(tables.length);
  document.getElementById("viewsCountPill").textContent = String(views.length);

  const renderGroup = (items) =>
    items.length
      ? items
          .map(
            (rel) => `
          <div class="schema-box">
            <h4>
              <span>${escapeHtml(rel.name)}</span>
              <span class="pill ${rel.type === "view" ? "pill-sky" : "pill-emerald"}">${escapeHtml(rel.type)}</span>
            </h4>
            <div class="schema-cols">
              ${rel.columns.map((c) => `<span class="col-tag">${escapeHtml(c)}</span>`).join("")}
            </div>
          </div>`
          )
          .join("")
      : `<p style="color:#64748b;font-size:0.86rem;">No matching items.</p>`;

  document.getElementById("schemaTablesGrid").innerHTML = renderGroup(tables);
  document.getElementById("schemaViewsGrid").innerHTML = renderGroup(views);
}

document.getElementById("schemaSearchInput").addEventListener("input", (e) => {
  renderSchema(e.target.value);
});

async function loadSchema() {
  if (state.schemaRelations.length) return;
  const res = await fetch("/api/schema");
  if (!res.ok) return;
  const data = await res.json();
  state.schemaRelations = data.relations || [];
  renderSchema();
}

loadHealth();
