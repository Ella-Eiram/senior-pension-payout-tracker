// Small helpers shared by every page. Talks to the system's own REST API.
(function () {
  "use strict";
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";

  async function api(method, url, body) {
    const options = { method, headers: { Accept: "application/json", "X-CSRF-Token": csrf }, credentials: "same-origin" };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, options);
    } catch (err) {
      throw new Error("Cannot reach the server. Check your connection and try again.");
    }
    if (res.status === 204) return null;
    let data = null;
    try { data = await res.json(); } catch (err) { /* not JSON */ }
    if (!res.ok) {
      const error = new Error((data && data.error) || `Request failed (${res.status})`);
      error.status = res.status;
      error.field = data && data.field;
      throw error;
    }
    return data;
  }

  function message(target, text, kind) {
    if (!target) return;
    target.innerHTML = "";
    const div = document.createElement("div");
    div.className = `flash ${kind}`;
    div.setAttribute("role", kind === "error" ? "alert" : "status");
    div.textContent = text;
    target.appendChild(div);
  }

  function escapeHtml(text) {
    return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  // Confirm before destructive form submissions: <form data-confirm="...">
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    const button = form.querySelector('button[type="submit"]');
    if (button && !form.dataset.noBusy) {
      button.setAttribute("aria-busy", "true");
    }
  });

  window.Pensyon = { api, message, escapeHtml };
})();
