"use strict";
const form = document.getElementById("form");
const input = document.getElementById("url");
const msg = document.getElementById("msg");
const totals = document.getElementById("totals");
const rows = document.getElementById("rows");

function cell(text) {
  const td = document.createElement("td");
  td.textContent = text;
  return td;
}

async function loadStats() {
  try {
    const r = await fetch("/api/stats");
    if (!r.ok) throw new Error("HTTP " + r.status);
    const s = await r.json();
    totals.textContent = s.total_links + " links, " + s.total_clicks + " clicks";
    rows.replaceChildren();
    for (const l of s.recent) {
      const tr = document.createElement("tr");
      const tdShort = document.createElement("td");
      const a = document.createElement("a");
      a.href = "/r/" + l.code;
      a.textContent = "/r/" + l.code;
      tdShort.appendChild(a);
      tr.appendChild(tdShort);
      tr.appendChild(cell(l.url));
      tr.appendChild(cell(String(l.clicks)));
      rows.appendChild(tr);
    }
  } catch (e) {
    totals.textContent = "Could not load stats.";
  }
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  msg.textContent = "";
  try {
    const r = await fetch("/api/shorten", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: input.value.trim() }),
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) {
      msg.textContent = "Error: " + (typeof body.detail === "string" ? body.detail : "request rejected");
      return;
    }
    msg.textContent = "Short link: " + location.origin + body.path;
    input.value = "";
    loadStats();
  } catch (e) {
    msg.textContent = "Could not reach the service.";
  }
});

loadStats();
