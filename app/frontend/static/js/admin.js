(function () {
  let hasAnimated = false;
  let lastChartPoints = [];

  function animateValue(el, target, formatter, durationMs = 600) {
    if (!el) return;
    if (hasAnimated) {
      el.textContent = formatter(target);
      return;
    }
    const start = performance.now();
    function step(now) {
      const progress = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      el.textContent = formatter(target * eased);
      if (progress < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  async function loadMetrics() {
    const res = await fetch("/api/metrics");
    if (res.status === 401) {
      window.location.href = "/login";
      return;
    }
    if (!res.ok) return;
    const m = await res.json();

    animateValue(
      document.getElementById("kpi-total-cost"),
      Number(m.total_cost),
      (v) => `$${v.toFixed(2)}`
    );
    const costSub = document.getElementById("kpi-total-cost-sub");
    if (costSub) {
      const arrow = m.cost_change_pct <= 0 ? "↓" : "↑";
      costSub.textContent = `${arrow} ${Math.round(m.cost_change_pct)}% vs last week`;
      costSub.className = `kpi-sub ${m.cost_change_pct <= 0 ? "tone-green" : "tone-red"}`;
    }

    animateValue(
      document.getElementById("kpi-p95-latency"),
      Number(m.p95_latency_sec),
      (v) => `${v.toFixed(1)} s`
    );
    const latSub = document.getElementById("kpi-p95-latency-sub");
    if (latSub) {
      latSub.textContent = `Proxy adds ${Math.round(m.proxy_overhead_ms)} ms`;
    }

    animateValue(
      document.getElementById("kpi-cache-hit"),
      Number(m.cache_hit_rate_pct),
      (v) => `${Math.round(v)}%`
    );
    const cacheSub = document.getElementById("kpi-cache-hit-sub");
    if (cacheSub) {
      cacheSub.textContent = `↑ $${Math.round(m.saved_usd)} saved`;
    }

    animateValue(
      document.getElementById("kpi-quality"),
      Number(m.avg_quality),
      (v) => `${v.toFixed(1)} / 5`
    );
    const qualSub = document.getElementById("kpi-quality-sub");
    if (qualSub) {
      qualSub.textContent = `${m.open_alerts} alerts open`;
    }

    hasAnimated = true;
  }

  async function loadChart() {
    const select = document.getElementById("chart-range-select");
    const days = select ? Number(select.value) : 7;
    const res = await fetch(`/api/cost-per-day?days=${days}`);
    if (!res.ok) return;
    lastChartPoints = await res.json();
    window.GatewayChart.renderCostChart("cost-chart-container", lastChartPoints);
  }

  async function loadRequests() {
    const res = await fetch("/api/requests?limit=100");
    if (!res.ok) return;
    const rows = await res.json();
    window.GatewayTable.setRows(rows);
  }

  async function refreshAll() {
    await Promise.all([loadMetrics(), loadChart(), loadRequests()]);
  }

  document.addEventListener("DOMContentLoaded", () => {
    window.GatewayTable.init();

    const rangeSelect = document.getElementById("chart-range-select");
    if (rangeSelect) {
      rangeSelect.addEventListener("change", loadChart);
    }

    window.addEventListener("resize", () => {
      if (lastChartPoints.length > 0) {
        window.GatewayChart.renderCostChart("cost-chart-container", lastChartPoints);
      }
    });

    refreshAll();
    // Auto-refresh every 10 seconds
    setInterval(refreshAll, 10000);
  });
})();
