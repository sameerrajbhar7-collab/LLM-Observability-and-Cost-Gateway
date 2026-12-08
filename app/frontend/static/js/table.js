(function (global) {
  const PAGE_SIZE = 5;

  let allRows = [];
  let sortKey = null;
  let sortAsc = true;
  let currentPage = 1;

  function maskPii(text) {
    return String(text || "")
      .replace(/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b/g, "[EMAIL_REDACTED]")
      .replace(/\b\d{3}-\d{2}-\d{4}\b/g, "[SSN_REDACTED]")
      .replace(/\b(?:\d{4}[-\s]?){3}\d{4}\b/g, "[CARD_REDACTED]")
      .replace(/\b(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)?\d{3}[-.\s]?\d{4}\b/g, "[PHONE_REDACTED]");
  }

  function truncateText(text, maxLen = 40) {
    const clean = maskPii(text).replace(/\s+/g, " ").trim();
    if (clean.length <= maxLen) return { short: clean, full: clean, masked: clean !== text };
    return { short: `${clean.slice(0, maxLen - 1)}…`, full: clean, masked: clean !== text };
  }

  function escapeHtml(str) {
    return String(str)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function renderScorePill(score) {
    if (score === null || score === undefined) {
      return '<span class="score-pill score-grey">–</span>';
    }
    const val = Number(score);
    let cls = "score-orange";
    if (val >= 4.0) cls = "score-green";
    else if (val >= 3.0) cls = "score-yellow";
    return `<span class="score-pill ${cls}">${val.toFixed(1)}</span>`;
  }

  function renderStatusBadge(status) {
    const norm = String(status || "").toLowerCase();
    if (norm === "success") {
      return `
        <span class="status-badge status-success">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="#16A34A"><circle cx="12" cy="12" r="10"/><path d="M9 12l2 2 4-4" stroke="#fff" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
          Success
        </span>`;
    }
    if (norm === "blocked") {
      return `
        <span class="status-badge status-blocked">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="#DC2626"><circle cx="12" cy="12" r="10"/><path d="M15 9l-6 6M9 9l6 6" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/></svg>
          Blocked
        </span>`;
    }
    return `
      <span class="status-badge status-completed">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="#1D6FEA"><circle cx="12" cy="12" r="10"/><path d="M12 8v8M8 12h8" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/></svg>
        Completed
      </span>`;
  }

  function getSortedRows() {
    if (!sortKey) return [...allRows];
    const copy = [...allRows];
    copy.sort((a, b) => {
      let cmp = 0;
      if (sortKey === "question" || sortKey === "model" || sortKey === "status") {
        cmp = String(a[sortKey] || "").localeCompare(String(b[sortKey] || ""));
      } else if (sortKey === "score") {
        const sa = a.score === null || a.score === undefined ? -1 : Number(a.score);
        const sb = b.score === null || b.score === undefined ? -1 : Number(b.score);
        cmp = sa - sb;
      } else {
        cmp = Number(a[sortKey] || 0) - Number(b[sortKey] || 0);
      }
      return sortAsc ? cmp : -cmp;
    });
    return copy;
  }

  function render() {
    const tbody = document.getElementById("requests-tbody");
    const pageInfo = document.getElementById("pagination-info");
    const totalLabel = document.getElementById("requests-total-label");
    const prevBtn = document.getElementById("prev-page-btn");
    const nextBtn = document.getElementById("next-page-btn");
    if (!tbody) return;

    const sorted = getSortedRows();
    const totalPages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
    currentPage = Math.min(currentPage, totalPages);

    const start = (currentPage - 1) * PAGE_SIZE;
    const pageRows = sorted.slice(start, start + PAGE_SIZE);

    if (totalLabel) totalLabel.textContent = `${sorted.length} logged requests`;
    if (pageInfo) pageInfo.textContent = `Page ${currentPage} of ${totalPages}`;
    if (prevBtn) prevBtn.disabled = currentPage <= 1;
    if (nextBtn) nextBtn.disabled = currentPage >= totalPages;

    if (pageRows.length === 0) {
      tbody.innerHTML =
        '<tr><td colspan="6" style="text-align:center;color:#64748B;padding:24px;">No requests logged yet.</td></tr>';
      return;
    }

    tbody.innerHTML = pageRows
      .map((row) => {
        const q = truncateText(row.question);
        const latencySec = (Number(row.latency_ms || 0) / 1000).toFixed(1);
        const piiBadge = q.masked ? '<span class="pii-tag">PII</span>' : "";
        return `
          <tr>
            <td class="question-cell" title="${escapeHtml(q.full)}">${escapeHtml(q.short)}${piiBadge}</td>
            <td>${escapeHtml(row.model)}</td>
            <td style="font-weight:500;">$${Number(row.cost || 0).toFixed(3)}</td>
            <td>${latencySec} s</td>
            <td>${renderScorePill(row.score)}</td>
            <td>${renderStatusBadge(row.status)}</td>
          </tr>`;
      })
      .join("");
  }

  function init() {
    document.querySelectorAll("#requests-table thead th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (sortKey === key) sortAsc = !sortAsc;
        else {
          sortKey = key;
          sortAsc = true;
        }
        currentPage = 1;
        render();
      });
    });

    const prevBtn = document.getElementById("prev-page-btn");
    const nextBtn = document.getElementById("next-page-btn");
    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        if (currentPage > 1) {
          currentPage--;
          render();
        }
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        currentPage++;
        render();
      });
    }
  }

  function setRows(rows) {
    allRows = rows || [];
    render();
  }

  global.GatewayTable = { init, setRows };
})(window);
