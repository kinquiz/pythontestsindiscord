/*
 * Dashboard client (vanilla JS, no build step or CDN, works offline).
 * API helper, sidebar, canvas bar chart, and one init function per page
 * (each exits early unless its page is open).
 */

const POLL_INTERVAL_MS = 7000;

/* ---------- API and formatting helpers ---------- */

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("unauthenticated");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${res.status})`);
  }
  if (res.status === 204) return null;
  return res.json();
}

function qs(params) {
  const usp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") usp.set(key, value);
  }
  const s = usp.toString();
  return s ? `?${s}` : "";
}

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatTs(unixSeconds) {
  if (!unixSeconds) return "—";
  return new Date(unixSeconds * 1000).toLocaleString();
}

function formatDuration(seconds) {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

/* ---------- sidebar ---------- */

function initSidebar() {
  const app = document.getElementById("app");
  const toggle = document.getElementById("sidebar-toggle");
  if (!app || !toggle) return;

  if (localStorage.getItem("sidebar-collapsed") === "1") {
    app.classList.add("sidebar-collapsed");
  }
  toggle.addEventListener("click", () => {
    app.classList.toggle("sidebar-collapsed");
    localStorage.setItem("sidebar-collapsed", app.classList.contains("sidebar-collapsed") ? "1" : "0");
  });
}

/* ---------- canvas bar chart ---------- */

function drawBarChart(canvas, labels, values, color) {
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, rect.width, rect.height);

  const w = rect.width, h = rect.height;
  const padding = { top: 10, right: 10, bottom: 24, left: 10 };
  const chartW = w - padding.left - padding.right;
  const chartH = h - padding.top - padding.bottom;
  const max = Math.max(1, ...values);
  const barGap = 4;
  const barW = Math.max(2, chartW / values.length - barGap);

  ctx.textBaseline = "alphabetic";
  values.forEach((value, i) => {
    const barH = (value / max) * chartH;
    const x = padding.left + i * (barW + barGap);
    const y = padding.top + (chartH - barH);
    ctx.fillStyle = color;
    ctx.globalAlpha = 0.85;
    ctx.fillRect(x, y, barW, barH);
    ctx.globalAlpha = 1;
  });

  /* Draw every n-th x-axis label so they don't overlap. */
  const labelEvery = Math.ceil(labels.length / 8);
  ctx.fillStyle = "#6b7280";
  ctx.font = "10px -apple-system, sans-serif";
  labels.forEach((label, i) => {
    if (i % labelEvery !== 0) return;
    const x = padding.left + i * (barW + barGap);
    ctx.fillText(label, x, h - 6);
  });
}

/* ---------- Overview ---------- */

async function initOverview() {
  const statsEl = document.getElementById("overview-stats");
  if (!statsEl) return;

  async function refresh() {
    try {
      const stats = await api("/api/stats");
      statsEl.querySelector("[data-stat=messages]").textContent = stats.total_messages_logged.toLocaleString();
      statsEl.querySelector("[data-stat=guilds]").textContent = stats.guild_count.toLocaleString();
      statsEl.querySelector("[data-stat=commands]").textContent = stats.commands_run_today.toLocaleString();
      statsEl.querySelector("[data-stat=warnings]").textContent = stats.warnings_issued.toLocaleString();

      document.getElementById("meta-uptime").textContent = formatDuration(stats.uptime_seconds);
      document.getElementById("meta-latency").textContent = stats.latency_ms != null ? `${stats.latency_ms} ms` : "—";
      document.getElementById("meta-members").textContent = stats.member_count.toLocaleString();
      document.getElementById("meta-bot-user").textContent = stats.bot_user || "—";

      const history = await api("/api/stats/history" + qs({ hours: 24 }));
      const canvas = document.getElementById("command-history-chart");
      if (canvas) {
        drawBarChart(canvas, history.buckets.map((b) => b.label), history.buckets.map((b) => b.count), "#3b82f6");
      }
    } catch (err) {
      console.error(err);
    }
  }

  await refresh();
  setInterval(refresh, POLL_INTERVAL_MS);
  window.addEventListener("resize", () => refresh());
}

/* ---------- Servers ---------- */

async function initServers() {
  const tbody = document.getElementById("servers-body");
  if (!tbody) return;

  async function refresh() {
    const data = await api("/api/guilds");
    if (!data.items.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="4">No servers connected.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.items
      .map(
        (g) => `
      <tr>
        <td>${escapeHtml(g.name)}</td>
        <td class="mono text-dim">${g.id}</td>
        <td>${g.member_count ?? "—"}</td>
        <td>
          <a class="btn btn-sm" href="/messages?guild_id=${g.id}">Messages</a>
          <a class="btn btn-sm" href="/moderation?guild_id=${g.id}">Moderation</a>
          <a class="btn btn-sm" href="/users?guild_id=${g.id}">Users</a>
        </td>
      </tr>`
      )
      .join("");
  }

  await refresh();
  setInterval(refresh, POLL_INTERVAL_MS * 2);
}

/* ---------- Messages ---------- */

async function initMessages() {
  const tbody = document.getElementById("messages-body");
  if (!tbody) return;

  const params = new URLSearchParams(window.location.search);
  let page = 1;
  const pageSize = 25;

  const form = document.getElementById("messages-filters");
  if (params.get("guild_id")) form.guild_id.value = params.get("guild_id");

  function currentFilters() {
    const f = new FormData(form);
    return {
      guild_id: f.get("guild_id") || undefined,
      channel_id: f.get("channel_id") || undefined,
      author_id: f.get("author_id") || undefined,
      q: f.get("q") || undefined,
      deleted_only: form.deleted_only.checked || undefined,
      start_date: f.get("start_date") || undefined,
      end_date: f.get("end_date") || undefined,
      page,
      page_size: pageSize,
    };
  }

  async function refresh() {
    const data = await api("/api/messages" + qs(currentFilters()));
    renderRows(data);
  }

  function renderRows(data) {
    if (!data.items.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="6">No messages match these filters.</td></tr>`;
    } else {
      tbody.innerHTML = data.items
        .map((m) => {
          const status = m.deleted_at
            ? '<span class="badge badge-red">Deleted</span>'
            : m.edited_at
            ? '<span class="badge badge-orange">Edited</span>'
            : '<span class="badge badge-green">Logged</span>';
          return `
        <tr data-id="${m.message_id}">
          <td class="content-preview">${escapeHtml(m.content) || '<span class="text-faint">(no text)</span>'}</td>
          <td class="mono text-dim">${m.author_id}</td>
          <td class="mono text-dim">${m.channel_id}</td>
          <td>${formatTs(m.created_at)}</td>
          <td>${status}</td>
          <td>
            <button class="btn btn-sm view-btn" data-id="${m.message_id}">View</button>
            ${m.deleted_at ? `<button class="btn btn-sm btn-success restore-btn" data-id="${m.message_id}">Restore</button>` : ""}
          </td>
        </tr>`;
        })
        .join("");
    }

    document.getElementById("messages-total").textContent = data.total;
    document.getElementById("messages-page").textContent = data.page;
    document.getElementById("messages-pages").textContent = Math.max(1, Math.ceil(data.total / data.page_size));
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    page = 1;
    refresh();
  });

  document.getElementById("messages-prev").addEventListener("click", () => {
    if (page > 1) { page -= 1; refresh(); }
  });
  document.getElementById("messages-next").addEventListener("click", () => {
    page += 1; refresh();
  });

  tbody.addEventListener("click", async (e) => {
    const id = e.target.dataset.id;
    if (!id) return;
    if (e.target.classList.contains("view-btn")) {
      const detail = await api(`/api/messages/${id}`);
      showMessageModal(detail);
    } else if (e.target.classList.contains("restore-btn")) {
      if (!confirm("Repost this message into its original channel?")) return;
      await api(`/api/messages/${id}/restore`, { method: "POST" });
      alert("Message restored to its original channel.");
    }
  });

  function showMessageModal(m) {
    const modal = document.getElementById("message-modal");
    const body = document.getElementById("message-modal-body");
    const attachments = (m.attachments || [])
      .map((a) => `<li>${escapeHtml(a.filename)} ${a.path ? "" : '<span class="text-faint">(file no longer stored)</span>'}</li>`)
      .join("");
    const history = (m.edit_history || [])
      .map((h) => `<li>${formatTs(h.edited_at)}: <em>${escapeHtml(h.old_content)}</em></li>`)
      .join("");
    body.innerHTML = `
      <p><strong>Author:</strong> <span class="mono">${m.author_id}</span></p>
      <p><strong>Channel:</strong> <span class="mono">${m.channel_id}</span></p>
      <p><strong>Sent:</strong> ${formatTs(m.created_at)}</p>
      ${m.edited_at ? `<p><strong>Last edited:</strong> ${formatTs(m.edited_at)}</p>` : ""}
      ${m.deleted_at ? `<p><strong>Deleted:</strong> ${formatTs(m.deleted_at)}</p>` : ""}
      <p><strong>Content:</strong><br>${escapeHtml(m.content) || "<em>(no text)</em>"}</p>
      ${attachments ? `<p><strong>Attachments:</strong></p><ul>${attachments}</ul>` : ""}
      ${history ? `<p><strong>Edit history:</strong></p><ul>${history}</ul>` : ""}
    `;
    modal.classList.add("open");
  }

  document.querySelectorAll("[data-close-modal]").forEach((btn) =>
    btn.addEventListener("click", () => btn.closest(".modal-backdrop").classList.remove("open"))
  );

  await refresh();
  setInterval(refresh, POLL_INTERVAL_MS * 2);
}

/* ---------- Moderation ---------- */

async function initModeration() {
  const warningsBody = document.getElementById("warnings-body");
  const actionsBody = document.getElementById("mod-actions-body");
  if (!warningsBody && !actionsBody) return;

  const params = new URLSearchParams(window.location.search);
  const guildFilter = document.getElementById("moderation-guild-filter");
  if (guildFilter && params.get("guild_id")) guildFilter.value = params.get("guild_id");

  async function refreshWarnings() {
    const guildId = guildFilter ? guildFilter.value : undefined;
    const data = await api("/api/warnings" + qs({ guild_id: guildId, page_size: 50 }));
    if (!data.items.length) {
      warningsBody.innerHTML = `<tr class="empty-row"><td colspan="5">No warnings on record.</td></tr>`;
      return;
    }
    warningsBody.innerHTML = data.items
      .map(
        (w) => `
      <tr data-id="${w.id}">
        <td class="mono text-dim">${w.user_id}</td>
        <td class="mono text-dim">${w.moderator_id}</td>
        <td>${escapeHtml(w.reason)}</td>
        <td>${formatTs(w.timestamp)}</td>
        <td><button class="btn btn-sm btn-danger revoke-btn" data-id="${w.id}">Revoke</button></td>
      </tr>`
      )
      .join("");
  }

  async function refreshModActions() {
    const guildId = guildFilter ? guildFilter.value : undefined;
    const actionType = document.getElementById("mod-action-type-filter")?.value;
    const data = await api("/api/mod-actions" + qs({ guild_id: guildId, action: actionType, page_size: 50 }));
    if (!data.items.length) {
      actionsBody.innerHTML = `<tr class="empty-row"><td colspan="6">No moderation actions recorded yet.</td></tr>`;
      return;
    }
    actionsBody.innerHTML = data.items
      .map((a) => {
        const badgeClass = { ban: "badge-red", kick: "badge-orange", mute: "badge-orange", unban: "badge-green", unmute: "badge-green" }[a.action] || "badge-gray";
        const canUnban = a.action === "ban";
        return `
      <tr data-id="${a.id}" data-guild-id="${a.guild_id}" data-target-id="${a.target_id ?? ""}">
        <td><span class="badge ${badgeClass}">${escapeHtml(a.action)}</span></td>
        <td class="mono text-dim">${a.target_id ?? "—"}</td>
        <td class="mono text-dim">${escapeHtml(a.moderator_id)}</td>
        <td>${escapeHtml(a.reason || "")}</td>
        <td>${formatTs(a.timestamp)}</td>
        <td>${canUnban ? '<button class="btn btn-sm btn-success unban-btn">Unban</button>' : ""}</td>
      </tr>`;
      })
      .join("");
  }

  if (warningsBody) {
    warningsBody.addEventListener("click", async (e) => {
      if (!e.target.classList.contains("revoke-btn")) return;
      if (!confirm("Revoke this warning?")) return;
      await api(`/api/warnings/${e.target.dataset.id}`, { method: "DELETE" });
      refreshWarnings();
    });
  }

  if (actionsBody) {
    actionsBody.addEventListener("click", async (e) => {
      if (!e.target.classList.contains("unban-btn")) return;
      const row = e.target.closest("tr");
      if (!confirm("Unban this user?")) return;
      await api("/api/mod-actions/unban", {
        method: "POST",
        body: JSON.stringify({ guild_id: Number(row.dataset.guildId), target_user_id: Number(row.dataset.targetId) }),
      });
      refreshModActions();
    });
  }

  document.getElementById("mod-action-type-filter")?.addEventListener("change", refreshModActions);
  guildFilter?.addEventListener("change", () => { refreshWarnings(); refreshModActions(); });

  await Promise.all([refreshWarnings(), refreshModActions()]);
  setInterval(() => { refreshWarnings(); refreshModActions(); }, POLL_INTERVAL_MS * 2);
}

/* ---------- Users ---------- */

async function initUsers() {
  const tbody = document.getElementById("users-body");
  if (!tbody) return;

  const params = new URLSearchParams(window.location.search);
  const guildInput = document.getElementById("users-guild-id");
  if (params.get("guild_id")) guildInput.value = params.get("guild_id");

  async function refresh() {
    const guildId = guildInput.value;
    if (!guildId) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="4">Enter a server ID above (see the Servers page) to list its logged users.</td></tr>`;
      return;
    }
    const search = document.getElementById("users-search").value;
    const data = await api("/api/users" + qs({ guild_id: guildId, search, page_size: 50 }));
    if (!data.items.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="4">No logged users found.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.items
      .map(
        (u) => `
      <tr data-id="${u.author_id}">
        <td>${escapeHtml(u.display_name) || `<span class="mono text-dim">${u.author_id}</span>`}</td>
        <td>${u.message_count}</td>
        <td>${formatTs(u.last_seen)}</td>
        <td>
          <button class="btn btn-sm warnings-btn" data-id="${u.author_id}">Warnings</button>
          <button class="btn btn-sm btn-danger purge-btn" data-id="${u.author_id}">Purge Logs</button>
        </td>
      </tr>`
      )
      .join("");
  }

  document.getElementById("users-filters").addEventListener("submit", (e) => {
    e.preventDefault();
    refresh();
  });

  tbody.addEventListener("click", async (e) => {
    const id = e.target.dataset.id;
    if (!id) return;
    const guildId = guildInput.value;
    if (e.target.classList.contains("warnings-btn")) {
      const data = await api(`/api/users/${id}/warnings` + qs({ guild_id: guildId }));
      const modal = document.getElementById("message-modal");
      const body = document.getElementById("message-modal-body");
      body.innerHTML = data.items.length
        ? `<ul>${data.items.map((w) => `<li>${formatTs(w.timestamp)} — ${escapeHtml(w.reason)} (by <span class="mono">${w.moderator_id}</span>)</li>`).join("")}</ul>`
        : "<p>No warnings for this user.</p>";
      modal.classList.add("open");
    } else if (e.target.classList.contains("purge-btn")) {
      if (!confirm("Permanently delete every logged message for this user in this server? This cannot be undone.")) return;
      const result = await api(`/api/users/${id}/purge`, {
        method: "POST",
        body: JSON.stringify({ guild_id: Number(guildId) }),
      });
      alert(`Deleted ${result.purged_count} logged message(s).`);
      refresh();
    }
  });

  document.querySelectorAll("[data-close-modal]").forEach((btn) =>
    btn.addEventListener("click", () => btn.closest(".modal-backdrop").classList.remove("open"))
  );

  await refresh();
}

/* ---------- Settings ---------- */

async function initSettings() {
  const form = document.getElementById("settings-form");
  if (!form) return;

  const settings = await api("/api/config");
  form.command_prefix.value = settings.command_prefix;
  form.log_channel_name.value = settings.log_channel_name;
  const ml = settings.message_logging || {};
  form.enabled.checked = !!ml.enabled;
  form.log_bot_messages.checked = !!ml.log_bot_messages;
  form.download_attachments.checked = !!ml.download_attachments;
  form.retention_days.value = ml.retention_days ?? 7;
  form.channel_mode.value = ml.channel_mode || "blacklist";
  form.channel_whitelist.value = (ml.channel_whitelist || []).join(", ");
  form.channel_blacklist.value = (ml.channel_blacklist || []).join(", ");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const parseIds = (value) =>
      value.split(",").map((v) => v.trim()).filter(Boolean).map(Number);

    const patch = {
      command_prefix: form.command_prefix.value,
      log_channel_name: form.log_channel_name.value,
      message_logging: {
        enabled: form.enabled.checked,
        log_bot_messages: form.log_bot_messages.checked,
        download_attachments: form.download_attachments.checked,
        retention_days: Number(form.retention_days.value),
        channel_mode: form.channel_mode.value,
        channel_whitelist: parseIds(form.channel_whitelist.value),
        channel_blacklist: parseIds(form.channel_blacklist.value),
      },
    };

    const status = document.getElementById("settings-status");
    try {
      await api("/api/config", { method: "PUT", body: JSON.stringify(patch) });
      status.textContent = "Saved — changes are live immediately.";
      status.className = "text-dim";
    } catch (err) {
      status.textContent = `Error: ${err.message}`;
      status.className = "login-error";
    }
  });
}

/* ---------- boot ---------- */

document.addEventListener("DOMContentLoaded", () => {
  initSidebar();
  initOverview();
  initServers();
  initMessages();
  initModeration();
  initUsers();
  initSettings();
});
