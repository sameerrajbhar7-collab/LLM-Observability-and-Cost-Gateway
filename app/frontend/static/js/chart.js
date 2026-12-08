(function (global) {
  function catmullRomToBezierPath(points) {
    if (points.length === 0) return "";
    if (points.length === 1) return `M ${points[0].x} ${points[0].y}`;

    let d = `M ${points[0].x.toFixed(2)} ${points[0].y.toFixed(2)}`;
    for (let i = 0; i < points.length - 1; i++) {
      const p0 = points[Math.max(0, i - 1)];
      const p1 = points[i];
      const p2 = points[i + 1];
      const p3 = points[Math.min(points.length - 1, i + 2)];

      const cp1x = p1.x + (p2.x - p0.x) / 6;
      const cp1y = p1.y + (p2.y - p0.y) / 6;
      const cp2x = p2.x - (p3.x - p1.x) / 6;
      const cp2y = p2.y - (p3.y - p1.y) / 6;

      d += ` C ${cp1x.toFixed(2)} ${cp1y.toFixed(2)}, ${cp2x.toFixed(2)} ${cp2y.toFixed(2)}, ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`;
    }
    return d;
  }

  function renderCostChart(containerId, dataPoints) {
    const container = document.getElementById(containerId);
    if (!container) return;

    const tooltip = document.getElementById("chart-tooltip");
    const tooltipDate = document.getElementById("tooltip-date");
    const tooltipCost = document.getElementById("tooltip-cost");

    const oldSvg = container.querySelector("svg");
    if (oldSvg) oldSvg.remove();

    const width = Math.max(container.clientWidth || 720, 320);
    const height = Math.max(container.clientHeight || 190, 140);
    const pad = { top: 14, right: 20, bottom: 26, left: 42 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    const maxCost = Math.max(10, ...dataPoints.map((d) => Number(d.cost || 0)));
    const yMax = maxCost <= 10 ? 10 : Math.ceil(maxCost / 2) * 2;
    const step = yMax <= 10 ? 2 : Math.ceil(yMax / 5);

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "100%");
    svg.style.display = "block";
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);

    // Gradient definition
    const defs = document.createElementNS(ns, "defs");
    const grad = document.createElementNS(ns, "linearGradient");
    grad.setAttribute("id", "costAreaGrad");
    grad.setAttribute("x1", "0");
    grad.setAttribute("y1", "0");
    grad.setAttribute("x2", "0");
    grad.setAttribute("y2", "1");

    const stop1 = document.createElementNS(ns, "stop");
    stop1.setAttribute("offset", "0%");
    stop1.setAttribute("stop-color", "#1D6FEA");
    stop1.setAttribute("stop-opacity", "0.22");

    const stop2 = document.createElementNS(ns, "stop");
    stop2.setAttribute("offset", "100%");
    stop2.setAttribute("stop-color", "#1D6FEA");
    stop2.setAttribute("stop-opacity", "0.0");

    grad.appendChild(stop1);
    grad.appendChild(stop2);
    defs.appendChild(grad);
    svg.appendChild(defs);

    // Horizontal dashed gridlines & Y ticks
    for (let val = 0; val <= yMax; val += step) {
      const y = pad.top + plotH - (val / yMax) * plotH;
      const line = document.createElementNS(ns, "line");
      line.setAttribute("x1", String(pad.left));
      line.setAttribute("x2", String(width - pad.right));
      line.setAttribute("y1", y.toFixed(2));
      line.setAttribute("y2", y.toFixed(2));
      line.setAttribute("stroke", "#E2E8F0");
      line.setAttribute("stroke-dasharray", "3 3");
      svg.appendChild(line);

      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", String(pad.left - 8));
      label.setAttribute("y", (y + 4).toFixed(2));
      label.setAttribute("text-anchor", "end");
      label.setAttribute("fill", "#475569");
      label.setAttribute("font-size", "12");
      label.textContent = `$${val}`;
      svg.appendChild(label);
    }

    if (dataPoints.length === 0) {
      container.appendChild(svg);
      return;
    }

    const coords = dataPoints.map((pt, idx) => {
      const ratio = dataPoints.length === 1 ? 0.5 : idx / (dataPoints.length - 1);
      const x = pad.left + ratio * plotW;
      const y = pad.top + plotH - (Number(pt.cost || 0) / yMax) * plotH;
      return { x, y, ...pt };
    });

    const linePathStr = catmullRomToBezierPath(coords);
    const baselineY = (pad.top + plotH).toFixed(2);
    const areaPathStr =
      `${linePathStr} L ${coords[coords.length - 1].x.toFixed(2)} ${baselineY}` +
      ` L ${coords[0].x.toFixed(2)} ${baselineY} Z`;

    const areaPath = document.createElementNS(ns, "path");
    areaPath.setAttribute("d", areaPathStr);
    areaPath.setAttribute("fill", "url(#costAreaGrad)");
    svg.appendChild(areaPath);

    const linePath = document.createElementNS(ns, "path");
    linePath.setAttribute("d", linePathStr);
    linePath.setAttribute("fill", "none");
    linePath.setAttribute("stroke", "#1D6FEA");
    linePath.setAttribute("stroke-width", "2.4");
    svg.appendChild(linePath);

    // X-axis labels (thin labels for 30d/90d so they stay readable)
    const labelStride = Math.max(1, Math.ceil(coords.length / 8));
    coords.forEach((pt, idx) => {
      if (idx % labelStride === 0 || idx === coords.length - 1) {
        const xTxt = document.createElementNS(ns, "text");
        xTxt.setAttribute("x", pt.x.toFixed(2));
        xTxt.setAttribute("y", String(height - 6));
        xTxt.setAttribute("text-anchor", "middle");
        xTxt.setAttribute("fill", "#475569");
        xTxt.setAttribute("font-size", "12");
        xTxt.textContent = pt.label;
        svg.appendChild(xTxt);
      }

      // Interactive dot marker
      const dot = document.createElementNS(ns, "circle");
      dot.setAttribute("cx", pt.x.toFixed(2));
      dot.setAttribute("cy", pt.y.toFixed(2));
      dot.setAttribute("r", coords.length > 15 ? "3" : "4.2");
      dot.setAttribute("fill", "#1D6FEA");
      dot.setAttribute("stroke", "#FFFFFF");
      dot.setAttribute("stroke-width", "1.5");
      dot.style.cursor = "pointer";

      dot.addEventListener("mouseenter", () => {
        dot.setAttribute("r", "6");
        if (tooltip && tooltipDate && tooltipCost) {
          tooltipDate.textContent = pt.date;
          tooltipCost.textContent = `$${Number(pt.cost).toFixed(2)} USD`;
          tooltip.style.display = "block";
          const leftPos = Math.min(Math.max(8, pt.x - 48), width - 130);
          const topPos = Math.max(4, pt.y - 52);
          tooltip.style.left = `${leftPos}px`;
          tooltip.style.top = `${topPos}px`;
        }
      });

      dot.addEventListener("mouseleave", () => {
        dot.setAttribute("r", coords.length > 15 ? "3" : "4.2");
        if (tooltip) tooltip.style.display = "none";
      });

      svg.appendChild(dot);
    });

    container.appendChild(svg);
  }

  global.GatewayChart = { renderCostChart };
})(window);
