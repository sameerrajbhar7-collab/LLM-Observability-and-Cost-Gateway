(function () {
  function escapeHtml(str) {
    return String(str)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("chat-form");
    const input = document.getElementById("chat-question");
    const submitBtn = document.getElementById("chat-submit");
    const historyEl = document.getElementById("chat-history");

    if (!form) return;

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const question = (input.value || "").trim();
      if (!question) return;

      submitBtn.disabled = true;
      submitBtn.textContent = "Asking...";

      try {
        const res = await fetch("/v1/chat/completions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            messages: [{ role: "user", content: question }],
          }),
        });

        const data = await res.json();
        const isBlocked = data.status === "Blocked";
        const card = document.createElement("div");
        card.className = `chat-msg-card ${isBlocked ? "chat-msg-blocked" : ""}`;
        card.innerHTML = `
          <div class="chat-msg-meta">
            <strong style="color:#0F1B3D;">${escapeHtml(question)}</strong>
          </div>
          <div style="line-height:1.6;color:${isBlocked ? "#DC2626" : "#1E293B"};">
            ${escapeHtml(data.answer)}
          </div>`;
        historyEl.prepend(card);
        input.value = "";
      } catch (err) {
        const card = document.createElement("div");
        card.className = "chat-msg-card chat-msg-blocked";
        card.textContent = `Request failed: ${err}`;
        historyEl.prepend(card);
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Ask";
      }
    });
  });
})();
