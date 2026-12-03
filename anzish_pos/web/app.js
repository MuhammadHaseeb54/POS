/* Anzish Shopping Center POS — Glass Bento Web Interface (Dark & Light + User Switch) */

const state = {
  user: null,
  rolePreview: "Admin", // Admin can toggle downward preview ("Admin" | "Cashier")
  constants: null,
  theme: localStorage.getItem("anzish_theme") || "dark",
  currentView: "dashboard",
  cart: [],
  cartToken: null,
  billingProducts: [],
  billingCategories: [],
  billingCustomers: [],
};

const NAV_GROUPS = [
  { id: "overview", label: "Overview", items: [{ id: "dashboard", label: "Dashboard", perm: "dashboard" }] },
  {
    id: "pos",
    label: "POS Billing",
    items: [
      { id: "billing", label: "POS Counter", perm: "billing" },
      { id: "sales_history", label: "Sales History", perm: "sales_history" },
      { id: "sales_returns", label: "Sales Returns", perm: "sales_returns" },
    ],
  },
  {
    id: "catalog",
    label: "Catalog",
    items: [
      { id: "products", label: "Products", perm: "products" },
      { id: "categories", label: "Categories", perm: "categories" },
    ],
  },
  {
    id: "stock",
    label: "Inventory",
    items: [
      { id: "inventory", label: "Stock & Expiry", perm: "inventory" },
      { id: "adjustments", label: "Stock Adjustments", perm: "stock_adjustments" },
    ],
  },
  {
    id: "ops",
    label: "Operations",
    items: [
      { id: "purchases", label: "Purchases & Returns", perm: "purchases" },
      { id: "expenses", label: "Expenses", perm: "expenses" },
      { id: "customers", label: "Customers", perm: "customers" },
      { id: "suppliers", label: "Suppliers", perm: "suppliers" },
    ],
  },
  { id: "insights", label: "Insights", items: [{ id: "reports", label: "Reports & Exports", perm: "reports" }] },
  {
    id: "admin",
    label: "Admin",
    items: [
      { id: "users", label: "Users", perm: "users" },
      { id: "audit", label: "Audit Logs", perm: "audit" },
      { id: "settings", label: "Settings", perm: "settings" },
    ],
  },
];

const $ = (id) => document.getElementById(id);

function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtPkr(num) {
  const n = Number(num || 0);
  return `PKR ${n.toLocaleString("en-PK", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function newToken() {
  return window.crypto && crypto.randomUUID
    ? crypto.randomUUID()
    : `tok-${Date.now()}-${Math.random()}`;
}

function hasPerm(perm) {
  if (!state.user || !Array.isArray(state.user.permissions)) return false;
  if (!state.user.permissions.includes(perm)) return false;
  if (state.user.role === "Admin" && state.rolePreview === "Cashier") {
    const cashierPerms = (state.constants && state.constants.cashier_permissions) || [
      "billing",
      "dashboard",
      "products",
      "sales_history",
    ];
    return cashierPerms.includes(perm);
  }
  return true;
}

function applyTheme(theme) {
  state.theme = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", state.theme);
  localStorage.setItem("anzish_theme", state.theme);
  const label = state.theme === "dark" ? "Dark Mode" : "Light Mode";
  document.querySelectorAll(".theme-label").forEach((el) => {
    el.textContent = label;
  });
}

function toggleTheme() {
  applyTheme(state.theme === "dark" ? "light" : "dark");
}

function toast(msg, kind = "ok") {
  const box = $("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  let data = null;
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    data = await res.json();
  }
  if (!res.ok) {
    if (res.status === 401 && url !== "/api/auth/login") {
      showLogin();
    }
    throw new Error((data && data.detail) || `Request failed (${res.status})`);
  }
  return data;
}

function openModal(title, html) {
  $("modal-title").textContent = title;
  $("modal-body").innerHTML = html;
  $("modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  $("modal-backdrop").classList.add("hidden");
  $("modal-body").innerHTML = "";
}

function startClock() {
  const update = () => {
    const now = new Date();
    $("live-clock").textContent = now.toLocaleString("en-PK", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  };
  update();
  setInterval(update, 15000);
}

/* ---------------- Auth, Navigation & User Switcher ---------------- */

function showLanding() {
  state.user = null;
  state.rolePreview = "Admin";
  $("app-shell").classList.add("hidden");
  $("login-screen").classList.add("hidden");
  $("landing-screen").classList.remove("hidden");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function showLogin() {
  state.user = null;
  state.rolePreview = "Admin";
  $("landing-screen").classList.add("hidden");
  $("app-shell").classList.add("hidden");
  $("login-screen").classList.remove("hidden");
  const savedDefault = localStorage.getItem("anzish_default_user");
  if (savedDefault && $("login-username")) {
    $("login-username").value = savedDefault;
  }
}

async function showApp(user) {
  state.user = user;
  state.rolePreview = user.role === "Admin" ? "Admin" : "Cashier";
  state.constants = await api("/api/constants");
  $("landing-screen").classList.add("hidden");
  $("login-screen").classList.add("hidden");
  $("app-shell").classList.remove("hidden");
  updateUserHeaderUI();
  renderNavigation();
  navigate("dashboard");
}

function updateUserHeaderUI() {
  const u = state.user;
  if (!u) return;
  const activeRole = u.role === "Admin" ? state.rolePreview : u.role;
  $("user-avatar").textContent = (u.full_name || u.username || "A")[0].toUpperCase();
  $("user-badge").textContent = `${u.full_name} (${activeRole})`;
  $("vercel-badge").classList.toggle("hidden", !u.is_vercel);

  const roleBtn = $("role-mode-btn");
  if (u.role === "Admin") {
    roleBtn.classList.remove("hidden");
    roleBtn.textContent =
      state.rolePreview === "Cashier" ? "Mode: Cashier Preview" : "Mode: Admin";
    roleBtn.classList.toggle("preview-cashier", state.rolePreview === "Cashier");
  } else {
    roleBtn.classList.add("hidden");
  }
}

function permittedGroups() {
  return NAV_GROUPS.map((g) => ({
    ...g,
    items: g.items.filter((it) => hasPerm(it.perm)),
  })).filter((g) => g.items.length > 0);
}

function renderNavigation() {
  const groups = permittedGroups();
  const activeGroup =
    groups.find((g) => g.items.some((it) => it.id === state.currentView)) || groups[0];

  $("top-nav-pills").innerHTML = groups
    .map(
      (g) =>
        `<button class="top-pill ${activeGroup && activeGroup.id === g.id ? "active" : ""}" data-group="${g.id}">${esc(g.label)}</button>`
    )
    .join("");

  $("top-nav-pills")
    .querySelectorAll(".top-pill")
    .forEach((btn) => {
      btn.onclick = () => {
        const grp = groups.find((g) => g.id === btn.dataset.group);
        if (grp && grp.items[0]) navigate(grp.items[0].id);
      };
    });

  const subBar = $("sub-nav-bar");
  if (activeGroup && activeGroup.items.length > 1) {
    subBar.classList.remove("hidden");
    subBar.innerHTML = activeGroup.items
      .map(
        (it) =>
          `<button class="sub-pill ${state.currentView === it.id ? "active" : ""}" data-view="${it.id}">${esc(it.label)}</button>`
      )
      .join("");
    subBar.querySelectorAll(".sub-pill").forEach((b) => {
      b.onclick = () => navigate(b.dataset.view);
    });
  } else {
    subBar.classList.add("hidden");
    subBar.innerHTML = "";
  }

  // Mobile drawer contains all permitted flat views
  const allItems = groups.flatMap((g) => g.items);
  $("mobile-nav-drawer").innerHTML = allItems
    .map(
      (it) =>
        `<button class="sub-pill ${state.currentView === it.id ? "active" : ""}" data-mview="${it.id}">${esc(it.label)}</button>`
    )
    .join("");
  $("mobile-nav-drawer")
    .querySelectorAll("[data-mview]")
    .forEach((b) => {
      b.onclick = () => {
        $("mobile-nav-drawer").classList.add("hidden");
        navigate(b.dataset.mview);
      };
    });
}

async function navigate(viewId) {
  if (!hasPerm(NAV_GROUPS.flatMap((g) => g.items).find((i) => i.id === viewId)?.perm || "dashboard")) {
    viewId = "dashboard";
  }
  state.currentView = viewId;
  renderNavigation();
  const main = $("main-content");
  main.innerHTML = `<div class="glass-card muted">Loading ${esc(viewId)}...</div>`;
  try {
    const map = {
      dashboard: renderDashboard,
      billing: renderBilling,
      products: renderProducts,
      categories: renderCategories,
      inventory: renderInventory,
      adjustments: renderAdjustments,
      customers: renderCustomers,
      suppliers: renderSuppliers,
      purchases: renderPurchases,
      sales_history: renderSalesHistory,
      sales_returns: renderSalesReturns,
      expenses: renderExpenses,
      reports: renderReports,
      users: renderUsers,
      audit: renderAuditLogs,
      settings: renderSettings,
    };
    await (map[viewId] || renderDashboard)();
    main.classList.remove("view-enter");
    void main.offsetWidth;
    main.classList.add("view-enter");
  } catch (err) {
    main.innerHTML = `<div class="glass-card error-text">${esc(err.message)}</div>`;
  }
}

async function openUserSwitchModal() {
  let switchable = [];
  try {
    switchable = await api("/api/auth/switchable-users");
  } catch {
    switchable = [
      {
        username: state.user.username,
        full_name: state.user.full_name,
        role: state.user.role,
      },
    ];
  }
  const defaultUsr = localStorage.getItem("anzish_default_user") || state.user.username;
  let selectedUsername = switchable[0]?.username || state.user.username;

  openModal(
    "Switch User & Account Controls",
    `<div class="form-stack">
      <div class="small muted">Select a counter account to switch shift (password required) or manage your active session.</div>
      <div class="switch-user-grid" id="sw-user-cards">
        ${switchable
          .map(
            (u) => `<button type="button" class="switch-user-card ${u.username === selectedUsername ? "selected" : ""}" data-su="${esc(u.username)}">
              <div style="font-weight:700">${esc(u.full_name)}</div>
              <div class="small muted">@${esc(u.username)} &bull; ${esc(u.role)}</div>
              ${u.username === defaultUsr ? `<span class="pill pill-cyan" style="margin-top:5px">Default</span>` : ""}
            </button>`
          )
          .join("")}
      </div>
      <form id="sw-login-form" class="form-stack">
        <div class="form-grid">
          <label>Username
            <input id="sw-username" value="${esc(selectedUsername)}" required />
          </label>
          <label>Password
            <input type="password" id="sw-password" placeholder="Enter account password" required />
          </label>
        </div>
        <label class="checkbox-inline">
          <input type="checkbox" id="sw-make-default" checked />
          <span>Save selected user as Default Login User</span>
        </label>
        <div class="toolbar" style="margin-top:4px;margin-bottom:0">
          <button type="submit" class="btn btn-glow">Switch User</button>
          <button type="button" class="btn btn-outline" id="sw-change-pw">Change My Password</button>
          <button type="button" class="btn btn-danger" id="sw-logout" style="margin-left:auto">Logout</button>
        </div>
      </form>
    </div>`
  );

  document.querySelectorAll("[data-su]").forEach((card) => {
    card.onclick = () => {
      document.querySelectorAll("[data-su]").forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
      $("sw-username").value = card.dataset.su;
      $("sw-password").focus();
    };
  });

  $("sw-login-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const username = $("sw-username").value.trim();
    const password = $("sw-password").value;
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      if ($("sw-make-default").checked) {
        localStorage.setItem("anzish_default_user", username);
      }
      closeModal();
      toast(`Signed in as ${res.user.full_name} (${res.user.role})`);
      await showApp(res.user);
    } catch (err) {
      toast(err.message, "err");
    }
  };

  $("sw-change-pw").onclick = () => openChangePasswordModal();
  $("sw-logout").onclick = async () => {
    closeModal();
    await api("/api/auth/logout", { method: "POST" });
    showLogin();
  };
}

function openChangePasswordModal() {
  openModal(
    "Change My Password",
    `<form id="cpw-form" class="form-stack">
      <label>Current Password <input type="password" name="current_password" required /></label>
      <label>New Password <input type="password" name="new_password" minlength="4" required /></label>
      <button class="btn btn-glow" type="submit">Update Password</button>
    </form>`
  );
  $("cpw-form").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(new FormData(ev.target).entries())),
      });
      closeModal();
      toast("Password updated");
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

/* ---------------- 1. Bento Glass Dashboard ---------------- */

function buildLineChartSvg(series) {
  const w = 520;
  const h = 150;
  const padX = 22;
  const padY = 18;
  const maxVal = Math.max(...series.map((s) => Number(s.sales || 0)), 1);
  const count = Math.max(series.length, 2);

  const coords = series.map((pt, idx) => {
    const x = padX + (idx * (w - padX * 2)) / (count - 1);
    const ratio = Number(pt.sales || 0) / maxVal;
    const y = h - padY - ratio * (h - padY * 2);
    return { x, y, label: pt.label, sales: Number(pt.sales || 0) };
  });

  if (coords.length === 0) {
    return `<div class="muted small" style="padding:36px 0">No sales trend data yet.</div>`;
  }

  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${h - padY} L ${coords[0].x.toFixed(1)} ${h - padY} Z`;
  const peak = coords.reduce((best, c) => (c.sales > best.sales ? c : best), coords[0]);

  return `
    <svg viewBox="0 0 ${w} ${h + 22}" class="line-chart-svg" role="img" aria-label="Sales trend chart">
      <defs>
        <linearGradient id="anzAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="var(--cyan)" stop-opacity="0.34" />
          <stop offset="100%" stop-color="var(--cyan)" stop-opacity="0" />
        </linearGradient>
      </defs>
      ${[0.25, 0.55, 0.85]
        .map(
          (f) =>
            `<line x1="${padX}" y1="${(h * f).toFixed(1)}" x2="${w - padX}" y2="${(h * f).toFixed(1)}" stroke="var(--border-glass)" stroke-dasharray="3 4" />`
        )
        .join("")}
      <path d="${areaPath}" fill="url(#anzAreaGrad)" />
      <path d="${linePath}" fill="none" stroke="var(--cyan)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />
      ${coords
        .map(
          (c) => `
            <circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="${c === peak && peak.sales > 0 ? 5.5 : 3.4}" fill="${c === peak && peak.sales > 0 ? "#ffffff" : "var(--cyan)"}" stroke="var(--cyan)" stroke-width="2" />
            <text x="${c.x.toFixed(1)}" y="${h + 15}" text-anchor="middle" fill="var(--text-muted)" font-size="10">${esc(String(c.label).slice(0, 7))}</text>
          `
        )
        .join("")}
      ${
        peak.sales > 0
          ? `<g transform="translate(${Math.min(Math.max(peak.x - 45, 8), w - 125)}, ${Math.max(peak.y - 30, 2)})">
              <rect width="112" height="22" rx="11" fill="var(--blue)" />
              <text x="56" y="14.5" text-anchor="middle" fill="#ffffff" font-size="10" font-weight="700">${esc(fmtPkr(peak.sales))}</text>
            </g>`
          : ""
      }
    </svg>`;
}

function buildHealthGaugeSvg(pct) {
  const clamped = Math.max(0, Math.min(100, pct));
  const r = 74;
  const circ = Math.PI * r;
  const dash = (clamped / 100) * circ;
  return `
    <svg viewBox="0 0 180 102" class="gauge-svg">
      <defs>
        <linearGradient id="anzGaugeGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="var(--amber)" />
          <stop offset="55%" stop-color="var(--emerald)" />
          <stop offset="100%" stop-color="var(--cyan)" />
        </linearGradient>
      </defs>
      <path d="M 16 90 A ${r} ${r} 0 0 1 164 90" fill="none" stroke="var(--bg-pill)" stroke-width="12" stroke-linecap="round" />
      <path d="M 16 90 A ${r} ${r} 0 0 1 164 90" fill="none" stroke="url(#anzGaugeGrad)" stroke-width="12" stroke-linecap="round"
        stroke-dasharray="${dash.toFixed(1)} ${circ.toFixed(1)}" />
    </svg>`;
}

async function renderDashboard() {
  const data = await api("/api/dashboard");
  const showProfits = Boolean(data.show_profits) && hasPerm("view_profits");
  let trendMode = "daily";

  const totalProd = Math.max(Number(data.total_products || 0), 0);
  const badCount = data.out_of_stock_products.length + data.expired_products.length;
  const healthyCount = Math.max(0, totalProd - badCount);
  const healthPct = totalProd > 0 ? Math.round((healthyCount / totalProd) * 100) : 100;
  const inStockCount = Math.max(0, totalProd - data.out_of_stock_products.length);
  const readinessCount = Math.max(0, totalProd - data.low_stock_products.length - data.out_of_stock_products.length);
  const readinessPct = totalProd > 0 ? Math.round((readinessCount / totalProd) * 100) : 100;
  const inStockPct = totalProd > 0 ? Math.round((inStockCount / totalProd) * 100) : 100;
  const healthLabel = healthPct >= 75 ? "High Score" : healthPct >= 45 ? "Moderate" : "Needs Restock";

  const draw = () => {
    const series =
      trendMode === "weekly"
        ? data.weekly_trend
        : trendMode === "monthly"
        ? data.monthly_trend
        : data.daily_trend;

    $("main-content").innerHTML = `
      <div class="hero-row">
        <div>
          <h1 class="hero-title">Anzish Shopping Center</h1>
          <p class="hero-sub">Track sales, stock health and retail cashflow &bull; Block 57, Nizamabad, Dera Ghazi Khan</p>
        </div>
        <div class="hero-actions">
          ${hasPerm("billing") ? `<button class="btn btn-glow" id="dash-go-pos">+ New POS Sale</button>` : ""}
          ${hasPerm("reports") ? `<button class="btn btn-outline" id="dash-go-rep">Export Report</button>` : ""}
          <button class="btn btn-outline" id="dash-refresh">Refresh</button>
        </div>
      </div>

      ${!showProfits ? `<div class="notice-banner">Cashier View Active: Financial profit margins are hidden.</div>` : ""}

      <div class="bento-top-grid">
        <div class="glass-card">
          <div class="card-title-row">
            <h3 class="card-title">Today's Overview</h3>
            <span class="pill pill-cyan">${data.todays_bills} Bills</span>
          </div>
          <div class="overview-mini-grid">
            <div class="mini-stat"><div class="mini-label">Today's Sales</div><div class="mini-val">${esc(data.todays_sales_pkr)}</div></div>
            <div class="mini-stat"><div class="mini-label">${showProfits ? "Gross Profit" : "Products"}</div><div class="mini-val">${showProfits ? esc(data.todays_gross_profit_pkr) : data.total_products}</div></div>
            <div class="mini-stat"><div class="mini-label">${showProfits ? "Expenses" : "Categories"}</div><div class="mini-val">${showProfits ? esc(data.todays_expenses_pkr) : data.total_categories}</div></div>
            <div class="mini-stat"><div class="mini-label">Total Bills</div><div class="mini-val">${data.total_bills}</div></div>
          </div>
          ${hasPerm("billing") ? `<button class="btn btn-glow btn-full" id="dash-open-pos">Open POS Billing</button>` : ""}
        </div>

        <div class="glass-card">
          <div class="card-title-row">
            <h3 class="card-title">Store Health Score</h3>
            <span class="pill ${healthPct >= 75 ? "pill-ok" : "pill-amber"}">${healthyCount}/${totalProd || 0}</span>
          </div>
          <div class="gauge-wrap">
            ${buildHealthGaugeSvg(healthPct)}
            <div class="gauge-pct">${healthPct}%</div>
            <span class="pill ${healthPct >= 75 ? "pill-ok" : healthPct >= 45 ? "pill-amber" : "pill-bad"}" style="margin-top:8px">${esc(healthLabel)}</span>
          </div>
        </div>

        <div class="glass-card">
          <div class="card-title-row">
            <h3 class="card-title">Sales Over Time</h3>
            <div class="tabs" style="margin:0">
              ${["daily", "weekly", "monthly"]
                .map((m) => `<button class="tab-btn ${trendMode === m ? "active" : ""}" data-tm="${m}">${m[0].toUpperCase() + m.slice(1)}</button>`)
                .join("")}
            </div>
          </div>
          ${buildLineChartSvg(series)}
        </div>
      </div>

      <div class="bento-bottom-grid">
        <div class="glass-card pulse-card">
          <div class="card-title-row">
            <h3 class="card-title">Live Store Pulse</h3>
            <span class="pill pill-cyan">Real-Time DB</span>
          </div>
          <div class="pulse-grid-body">
            <div class="vert-meter-wrap">
              <span>100%</span>
              <div class="vert-meter-track"><div class="vert-meter-fill" style="height:${inStockPct}%"></div></div>
              <span>0%</span>
            </div>
            <div class="pulse-float-grid">
              <div class="glass-tile">
                <div class="mini-label">${showProfits ? "Today's Net Profit" : "In Stock Ratio"}</div>
                <div class="mini-val">${showProfits ? esc(data.todays_net_profit_pkr) : `${inStockPct}%`}</div>
              </div>
              <div class="glass-tile">
                <div class="mini-label">${showProfits ? "Stock Asset Value" : "Catalog Items"}</div>
                <div class="mini-val">${showProfits ? esc(data.total_stock_value_pkr) : data.total_products}</div>
              </div>
              <div class="glass-tile">
                <div class="mini-label">Customers</div>
                <div class="mini-val">${data.total_customers}</div>
              </div>
              <div class="glass-tile">
                <div class="mini-label">Categories</div>
                <div class="mini-val">${data.total_categories}</div>
              </div>
            </div>
          </div>
        </div>

        <div class="bento-stack">
          <div class="glass-card">
            <div class="card-title-row">
              <h3 class="card-title">Stock Readiness</h3>
              <strong style="font-size:1.35rem">${readinessPct}%</strong>
            </div>
            <div class="amber-meter-track">
              <div class="amber-meter-fill" style="width:${readinessPct}%"></div>
            </div>
            <div class="small muted">${readinessCount} of ${totalProd} products safely above minimum stock</div>
          </div>

          <div class="glass-card">
            <div class="card-title-row">
              <h3 class="card-title">In-Stock Coverage</h3>
              <span class="pill pill-cyan">${inStockPct}% Available</span>
            </div>
            <div class="cyan-stripe-track">
              <div class="cyan-stripe-fill" style="width:${inStockPct}%"></div>
            </div>
            <div class="small muted">${data.out_of_stock_products.length} product(s) currently out of stock</div>
          </div>
        </div>

        <div class="glass-card">
          <div class="card-title-row">
            <h3 class="card-title">Smart Store Alerts</h3>
            ${hasPerm("inventory") ? `<button class="btn btn-outline btn-sm" id="dash-go-inv">Inventory</button>` : ""}
          </div>
          <div class="suggestion-list">
            <div class="suggestion-item" data-invjump="Low Stock">
              <div><strong>Low Stock Items</strong><div class="small muted">Below minimum threshold</div></div>
              <span class="pill ${data.low_stock_products.length ? "pill-amber" : "pill-ok"}">${data.low_stock_products.length}</span>
            </div>
            <div class="suggestion-item" data-invjump="Out of Stock">
              <div><strong>Out of Stock</strong><div class="small muted">Immediate restock needed</div></div>
              <span class="pill ${data.out_of_stock_products.length ? "pill-bad" : "pill-ok"}">${data.out_of_stock_products.length}</span>
            </div>
            <div class="suggestion-item" data-invjump="Expiring Soon">
              <div><strong>Expiring Soon</strong><div class="small muted">Within expiry alert window</div></div>
              <span class="pill ${data.expiring_products.length ? "pill-amber" : "pill-ok"}">${data.expiring_products.length}</span>
            </div>
            <div class="suggestion-item" data-invjump="Expired">
              <div><strong>Expired Products</strong><div class="small muted">Review shelf removal</div></div>
              <span class="pill ${data.expired_products.length ? "pill-bad" : "pill-ok"}">${data.expired_products.length}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="glass-card">
        <div class="card-title-row">
          <h3 class="card-title">Recent Transactions</h3>
          ${hasPerm("sales_history") ? `<button class="btn btn-outline btn-sm" id="dash-go-hist">Full History</button>` : ""}
        </div>
        ${
          data.recent_transactions.length === 0
            ? `<p class="muted">No recent sales recorded yet.</p>`
            : `<div class="table-wrap"><table><thead><tr><th>Bill #</th><th>Customer</th><th>Method</th><th>Total</th><th>Status</th><th>Date</th></tr></thead><tbody>${data.recent_transactions
                .map(
                  (s) => `<tr><td><strong>${esc(s.bill_number)}</strong></td><td>${esc(s.customer_name)}</td><td>${esc(s.payment_method)}</td><td>${esc(s.grand_total_pkr)}</td><td><span class="pill pill-ok">${esc(s.status)}</span></td><td>${esc((s.created_at || "").slice(0, 16).replace("T", " "))}</td></tr>`
                )
                .join("")}</tbody></table></div>`
        }
      </div>
    `;

    $("dash-refresh").onclick = renderDashboard;
    if ($("dash-go-pos")) $("dash-go-pos").onclick = () => navigate("billing");
    if ($("dash-open-pos")) $("dash-open-pos").onclick = () => navigate("billing");
    if ($("dash-go-rep")) $("dash-go-rep").onclick = () => navigate("reports");
    if ($("dash-go-inv")) $("dash-go-inv").onclick = () => navigate("inventory");
    if ($("dash-go-hist")) $("dash-go-hist").onclick = () => navigate("sales_history");
    document.querySelectorAll("[data-invjump]").forEach((el) => {
      el.onclick = () => {
        if (hasPerm("inventory")) navigate("inventory");
      };
    });
    document.querySelectorAll("[data-tm]").forEach((b) => {
      b.onclick = () => {
        trendMode = b.dataset.tm;
        draw();
      };
    });
  };
  draw();
}

/* ---------------- 2. POS Billing ---------------- */

async function renderBilling() {
  if (!state.cartToken) state.cartToken = newToken();
  const [prods, cats, custs] = await Promise.all([
    api("/api/products"),
    api("/api/categories"),
    api("/api/customers"),
  ]);
  state.billingProducts = prods;
  state.billingCategories = cats;
  state.billingCustomers = custs;

  let search = "";
  let catFilter = "";
  let paymentMethod = "Cash";
  let discount = 0;
  let received = "";
  let customerId = custs.find((c) => c.is_walk_in)?.id || (custs[0] && custs[0].id) || "";

  const draw = () => {
    const filtered = state.billingProducts.filter((p) => {
      const matchCat = !catFilter || String(p.category_id) === String(catFilter);
      const q = search.toLowerCase();
      const matchQ =
        !q ||
        p.name.toLowerCase().includes(q) ||
        p.product_code.toLowerCase().includes(q) ||
        (p.barcode || "").toLowerCase().includes(q) ||
        (p.qr_code || "").toLowerCase().includes(q);
      return matchCat && matchQ;
    });

    const subtotal = state.cart.reduce((sum, it) => sum + it.sale_price * it.quantity, 0);
    const discVal = Math.max(0, Number(discount || 0));
    const grandTotal = Math.max(0, subtotal - discVal);
    const recvVal = received === "" ? grandTotal : Math.max(0, Number(received || 0));
    const change = Math.max(0, recvVal - grandTotal);

    $("main-content").innerHTML = `
      <div class="page-header">
        <h2>POS Billing Counter</h2>
        <button class="btn btn-outline btn-sm" id="pos-quick-cust">+ Quick Customer</button>
      </div>
      <div class="pos-layout">
        <div class="glass-card">
          <div class="toolbar">
            <input id="pos-scan" placeholder="Scan Barcode / QR & press Enter..." style="flex:1;min-width:190px" />
            <input id="pos-search" placeholder="Search product..." value="${esc(search)}" style="flex:1;min-width:170px" />
            <select id="pos-cat">
              <option value="">All Categories</option>
              ${state.billingCategories.map((c) => `<option value="${c.id}" ${String(catFilter) === String(c.id) ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
            </select>
          </div>
          <div class="product-grid">
            ${
              filtered.length === 0
                ? `<div class="muted">No matching products found.</div>`
                : filtered
                    .map(
                      (p) => `<div class="product-tile ${p.quantity <= 0 ? "out" : ""}" data-pid="${p.id}">
                        <div>
                          <div class="product-tile-title">${esc(p.name)}</div>
                          <div class="small muted">${esc(p.product_code)} &bull; ${esc(p.category_name)}</div>
                        </div>
                        <div style="display:flex;justify-content:space-between;align-items:center">
                          <span class="product-tile-price">${esc(p.sale_price_pkr)}</span>
                          <span class="pill ${p.quantity <= 0 ? "pill-bad" : p.is_low_stock ? "pill-amber" : "pill-ok"}">Qty ${p.quantity}</span>
                        </div>
                      </div>`
                    )
                    .join("")
            }
          </div>
        </div>

        <div class="glass-card">
          <h3 style="margin-top:0">Current Bill Cart (${state.cart.reduce((s, i) => s + i.quantity, 0)} items)</h3>
          ${
            state.cart.length === 0
              ? `<p class="muted">Click any product tile or scan a barcode to add items.</p>`
              : `<div class="table-wrap" style="margin-bottom:10px"><table><thead><tr><th>Item</th><th>Qty</th><th>Total</th><th></th></tr></thead><tbody>${state.cart
                  .map(
                    (it) => `<tr>
                      <td>${esc(it.name)}<div class="small muted">${esc(fmtPkr(it.sale_price))}</div></td>
                      <td style="white-space:nowrap">
                        <button class="btn btn-outline btn-sm" data-dec="${it.product_id}">-</button>
                        <strong style="margin:0 5px">${it.quantity}</strong>
                        <button class="btn btn-outline btn-sm" data-inc="${it.product_id}">+</button>
                      </td>
                      <td>${esc(fmtPkr(it.sale_price * it.quantity))}</td>
                      <td><button class="icon-btn" data-rem="${it.product_id}">&times;</button></td>
                    </tr>`
                  )
                  .join("")}</tbody></table></div>`
          }
          <div class="form-stack">
            <label>Customer
              <select id="pos-cust">
                ${state.billingCustomers.map((c) => `<option value="${c.id}" ${String(customerId) === String(c.id) ? "selected" : ""}>${esc(c.name)} (${esc(c.customer_code)})</option>`).join("")}
              </select>
            </label>
            <div class="form-grid">
              <label>Payment Method
                <select id="pos-pm">
                  ${state.constants.payment_methods.map((m) => `<option value="${esc(m)}" ${paymentMethod === m ? "selected" : ""}>${esc(m)}</option>`).join("")}
                </select>
              </label>
              <label>Discount (PKR)
                <input type="number" step="0.01" min="0" id="pos-disc" value="${esc(discount)}" />
              </label>
              <label>Amount Received
                <input type="number" step="0.01" min="0" id="pos-recv" placeholder="${grandTotal.toFixed(2)}" value="${esc(received)}" />
              </label>
            </div>
            <div class="mini-stat" style="padding:12px">
              <div class="small muted">Subtotal: <strong>${esc(fmtPkr(subtotal))}</strong></div>
              <div style="font-size:1.15rem;color:var(--cyan);margin:4px 0">Grand Total: <strong>${esc(fmtPkr(grandTotal))}</strong></div>
              <div class="small muted">Change Return: <strong>${esc(fmtPkr(change))}</strong></div>
            </div>
            <div style="display:flex;gap:8px">
              <button class="btn btn-outline" id="pos-clear">Clear</button>
              <button class="btn btn-glow" style="flex:1" id="pos-checkout" ${state.cart.length === 0 ? "disabled" : ""}>Complete Sale &amp; Receipt</button>
            </div>
          </div>
        </div>
      </div>
    `;

    const addToCart = (prod) => {
      if (prod.quantity <= 0) return toast(`${prod.name} is out of stock.`, "err");
      const existing = state.cart.find((c) => c.product_id === prod.id);
      if (existing) {
        if (existing.quantity + 1 > prod.quantity) return toast("Not enough stock.", "err");
        existing.quantity += 1;
      } else {
        state.cart.push({
          product_id: prod.id,
          name: prod.name,
          sale_price: prod.sale_price,
          max_qty: prod.quantity,
          quantity: 1,
          is_expired: prod.is_expired,
        });
      }
      draw();
    };

    $("pos-search").oninput = (e) => { search = e.target.value; draw(); $("pos-search").focus(); };
    $("pos-cat").onchange = (e) => { catFilter = e.target.value; draw(); };
    $("pos-cust").onchange = (e) => { customerId = e.target.value; };
    $("pos-pm").onchange = (e) => { paymentMethod = e.target.value; };
    $("pos-disc").oninput = (e) => { discount = e.target.value; draw(); $("pos-disc").focus(); };
    $("pos-recv").oninput = (e) => { received = e.target.value; draw(); $("pos-recv").focus(); };

    $("pos-scan").onkeydown = async (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const code = e.target.value.trim();
      if (!code) return;
      try {
        const prod = await api(`/api/billing/scan?code=${encodeURIComponent(code)}`);
        addToCart(prod);
        toast(`Added ${prod.name}`);
      } catch (err) {
        toast(err.message, "err");
      }
    };

    document.querySelectorAll(".product-tile").forEach((tile) => {
      tile.onclick = () => {
        const prod = state.billingProducts.find((p) => String(p.id) === tile.dataset.pid);
        if (prod) addToCart(prod);
      };
    });

    document.querySelectorAll("[data-inc]").forEach((b) => {
      b.onclick = () => {
        const it = state.cart.find((c) => String(c.product_id) === b.dataset.inc);
        if (it && it.quantity < it.max_qty) { it.quantity += 1; draw(); }
        else toast("Stock limit reached.", "err");
      };
    });
    document.querySelectorAll("[data-dec]").forEach((b) => {
      b.onclick = () => {
        const idx = state.cart.findIndex((c) => String(c.product_id) === b.dataset.dec);
        if (idx >= 0) {
          if (state.cart[idx].quantity > 1) state.cart[idx].quantity -= 1;
          else state.cart.splice(idx, 1);
          draw();
        }
      };
    });
    document.querySelectorAll("[data-rem]").forEach((b) => {
      b.onclick = () => {
        state.cart = state.cart.filter((c) => String(c.product_id) !== b.dataset.rem);
        draw();
      };
    });
    $("pos-clear").onclick = () => { state.cart = []; state.cartToken = newToken(); draw(); };

    $("pos-quick-cust").onclick = () => {
      openModal(
        "Quick Add Customer",
        `<form id="qc-form" class="form-stack">
          <label>Name <input name="name" required /></label>
          <label>Phone <input name="phone" /></label>
          <label>Address <input name="address" /></label>
          <button class="btn btn-glow" type="submit">Save Customer</button>
        </form>`
      );
      $("qc-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.target);
        try {
          const created = await api("/api/customers", {
            method: "POST",
            body: JSON.stringify(Object.fromEntries(fd.entries())),
          });
          customerId = created.id;
          closeModal();
          toast(`Customer ${created.name} added.`);
          await renderBilling();
        } catch (err) { toast(err.message, "err"); }
      };
    };

    $("pos-checkout").onclick = async () => {
      const hasExpired = state.cart.some((c) => c.is_expired);
      let confirmExpired = false;
      if (hasExpired) {
        confirmExpired = window.confirm("Cart contains expired item(s). Proceed anyway if policy permits?");
        if (!confirmExpired) return;
      }
      try {
        const sale = await api("/api/billing/checkout", {
          method: "POST",
          body: JSON.stringify({
            items: state.cart.map((c) => ({ product_id: c.product_id, quantity: c.quantity })),
            payment_method: paymentMethod,
            discount: Number(discount || 0),
            amount_received: received === "" ? null : Number(received),
            customer_id: customerId ? Number(customerId) : null,
            confirm_expired: confirmExpired,
            submission_token: state.cartToken,
          }),
        });
        state.cart = [];
        state.cartToken = newToken();
        toast(`Bill ${sale.bill_number} completed!`);
        await showReceiptModal(sale.id);
        await renderBilling();
      } catch (err) {
        toast(err.message, "err");
      }
    };
  };
  draw();
}

async function showReceiptModal(saleId) {
  const rec = await api(`/api/sales/${saleId}/receipt?layout=80mm`);
  openModal(
    `Receipt — ${rec.bill_number}`,
    `<pre class="receipt-box">${esc(rec.text)}</pre>
     <div class="toolbar" style="margin-top:12px">
       <a class="btn btn-glow" href="/api/sales/${saleId}/receipt.pdf?layout=80mm" target="_blank">PDF (80mm)</a>
       <a class="btn btn-secondary" href="/api/sales/${saleId}/receipt.pdf?layout=58mm" target="_blank">PDF (58mm)</a>
       <a class="btn btn-outline" href="/api/sales/${saleId}/receipt.pdf?layout=A4" target="_blank">PDF (A4)</a>
     </div>`
  );
}

/* ---------------- 3. Products ---------------- */

async function renderProducts() {
  const canManage = hasPerm("manage_products");
  const cats = await api("/api/categories");
  let search = "";
  let catId = "";

  const loadAndDraw = async () => {
    const q = new URLSearchParams();
    if (search) q.set("search", search);
    if (catId) q.set("category_id", catId);
    const items = await api(`/api/products?${q.toString()}`);

    $("main-content").innerHTML = `
      <div class="page-header">
        <h2>Products (${items.length})</h2>
        ${canManage ? `<button class="btn btn-glow" id="prod-add">+ Add Product</button>` : `<span class="pill pill-cyan">Read-only Cashier View</span>`}
      </div>
      <div class="glass-card">
        <div class="toolbar">
          <input id="prod-search" placeholder="Search name, code, barcode, QR..." value="${esc(search)}" style="flex:1;min-width:220px" />
          <select id="prod-cat">
            <option value="">All Categories</option>
            ${cats.map((c) => `<option value="${c.id}" ${String(catId) === String(c.id) ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
          </select>
          <button class="btn btn-secondary btn-sm" id="prod-go">Filter</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Code</th><th>Name</th><th>Category</th><th>Brand</th><th>Purchase</th><th>Sale</th><th>Stock</th><th>Expiry</th>${canManage ? "<th>Actions</th>" : ""}</tr></thead>
            <tbody>
              ${
                items.length === 0
                  ? `<tr><td colspan="9" class="muted">No products found.</td></tr>`
                  : items
                      .map(
                        (p) => `<tr>
                          <td>${esc(p.product_code)}</td>
                          <td><strong>${esc(p.name)}</strong><div class="small muted">${esc(p.barcode || "")}</div></td>
                          <td>${esc(p.category_name)}</td>
                          <td>${esc(p.brand || "-")}</td>
                          <td>${esc(p.purchase_price_pkr)}</td>
                          <td>${esc(p.sale_price_pkr)}</td>
                          <td><span class="pill ${p.quantity <= 0 ? "pill-bad" : p.is_low_stock ? "pill-amber" : "pill-ok"}">${p.quantity}</span></td>
                          <td>${esc(p.expiry_date || "-")}</td>
                          ${
                            canManage
                              ? `<td style="white-space:nowrap">
                                  <button class="btn btn-outline btn-sm" data-edit-p="${p.id}">Edit</button>
                                  <button class="btn btn-danger btn-sm" data-del-p="${p.id}">Del</button>
                                </td>`
                              : ""
                          }
                        </tr>`
                      )
                      .join("")
              }
            </tbody>
          </table>
        </div>
      </div>
    `;

    $("prod-go").onclick = () => { search = $("prod-search").value; catId = $("prod-cat").value; loadAndDraw(); };
    $("prod-search").onkeydown = (e) => { if (e.key === "Enter") $("prod-go").click(); };

    if (canManage) {
      $("prod-add").onclick = () => openProductModal(null, cats, loadAndDraw);
      document.querySelectorAll("[data-edit-p]").forEach((b) => {
        b.onclick = () => {
          const prod = items.find((x) => String(x.id) === b.dataset.editP);
          if (prod) openProductModal(prod, cats, loadAndDraw);
        };
      });
      document.querySelectorAll("[data-del-p]").forEach((b) => {
        b.onclick = async () => {
          if (!window.confirm("Delete this product?")) return;
          try { await api(`/api/products/${b.dataset.delP}`, { method: "DELETE" }); toast("Product deleted"); loadAndDraw(); }
          catch (err) { toast(err.message, "err"); }
        };
      });
    }
  };
  await loadAndDraw();
}

function openProductModal(prod, cats, onDone) {
  openModal(
    prod ? `Edit ${prod.product_code}` : "Add New Product",
    `<form id="pm-form" class="form-stack">
      <div class="form-grid">
        <label>Product Name <input name="name" value="${esc(prod?.name || "")}" required /></label>
        <label>Category
          <select name="category_id" required>
            ${cats.map((c) => `<option value="${c.id}" ${prod && prod.category_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
          </select>
        </label>
        <label>Brand <input name="brand" value="${esc(prod?.brand || "")}" /></label>
        <label>Purchase Price (PKR) <input type="number" step="0.01" min="0" name="purchase_price" value="${esc(prod?.purchase_price ?? 0)}" required /></label>
        <label>Sale Price (PKR) <input type="number" step="0.01" min="0" name="sale_price" value="${esc(prod?.sale_price ?? 0)}" required /></label>
        <label>Quantity <input type="number" min="0" name="quantity" value="${esc(prod?.quantity ?? 0)}" required /></label>
        <label>Min Stock Level <input type="number" min="0" name="min_stock_level" value="${esc(prod?.min_stock_level ?? 5)}" required /></label>
        <label>Expiry Date <input type="date" name="expiry_date" value="${esc(prod?.expiry_date || "")}" /></label>
        <label>Barcode <input name="barcode" id="pm-barcode" value="${esc(prod?.barcode || "")}" /></label>
        <label>QR Code <input name="qr_code" id="pm-qr" value="${esc(prod?.qr_code || "")}" /></label>
      </div>
      <label>Description <textarea name="description" rows="2">${esc(prod?.description || "")}</textarea></label>
      <div class="toolbar">
        <button type="button" class="btn btn-secondary btn-sm" id="pm-gen">Auto-Generate Barcode/QR</button>
        <button type="submit" class="btn btn-glow" style="margin-left:auto">${prod ? "Save Changes" : "Create Product"}</button>
      </div>
    </form>`
  );
  $("pm-gen").onclick = async () => {
    const codes = await api("/api/products/generate-codes");
    $("pm-barcode").value = codes.barcode;
    $("pm-qr").value = codes.qr_code;
  };
  $("pm-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const body = Object.fromEntries(new FormData(ev.target).entries());
    body.category_id = Number(body.category_id);
    body.quantity = Number(body.quantity);
    body.min_stock_level = Number(body.min_stock_level);
    try {
      if (prod) await api(`/api/products/${prod.id}`, { method: "PUT", body: JSON.stringify(body) });
      else await api("/api/products", { method: "POST", body: JSON.stringify(body) });
      closeModal();
      toast(prod ? "Product updated" : "Product created");
      onDone();
    } catch (err) { toast(err.message, "err"); }
  };
}

/* ---------------- 4. Categories ---------------- */

async function renderCategories() {
  const cats = await api("/api/categories");
  $("main-content").innerHTML = `
    <div class="page-header">
      <h2>Categories (${cats.length})</h2>
      <button class="btn btn-glow" id="cat-add">+ Add Category</button>
    </div>
    <div class="glass-card table-wrap">
      <table>
        <thead><tr><th>Name</th><th>Description</th><th>Products</th><th>Actions</th></tr></thead>
        <tbody>${cats
          .map(
            (c) => `<tr>
              <td><strong>${esc(c.name)}</strong></td>
              <td>${esc(c.description)}</td>
              <td>${c.product_count}</td>
              <td>
                <button class="btn btn-outline btn-sm" data-ce="${c.id}">Edit</button>
                <button class="btn btn-danger btn-sm" data-cd="${c.id}">Delete</button>
              </td>
            </tr>`
          )
          .join("")}</tbody>
      </table>
    </div>
  `;

  const openCat = (c) => {
    openModal(c ? "Edit Category" : "New Category", `
      <form id="cm-form" class="form-stack">
        <label>Name <input name="name" value="${esc(c?.name || "")}" required /></label>
        <label>Description <input name="description" value="${esc(c?.description || "")}" /></label>
        <button class="btn btn-glow" type="submit">Save</button>
      </form>`);
    $("cm-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const body = Object.fromEntries(new FormData(ev.target).entries());
      try {
        if (c) await api(`/api/categories/${c.id}`, { method: "PUT", body: JSON.stringify(body) });
        else await api("/api/categories", { method: "POST", body: JSON.stringify(body) });
        closeModal(); toast("Saved"); renderCategories();
      } catch (err) { toast(err.message, "err"); }
    };
  };

  $("cat-add").onclick = () => openCat(null);
  document.querySelectorAll("[data-ce]").forEach((b) => (b.onclick = () => openCat(cats.find((c) => String(c.id) === b.dataset.ce))));
  document.querySelectorAll("[data-cd]").forEach((b) => {
    b.onclick = async () => {
      const target = cats.find((c) => String(c.id) === b.dataset.cd);
      if (target && target.product_count > 0) {
        const others = cats.filter((c) => c.id !== target.id);
        openModal("Reassign Category Products", `
          <p>Category <strong>${esc(target.name)}</strong> has ${target.product_count} products. Reassign to:</p>
          <select id="re-cat">${others.map((o) => `<option value="${o.id}">${esc(o.name)}</option>`).join("")}</select>
          <button class="btn btn-danger" style="margin-top:12px" id="re-go">Reassign &amp; Delete</button>`);
        $("re-go").onclick = async () => {
          try {
            await api(`/api/categories/${target.id}?reassign_to_id=${$("re-cat").value}`, { method: "DELETE" });
            closeModal(); toast("Category deleted"); renderCategories();
          } catch (err) { toast(err.message, "err"); }
        };
        return;
      }
      if (!window.confirm(`Delete category ${target?.name}?`)) return;
      try { await api(`/api/categories/${b.dataset.cd}`, { method: "DELETE" }); toast("Deleted"); renderCategories(); }
      catch (err) { toast(err.message, "err"); }
    };
  });
}

/* ---------------- 5. Inventory & Adjustments ---------------- */

async function renderInventory() {
  const cats = await api("/api/categories");
  let search = "", catId = "", status = "All", expiry = "All";

  const draw = async () => {
    const q = new URLSearchParams({ search, status_filter: status, expiry_filter: expiry });
    if (catId) q.set("category_id", catId);
    const rows = await api(`/api/inventory?${q.toString()}`);
    $("main-content").innerHTML = `
      <div class="page-header"><h2>Advanced Inventory (${rows.length})</h2></div>
      <div class="glass-card">
        <div class="toolbar">
          <input id="inv-s" placeholder="Search name/barcode/QR..." value="${esc(search)}" style="flex:1;min-width:180px" />
          <select id="inv-c"><option value="">All Categories</option>${cats.map((c) => `<option value="${c.id}" ${String(catId) === String(c.id) ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
          <select id="inv-st">${["All", "In Stock", "Low Stock", "Out of Stock", "Expiring Soon", "Expired"].map((x) => `<option ${status === x ? "selected" : ""}>${x}</option>`).join("")}</select>
          <select id="inv-ex">${["All", "Expired", "Within 30 Days", "Within 60 Days", "Within 90 Days", "No Expiry"].map((x) => `<option ${expiry === x ? "selected" : ""}>${x}</option>`).join("")}</select>
          <button class="btn btn-glow btn-sm" id="inv-go">Apply</button>
        </div>
        <div class="table-wrap"><table>
          <thead><tr><th>Code</th><th>Product</th><th>Stock</th><th>Min</th><th>Purchase</th><th>Sale</th><th>Expiry</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>${rows
            .map(
              (r) => `<tr>
                <td>${esc(r.product_code)}</td>
                <td>${esc(r.name)}</td>
                <td>${r.quantity}</td>
                <td>${r.min_stock_level}</td>
                <td>${esc(r.purchase_price_pkr)}</td>
                <td>${esc(r.sale_price_pkr)}</td>
                <td>${esc(r.expiry_date || "-")}</td>
                <td><span class="pill ${r.stock_status === "In Stock" ? "pill-ok" : r.stock_status === "Low Stock" || r.stock_status === "Expiring Soon" ? "pill-amber" : "pill-bad"}">${esc(r.stock_status)}</span></td>
                <td style="white-space:nowrap">
                  <button class="btn btn-outline btn-sm" data-iq="${r.id}">Update</button>
                  <button class="btn btn-secondary btn-sm" data-ih="${r.id}">History</button>
                </td>
              </tr>`
            )
            .join("")}</tbody>
        </table></div>
      </div>`;
    $("inv-go").onclick = () => { search = $("inv-s").value; catId = $("inv-c").value; status = $("inv-st").value; expiry = $("inv-ex").value; draw(); };
    document.querySelectorAll("[data-iq]").forEach((b) => {
      b.onclick = () => {
        const item = rows.find((x) => String(x.id) === b.dataset.iq);
        openModal(`Quick Update — ${item.name}`, `
          <form id="iq-form" class="form-stack">
            <div class="form-grid">
              <label>Stock Qty <input type="number" min="0" name="quantity" value="${item.quantity}" required /></label>
              <label>Min Stock <input type="number" min="0" name="min_stock_level" value="${item.min_stock_level}" required /></label>
              <label>Purchase PKR <input type="number" step="0.01" min="0" name="purchase_price" value="${item.purchase_price}" required /></label>
              <label>Sale PKR <input type="number" step="0.01" min="0" name="sale_price" value="${item.sale_price}" required /></label>
            </div>
            <label>Reason <input name="reason" value="Inventory quick update" required /></label>
            <button class="btn btn-glow" type="submit">Save</button>
          </form>`);
        $("iq-form").onsubmit = async (ev) => {
          ev.preventDefault();
          const body = Object.fromEntries(new FormData(ev.target).entries());
          body.quantity = Number(body.quantity);
          body.min_stock_level = Number(body.min_stock_level);
          try { await api(`/api/inventory/${item.id}`, { method: "PUT", body: JSON.stringify(body) }); closeModal(); toast("Updated"); draw(); }
          catch (err) { toast(err.message, "err"); }
        };
      };
    });
    document.querySelectorAll("[data-ih]").forEach((b) => {
      b.onclick = async () => {
        const hist = await api(`/api/inventory/${b.dataset.ih}/history`);
        openModal("Stock Movement History", hist.length === 0 ? "<p class='muted'>No movements recorded yet.</p>" : `<table><thead><tr><th>Date</th><th>Type</th><th>Ref</th><th>Qty</th><th>Details</th></tr></thead><tbody>${hist.map((h) => `<tr><td>${esc((h.timestamp || "").slice(0, 16).replace("T", " "))}</td><td>${esc(h.movement_type)}</td><td>${esc(h.reference)}</td><td>${h.qty_change}</td><td>${esc(h.details)}</td></tr>`).join("")}</tbody></table>`);
      };
    });
  };
  await draw();
}

async function renderAdjustments() {
  const [prods, adjs] = await Promise.all([api("/api/products"), api("/api/adjustments")]);
  $("main-content").innerHTML = `
    <div class="page-header"><h2>Stock Adjustments</h2></div>
    <div class="grid-2">
      <div class="glass-card">
        <h3 style="margin-top:0">Record Adjustment</h3>
        <form id="adj-form" class="form-stack">
          <label>Product
            <select name="product_id">${prods.map((p) => `<option value="${p.id}">${esc(p.name)} (Stock: ${p.quantity})</option>`).join("")}</select>
          </label>
          <label>Type
            <select name="adjustment_type">${state.constants.stock_adjustment_types.map((t) => `<option>${esc(t)}</option>`).join("")}</select>
          </label>
          <label>Quantity <input type="number" min="1" name="quantity" value="1" required /></label>
          <label>Mandatory Reason <input name="reason" placeholder="Reason for stock change..." required /></label>
          <button class="btn btn-glow" type="submit">Apply Adjustment</button>
        </form>
      </div>
      <div class="glass-card">
        <h3 style="margin-top:0">Permanent Adjustment Log (${adjs.length})</h3>
        <div class="table-wrap"><table>
          <thead><tr><th>Date</th><th>Product</th><th>Type</th><th>Prev</th><th>New</th><th>Reason</th></tr></thead>
          <tbody>${adjs.map((a) => `<tr><td>${esc((a.created_at || "").slice(0, 16).replace("T", " "))}</td><td>${esc(a.product_name)}</td><td>${esc(a.adjustment_type)}</td><td>${a.previous_stock}</td><td>${a.new_stock}</td><td>${esc(a.reason)}</td></tr>`).join("")}</tbody>
        </table></div>
      </div>
    </div>`;
  $("adj-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const body = Object.fromEntries(new FormData(ev.target).entries());
    body.product_id = Number(body.product_id);
    body.quantity = Number(body.quantity);
    try { await api("/api/adjustments", { method: "POST", body: JSON.stringify(body) }); toast("Stock adjusted"); renderAdjustments(); }
    catch (err) { toast(err.message, "err"); }
  };
}

/* ---------------- 6. Customers & Suppliers ---------------- */

async function renderCustomers() {
  const rows = await api("/api/customers");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>Customers (${rows.length})</h2><button class="btn btn-glow" id="cu-add">+ Add Customer</button></div>
    <div class="glass-card table-wrap"><table>
      <thead><tr><th>Code</th><th>Name</th><th>Phone</th><th>Bills</th><th>Total Purchased</th><th>Balance Due</th><th>Actions</th></tr></thead>
      <tbody>${rows.map((c) => `<tr>
        <td>${esc(c.customer_code)}</td>
        <td><strong>${esc(c.name)}</strong></td>
        <td>${esc(c.phone || "-")}</td>
        <td>${c.bill_count}</td>
        <td>${esc(c.total_purchased_pkr)}</td>
        <td>${esc(c.outstanding_balance_pkr)}</td>
        <td>
          <button class="btn btn-secondary btn-sm" data-cp="${c.id}">Profile</button>
          ${c.is_walk_in ? "" : `<button class="btn btn-outline btn-sm" data-ce="${c.id}">Edit</button> <button class="btn btn-danger btn-sm" data-cd="${c.id}">Del</button>`}
        </td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  const openCu = (c) => {
    openModal(c ? "Edit Customer" : "New Customer", `<form id="cum-form" class="form-stack">
      <label>Name <input name="name" value="${esc(c?.name || "")}" required /></label>
      <label>Phone <input name="phone" value="${esc(c?.phone || "")}" /></label>
      <label>Address <input name="address" value="${esc(c?.address || "")}" /></label>
      <label>Notes <input name="notes" value="${esc(c?.notes || "")}" /></label>
      <button class="btn btn-glow" type="submit">Save</button>
    </form>`);
    $("cum-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const body = Object.fromEntries(new FormData(ev.target).entries());
      try {
        if (c) await api(`/api/customers/${c.id}`, { method: "PUT", body: JSON.stringify(body) });
        else await api("/api/customers", { method: "POST", body: JSON.stringify(body) });
        closeModal(); toast("Customer saved"); renderCustomers();
      } catch (err) { toast(err.message, "err"); }
    };
  };
  $("cu-add").onclick = () => openCu(null);
  document.querySelectorAll("[data-ce]").forEach((b) => (b.onclick = () => openCu(rows.find((x) => String(x.id) === b.dataset.ce))));
  document.querySelectorAll("[data-cd]").forEach((b) => (b.onclick = async () => {
    if (!window.confirm("Delete customer?")) return;
    try { await api(`/api/customers/${b.dataset.cd}`, { method: "DELETE" }); toast("Deleted"); renderCustomers(); }
    catch (err) { toast(err.message, "err"); }
  }));
  document.querySelectorAll("[data-cp]").forEach((b) => (b.onclick = async () => {
    const prof = await api(`/api/customers/${b.dataset.cp}`);
    openModal(`Customer Profile — ${prof.summary.name}`, `
      <p>Bills: <strong>${prof.summary.bill_count}</strong> &bull; Total: <strong>${esc(prof.summary.total_purchased_pkr)}</strong> &bull; Due: <strong>${esc(prof.summary.outstanding_balance_pkr)}</strong></p>
      <table><thead><tr><th>Bill #</th><th>Total</th><th>Method</th><th>Date</th></tr></thead><tbody>${prof.sales.map((s) => `<tr><td>${esc(s.bill_number)}</td><td>${esc(s.grand_total_pkr)}</td><td>${esc(s.payment_method)}</td><td>${esc((s.created_at || "").slice(0, 10))}</td></tr>`).join("")}</tbody></table>`);
  }));
}

async function renderSuppliers() {
  const rows = await api("/api/suppliers");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>Suppliers (${rows.length})</h2><button class="btn btn-glow" id="su-add">+ Add Supplier</button></div>
    <div class="glass-card table-wrap"><table>
      <thead><tr><th>Code</th><th>Name</th><th>Company</th><th>Phone</th><th>Invoices</th><th>Total</th><th>Payable</th><th>Actions</th></tr></thead>
      <tbody>${rows.map((s) => `<tr>
        <td>${esc(s.supplier_code)}</td>
        <td><strong>${esc(s.name)}</strong></td>
        <td>${esc(s.company_name || "-")}</td>
        <td>${esc(s.phone || "-")}</td>
        <td>${s.purchase_count}</td>
        <td>${esc(s.total_purchases_pkr)}</td>
        <td>${esc(s.outstanding_balance_pkr)}</td>
        <td>
          <button class="btn btn-secondary btn-sm" data-sp="${s.id}">History</button>
          <button class="btn btn-outline btn-sm" data-se="${s.id}">Edit</button>
          <button class="btn btn-danger btn-sm" data-sd="${s.id}">Del</button>
        </td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  const openSu = (s) => {
    openModal(s ? "Edit Supplier" : "New Supplier", `<form id="sum-form" class="form-stack">
      <div class="form-grid">
        <label>Name <input name="name" value="${esc(s?.name || "")}" required /></label>
        <label>Company <input name="company_name" value="${esc(s?.company_name || "")}" /></label>
        <label>Phone <input name="phone" value="${esc(s?.phone || "")}" /></label>
        <label>Email <input name="email" value="${esc(s?.email || "")}" /></label>
      </div>
      <label>Address <input name="address" value="${esc(s?.address || "")}" /></label>
      <label>Notes <input name="notes" value="${esc(s?.notes || "")}" /></label>
      <button class="btn btn-glow" type="submit">Save</button>
    </form>`);
    $("sum-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const body = Object.fromEntries(new FormData(ev.target).entries());
      try {
        if (s) await api(`/api/suppliers/${s.id}`, { method: "PUT", body: JSON.stringify(body) });
        else await api("/api/suppliers", { method: "POST", body: JSON.stringify(body) });
        closeModal(); toast("Supplier saved"); renderSuppliers();
      } catch (err) { toast(err.message, "err"); }
    };
  };
  $("su-add").onclick = () => openSu(null);
  document.querySelectorAll("[data-se]").forEach((b) => (b.onclick = () => openSu(rows.find((x) => String(x.id) === b.dataset.se))));
  document.querySelectorAll("[data-sd]").forEach((b) => (b.onclick = async () => {
    if (!window.confirm("Delete supplier?")) return;
    try { await api(`/api/suppliers/${b.dataset.sd}`, { method: "DELETE" }); toast("Deleted"); renderSuppliers(); }
    catch (err) { toast(err.message, "err"); }
  }));
  document.querySelectorAll("[data-sp]").forEach((b) => (b.onclick = async () => {
    const det = await api(`/api/suppliers/${b.dataset.sp}`);
    openModal(`Supplier History — ${det.summary.name}`, `<table><thead><tr><th>Invoice</th><th>Date</th><th>Total</th><th>Paid</th><th>Due</th></tr></thead><tbody>${det.purchases.map((p) => `<tr><td>${esc(p.invoice_number)}</td><td>${esc(p.purchase_date)}</td><td>${esc(p.total_amount_pkr)}</td><td>${esc(p.paid_amount_pkr)}</td><td>${esc(p.remaining_balance_pkr)}</td></tr>`).join("")}</tbody></table>`);
  }));
}

/* ---------------- 7. Purchases & Returns ---------------- */

async function renderPurchases() {
  const [purchases, returns, suppliers, products] = await Promise.all([
    api("/api/purchases"),
    api("/api/purchase-returns"),
    api("/api/suppliers"),
    api("/api/products"),
  ]);
  let draftLines = [];
  let purToken = newToken();

  const draw = () => {
    $("main-content").innerHTML = `
      <div class="page-header"><h2>Purchases &amp; Supplier Returns</h2></div>
      <div class="glass-card">
        <h3 style="margin-top:0">New Purchase Invoice</h3>
        ${
          suppliers.length === 0 || products.length === 0
            ? `<p class="muted">Create at least one Supplier and one Product first.</p>`
            : `<div class="toolbar">
                <select id="pur-prod" style="flex:1">${products.map((p) => `<option value="${p.id}">${esc(p.name)} (Cost: ${p.purchase_price})</option>`).join("")}</select>
                <input type="number" id="pur-qty" min="1" value="10" style="width:90px" placeholder="Qty" />
                <input type="number" step="0.01" id="pur-cost" min="0" value="${products[0]?.purchase_price || 0}" style="width:120px" placeholder="Unit Cost" />
                <button class="btn btn-secondary btn-sm" id="pur-addline">+ Add Item</button>
              </div>
              ${
                draftLines.length > 0
                  ? `<table><thead><tr><th>Product</th><th>Qty</th><th>Unit Cost</th><th>Subtotal</th><th></th></tr></thead><tbody>${draftLines
                      .map(
                        (l, i) => `<tr><td>${esc(l.name)}</td><td>${l.quantity}</td><td>${esc(fmtPkr(l.unit_cost))}</td><td>${esc(fmtPkr(l.quantity * l.unit_cost))}</td><td><button class="icon-btn" data-prl="${i}">&times;</button></td></tr>`
                      )
                      .join("")}</tbody></table>
                    <form id="pur-form" class="form-grid" style="margin-top:10px">
                      <label>Supplier <select name="supplier_id">${suppliers.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select></label>
                      <label>Paid Amount (PKR) <input type="number" step="0.01" min="0" name="paid_amount" value="${draftLines.reduce((s, l) => s + l.quantity * l.unit_cost, 0).toFixed(2)}" /></label>
                      <label>Method <select name="payment_method">${state.constants.payment_methods.map((m) => `<option>${esc(m)}</option>`).join("")}</select></label>
                      <label>Notes <input name="notes" /></label>
                      <div style="display:flex;align-items:flex-end"><button class="btn btn-glow btn-full" type="submit">Save Purchase Invoice</button></div>
                    </form>`
                  : `<p class="muted small">Add line items above to create a purchase invoice.</p>`
              }`
        }
      </div>

      <div class="grid-2">
        <div class="glass-card table-wrap">
          <h3 style="margin-top:0">Purchase History (${purchases.length})</h3>
          <table><thead><tr><th>Invoice</th><th>Supplier</th><th>Date</th><th>Total</th><th>Due</th><th>Actions</th></tr></thead>
            <tbody>${purchases.map((p) => `<tr>
              <td>${esc(p.invoice_number)}</td><td>${esc(p.supplier_name)}</td><td>${esc(p.purchase_date)}</td><td>${esc(p.total_amount_pkr)}</td><td>${esc(p.remaining_balance_pkr)}</td>
              <td style="white-space:nowrap">
                <a class="btn btn-outline btn-sm" href="/api/purchases/${p.id}/invoice.pdf" target="_blank">PDF</a>
                <button class="btn btn-secondary btn-sm" data-pret="${p.id}">Return</button>
              </td></tr>`).join("")}</tbody>
          </table>
        </div>
        <div class="glass-card table-wrap">
          <h3 style="margin-top:0">Purchase Returns (${returns.length})</h3>
          <table><thead><tr><th>Return #</th><th>Invoice</th><th>Supplier</th><th>Amount</th><th>Reason</th></tr></thead>
            <tbody>${returns.map((r) => `<tr><td>${esc(r.return_number)}</td><td>${esc(r.invoice_number)}</td><td>${esc(r.supplier_name)}</td><td>${esc(r.total_return_pkr)}</td><td>${esc(r.reason)}</td></tr>`).join("")}</tbody>
          </table>
        </div>
      </div>`;

    if ($("pur-addline")) {
      $("pur-prod").onchange = (e) => {
        const pr = products.find((p) => String(p.id) === e.target.value);
        if (pr) $("pur-cost").value = pr.purchase_price;
      };
      $("pur-addline").onclick = () => {
        const pr = products.find((p) => String(p.id) === $("pur-prod").value);
        const qty = Number($("pur-qty").value || 0);
        const unitCost = Number($("pur-cost").value || 0);
        if (!pr || qty <= 0) return toast("Select valid item & quantity.", "err");
        draftLines.push({ product_id: pr.id, name: pr.name, quantity: qty, unit_cost: unitCost });
        draw();
      };
    }
    document.querySelectorAll("[data-prl]").forEach((b) => (b.onclick = () => { draftLines.splice(Number(b.dataset.prl), 1); draw(); }));
    if ($("pur-form")) {
      $("pur-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = Object.fromEntries(new FormData(ev.target).entries());
        try {
          await api("/api/purchases", {
            method: "POST",
            body: JSON.stringify({
              supplier_id: Number(fd.supplier_id),
              items: draftLines.map((l) => ({ product_id: l.product_id, quantity: l.quantity, unit_cost: l.unit_cost })),
              paid_amount: Number(fd.paid_amount || 0),
              payment_method: fd.payment_method,
              notes: fd.notes,
              submission_token: purToken,
            }),
          });
          toast("Purchase invoice saved & stock updated!");
          renderPurchases();
        } catch (err) { toast(err.message, "err"); }
      };
    }
    document.querySelectorAll("[data-pret]").forEach((b) => {
      b.onclick = async () => {
        const retItems = await api(`/api/purchases/${b.dataset.pret}/returnable`);
        openModal("Purchase Return to Supplier", `
          <form id="pr-ret-form" class="form-stack">
            <table><thead><tr><th>Item</th><th>Avail</th><th>Return Qty</th></tr></thead><tbody>${retItems.map((it) => `<tr><td>${esc(it.product_name)}</td><td>${it.remaining_returnable_qty}</td><td><input type="number" min="0" max="${it.remaining_returnable_qty}" value="0" data-pi="${it.purchase_item_id}" style="width:80px" /></td></tr>`).join("")}</tbody></table>
            <label>Reason <input id="pr-reason" required /></label>
            <button class="btn btn-glow" type="submit">Submit Return</button>
          </form>`);
        $("pr-ret-form").onsubmit = async (ev) => {
          ev.preventDefault();
          const lines = [];
          document.querySelectorAll("[data-pi]").forEach((inp) => {
            const q = Number(inp.value || 0);
            if (q > 0) lines.push({ purchase_item_id: Number(inp.dataset.pi), quantity: q });
          });
          if (lines.length === 0) return toast("Enter return qty > 0", "err");
          try {
            await api(`/api/purchases/${b.dataset.pret}/returns`, {
              method: "POST",
              body: JSON.stringify({ items: lines, reason: $("pr-reason").value }),
            });
            closeModal(); toast("Purchase return saved"); renderPurchases();
          } catch (err) { toast(err.message, "err"); }
        };
      };
    });
  };
  draw();
}

/* ---------------- 8. Sales History & Sales Returns ---------------- */

async function renderSalesHistory() {
  let search = "", pm = "";
  const draw = async () => {
    const q = new URLSearchParams();
    if (search) q.set("search", search);
    if (pm) q.set("payment_method", pm);
    const sales = await api(`/api/sales?${q.toString()}`);
    $("main-content").innerHTML = `
      <div class="page-header"><h2>Sales History (${sales.length})</h2></div>
      <div class="glass-card">
        <div class="toolbar">
          <input id="sh-s" placeholder="Search bill # or customer..." value="${esc(search)}" style="flex:1;min-width:200px" />
          <select id="sh-pm"><option value="">All Payment Methods</option>${state.constants.payment_methods.map((m) => `<option ${pm === m ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>
          <button class="btn btn-glow btn-sm" id="sh-go">Search</button>
        </div>
        <div class="table-wrap"><table>
          <thead><tr><th>Bill #</th><th>Customer</th><th>Cashier</th><th>Method</th><th>Total</th><th>Status</th><th>Date</th><th>Receipt</th></tr></thead>
          <tbody>${sales.map((s) => `<tr>
            <td><strong>${esc(s.bill_number)}</strong></td>
            <td>${esc(s.customer_name)}</td>
            <td>${esc(s.cashier_name)}</td>
            <td>${esc(s.payment_method)}</td>
            <td>${esc(s.grand_total_pkr)}</td>
            <td><span class="pill pill-ok">${esc(s.status)}</span></td>
            <td>${esc((s.created_at || "").slice(0, 16).replace("T", " "))}</td>
            <td><button class="btn btn-secondary btn-sm" data-rec="${s.id}">View Receipt</button></td>
          </tr>`).join("")}</tbody>
        </table></div>
      </div>`;
    $("sh-go").onclick = () => { search = $("sh-s").value; pm = $("sh-pm").value; draw(); };
    document.querySelectorAll("[data-rec]").forEach((b) => (b.onclick = () => showReceiptModal(b.dataset.rec)));
  };
  await draw();
}

async function renderSalesReturns() {
  const returns = await api("/api/sales-returns");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>Sales Returns &amp; Refunds</h2></div>
    <div class="grid-2">
      <div class="glass-card">
        <h3 style="margin-top:0">Process Customer Return</h3>
        <div class="toolbar">
          <input id="sr-bill" placeholder="Enter Bill Number (e.g. ANZ-2026...)" style="flex:1" />
          <button class="btn btn-glow btn-sm" id="sr-find">Find Bill</button>
        </div>
        <div id="sr-workspace" class="muted small">Enter an exact bill number above to view returnable items.</div>
      </div>
      <div class="glass-card table-wrap">
        <h3 style="margin-top:0">Returns History (${returns.length})</h3>
        <table><thead><tr><th>Return #</th><th>Bill #</th><th>Customer</th><th>Refund</th><th>Reason</th></tr></thead>
          <tbody>${returns.map((r) => `<tr><td>${esc(r.return_number)}</td><td>${esc(r.bill_number)}</td><td>${esc(r.customer_name)}</td><td>${esc(r.total_refund_pkr)}</td><td>${esc(r.reason)}</td></tr>`).join("")}</tbody>
        </table>
      </div>
    </div>`;

  $("sr-find").onclick = async () => {
    const billNo = $("sr-bill").value.trim();
    if (!billNo) return;
    try {
      const res = await api(`/api/sales/by-bill/${encodeURIComponent(billNo)}/returnable`);
      $("sr-workspace").innerHTML = `
        <form id="sr-form" class="form-stack">
          <p><strong>${esc(res.sale.bill_number)}</strong> &bull; ${esc(res.sale.customer_name)}</p>
          <table><thead><tr><th>Item</th><th>Rem</th><th>Qty</th><th>Condition</th></tr></thead><tbody>${res.returnable_items.map((it) => `<tr>
            <td>${esc(it.product_name)}</td><td>${it.remaining_returnable_qty}</td>
            <td><input type="number" min="0" max="${it.remaining_returnable_qty}" value="0" data-si="${it.sale_item_id}" style="width:70px" /></td>
            <td><select data-sc="${it.sale_item_id}">${state.constants.return_conditions.map((c) => `<option>${esc(c)}</option>`).join("")}</select></td>
          </tr>`).join("")}</tbody></table>
          <label>Refund Method <select id="sr-pm">${state.constants.payment_methods.map((m) => `<option>${esc(m)}</option>`).join("")}</select></label>
          <label>Reason <input id="sr-reason" required /></label>
          <button class="btn btn-glow" type="submit">Complete Refund</button>
        </form>`;
      $("sr-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const items = [];
        document.querySelectorAll("[data-si]").forEach((inp) => {
          const q = Number(inp.value || 0);
          if (q > 0) {
            const cond = document.querySelector(`[data-sc="${inp.dataset.si}"]`).value;
            items.push({ sale_item_id: Number(inp.dataset.si), quantity: q, condition: cond });
          }
        });
        if (items.length === 0) return toast("Select return quantity > 0", "err");
        try {
          await api("/api/sales-returns", {
            method: "POST",
            body: JSON.stringify({
              sale_id: res.sale.id,
              items,
              reason: $("sr-reason").value,
              refund_method: $("sr-pm").value,
              restore_stock: true,
            }),
          });
          toast("Sales return completed!"); renderSalesReturns();
        } catch (err) { toast(err.message, "err"); }
      };
    } catch (err) { toast(err.message, "err"); }
  };
}

/* ---------------- 9. Expenses ---------------- */

async function renderExpenses() {
  const rows = await api("/api/expenses");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>Expenses (${rows.length})</h2><button class="btn btn-glow" id="ex-add">+ Add Expense</button></div>
    <div class="glass-card table-wrap"><table>
      <thead><tr><th>Date</th><th>Title</th><th>Category</th><th>Amount</th><th>Method</th><th>Actions</th></tr></thead>
      <tbody>${rows.map((e) => `<tr>
        <td>${esc(e.expense_date)}</td><td><strong>${esc(e.title)}</strong></td><td>${esc(e.category)}</td><td>${esc(e.amount_pkr)}</td><td>${esc(e.payment_method)}</td>
        <td><button class="btn btn-outline btn-sm" data-ee="${e.id}">Edit</button> <button class="btn btn-danger btn-sm" data-ed="${e.id}">Del</button></td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  const openEx = (e) => {
    openModal(e ? "Edit Expense" : "Record Expense", `<form id="exm-form" class="form-stack">
      <div class="form-grid">
        <label>Title <input name="title" value="${esc(e?.title || "")}" required /></label>
        <label>Category <select name="category">${state.constants.expense_categories.map((c) => `<option ${e?.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></label>
        <label>Amount (PKR) <input type="number" step="0.01" min="0.01" name="amount" value="${esc(e?.amount || "")}" required /></label>
        <label>Date <input type="date" name="expense_date" value="${esc(e?.expense_date || new Date().toISOString().slice(0, 10))}" /></label>
        <label>Method <select name="payment_method">${state.constants.payment_methods.map((m) => `<option ${e?.payment_method === m ? "selected" : ""}>${esc(m)}</option>`).join("")}</select></label>
      </div>
      <label>Description <input name="description" value="${esc(e?.description || "")}" /></label>
      <button class="btn btn-glow" type="submit">Save</button>
    </form>`);
    $("exm-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const body = Object.fromEntries(new FormData(ev.target).entries());
      try {
        if (e) await api(`/api/expenses/${e.id}`, { method: "PUT", body: JSON.stringify(body) });
        else await api("/api/expenses", { method: "POST", body: JSON.stringify(body) });
        closeModal(); toast("Saved"); renderExpenses();
      } catch (err) { toast(err.message, "err"); }
    };
  };
  $("ex-add").onclick = () => openEx(null);
  document.querySelectorAll("[data-ee]").forEach((b) => (b.onclick = () => openEx(rows.find((x) => String(x.id) === b.dataset.ee))));
  document.querySelectorAll("[data-ed]").forEach((b) => (b.onclick = async () => {
    if (!window.confirm("Delete expense?")) return;
    try { await api(`/api/expenses/${b.dataset.ed}`, { method: "DELETE" }); toast("Deleted"); renderExpenses(); }
    catch (err) { toast(err.message, "err"); }
  }));
}

/* ---------------- 10. Reports & Exports ---------------- */

async function renderReports() {
  let period = "daily", sd = "", ed = "";
  const draw = async () => {
    const q = new URLSearchParams({ period });
    if (period === "custom" && sd && ed) { q.set("start_date", sd); q.set("end_date", ed); }
    const data = await api(`/api/reports?${q.toString()}`);
    const r = data.report;
    $("main-content").innerHTML = `
      <div class="page-header">
        <h2>Financial Insights &amp; Exports</h2>
        <div class="tabs" style="margin:0">
          ${["daily", "weekly", "monthly", "custom"].map((p) => `<button class="tab-btn ${period === p ? "active" : ""}" data-rp="${p}">${p.toUpperCase()}</button>`).join("")}
        </div>
      </div>
      ${period === "custom" ? `<div class="glass-card toolbar"><input type="date" id="rp-sd" value="${esc(sd)}" /><input type="date" id="rp-ed" value="${esc(ed)}" /><button class="btn btn-glow btn-sm" id="rp-apply">Run</button></div>` : ""}
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">Net Sales</div><div class="kpi-value">${esc(r.net_sales_pkr)}</div></div>
        <div class="kpi-card"><div class="kpi-label">COGS</div><div class="kpi-value">${esc(r.cost_of_sold_products_pkr)}</div></div>
        <div class="kpi-card"><div class="kpi-label">Gross Profit</div><div class="kpi-value">${esc(r.gross_profit_pkr)}</div></div>
        <div class="kpi-card"><div class="kpi-label">Expenses</div><div class="kpi-value">${esc(r.expenses_pkr)}</div></div>
        <div class="kpi-card"><div class="kpi-label">Net Profit</div><div class="kpi-value">${esc(r.net_profit_pkr)}</div></div>
        <div class="kpi-card"><div class="kpi-label">Bills / Units</div><div class="kpi-value">${r.number_of_bills} / ${r.total_items_sold}</div></div>
      </div>
      <div class="glass-card">
        <h3 style="margin-top:0">Export Any Report (PDF / Excel / CSV)</h3>
        <div class="toolbar">
          <select id="exp-type">${state.constants.report_types.map((t) => `<option>${esc(t)}</option>`).join("")}</select>
          <button class="btn btn-glow btn-sm" data-efmt="csv">Download CSV</button>
          <button class="btn btn-secondary btn-sm" data-efmt="excel">Download Excel (.xlsx)</button>
          <button class="btn btn-outline btn-sm" data-efmt="pdf">Download PDF</button>
        </div>
      </div>
      <div class="grid-2">
        <div class="glass-card table-wrap"><h3 style="margin-top:0">Top Selling Products</h3><table><thead><tr><th>Product</th><th>Qty</th><th>Revenue</th><th>Gross Profit</th></tr></thead><tbody>${r.top_selling_products.map((p) => `<tr><td>${esc(p.product_name)}</td><td>${p.net_qty}</td><td>${esc(p.net_revenue_pkr)}</td><td>${esc(p.gross_profit_pkr)}</td></tr>`).join("") || "<tr><td colspan='4' class='muted'>No sales data</td></tr>"}</tbody></table></div>
        <div class="glass-card table-wrap"><h3 style="margin-top:0">Expense Breakdown</h3><table><thead><tr><th>Category</th><th>Amount</th></tr></thead><tbody>${r.expense_by_category.map((e) => `<tr><td>${esc(e.category)}</td><td>${esc(e.amount_pkr)}</td></tr>`).join("") || "<tr><td colspan='2' class='muted'>No expenses recorded</td></tr>"}</tbody></table></div>
      </div>`;
    document.querySelectorAll("[data-rp]").forEach((b) => (b.onclick = () => { period = b.dataset.rp; draw(); }));
    if ($("rp-apply")) $("rp-apply").onclick = () => { sd = $("rp-sd").value; ed = $("rp-ed").value; draw(); };
    document.querySelectorAll("[data-efmt]").forEach((b) => {
      b.onclick = () => {
        const eq = new URLSearchParams({ report_type: $("exp-type").value, fmt: b.dataset.efmt });
        if (r.start_date) eq.set("start_date", r.start_date);
        if (r.end_date) eq.set("end_date", r.end_date);
        window.open(`/api/reports/export?${eq.toString()}`, "_blank");
      };
    });
  };
  await draw();
}

/* ---------------- 11. Users, Audit Logs & Settings ---------------- */

async function renderUsers() {
  const users = await api("/api/users");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>User Accounts &amp; Roles (${users.length})</h2><button class="btn btn-glow" id="us-add">+ Create User</button></div>
    <div class="glass-card table-wrap"><table>
      <thead><tr><th>Username</th><th>Full Name</th><th>Role</th><th>Status</th><th>Last Login</th><th>Actions</th></tr></thead>
      <tbody>${users.map((u) => `<tr>
        <td><strong>${esc(u.username)}</strong></td><td>${esc(u.full_name)}</td><td><span class="pill pill-cyan">${esc(u.role)}</span></td>
        <td><span class="pill ${u.is_active ? "pill-ok" : "pill-bad"}">${u.is_active ? "Active" : "Disabled"}</span></td>
        <td>${esc((u.last_login_at || "-").slice(0, 16).replace("T", " "))}</td>
        <td>
          <button class="btn btn-outline btn-sm" data-ue="${u.id}">Edit</button>
          <button class="btn btn-secondary btn-sm" data-ur="${u.id}">Reset PW</button>
        </td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  $("us-add").onclick = () => {
    openModal("Create POS User", `<form id="usm-form" class="form-stack">
      <label>Username <input name="username" required /></label>
      <label>Full Name <input name="full_name" required /></label>
      <label>Role <select name="role">${state.constants.user_roles.map((r) => `<option>${esc(r)}</option>`).join("")}</select></label>
      <label>Password <input type="password" name="password" minlength="4" required /></label>
      <button class="btn btn-glow" type="submit">Create</button>
    </form>`);
    $("usm-form").onsubmit = async (ev) => {
      ev.preventDefault();
      try { await api("/api/users", { method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(ev.target).entries())) }); closeModal(); toast("User created"); renderUsers(); }
      catch (err) { toast(err.message, "err"); }
    };
  };
  document.querySelectorAll("[data-ue]").forEach((b) => (b.onclick = () => {
    const u = users.find((x) => String(x.id) === b.dataset.ue);
    openModal(`Edit ${u.username}`, `<form id="use-form" class="form-stack">
      <label>Full Name <input name="full_name" value="${esc(u.full_name)}" required /></label>
      <label>Role <select name="role">${state.constants.user_roles.map((r) => `<option ${u.role === r ? "selected" : ""}>${esc(r)}</option>`).join("")}</select></label>
      <label>Status <select name="is_active"><option value="true" ${u.is_active ? "selected" : ""}>Active</option><option value="false" ${!u.is_active ? "selected" : ""}>Disabled</option></select></label>
      <button class="btn btn-glow" type="submit">Save</button>
    </form>`);
    $("use-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const body = Object.fromEntries(new FormData(ev.target).entries());
      body.is_active = body.is_active === "true";
      try { await api(`/api/users/${u.id}`, { method: "PUT", body: JSON.stringify(body) }); closeModal(); toast("User updated"); renderUsers(); }
      catch (err) { toast(err.message, "err"); }
    };
  }));
  document.querySelectorAll("[data-ur]").forEach((b) => (b.onclick = () => {
    const pw = window.prompt("Enter new password (min 4 chars):");
    if (!pw) return;
    api(`/api/users/${b.dataset.ur}/reset-password`, { method: "POST", body: JSON.stringify({ new_password: pw }) })
      .then(() => toast("Password reset"))
      .catch((err) => toast(err.message, "err"));
  }));
}

async function renderAuditLogs() {
  const logs = await api("/api/audit-logs");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>Audit Logs (${logs.length})</h2></div>
    <div class="glass-card table-wrap"><table>
      <thead><tr><th>Timestamp</th><th>User</th><th>Role</th><th>Module</th><th>Action</th><th>Description</th></tr></thead>
      <tbody>${logs.map((l) => `<tr><td>${esc((l.created_at || "").slice(0, 19).replace("T", " "))}</td><td>${esc(l.username)}</td><td>${esc(l.user_role)}</td><td>${esc(l.module)}</td><td>${esc(l.action)}</td><td>${esc(l.description)}</td></tr>`).join("")}</tbody>
    </table></div>`;
}

async function renderSettings() {
  const s = await api("/api/settings");
  $("main-content").innerHTML = `
    <div class="page-header"><h2>POS Settings</h2></div>
    <div class="glass-card">
      <form id="set-form" class="form-stack">
        <div class="form-grid">
          <label>Shop Name <input name="shop_name" value="${esc(s.shop_name || "")}" /></label>
          <label>Contact <input name="shop_contact" value="${esc(s.shop_contact || "")}" /></label>
          <label>Expired Product Policy <select name="expired_product_policy"><option value="warn" ${s.expired_product_policy === "warn" ? "selected" : ""}>warn</option><option value="block" ${s.expired_product_policy === "block" ? "selected" : ""}>block</option></select></label>
          <label>Default Min Stock <input type="number" min="0" name="default_min_stock_level" value="${esc(s.default_min_stock_level || "5")}" /></label>
          <label>Expiry Alert Days <input type="number" min="1" name="expiry_alert_days" value="${esc(s.expiry_alert_days || "30")}" /></label>
          <label>Receipt Layout <select name="default_receipt_layout">${state.constants.receipt_layouts.map((l) => `<option ${s.default_receipt_layout === l ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
          <label>Allow Customer Credit <select name="allow_customer_credit"><option value="false" ${s.allow_customer_credit === "false" ? "selected" : ""}>false</option><option value="true" ${s.allow_customer_credit === "true" ? "selected" : ""}>true</option></select></label>
        </div>
        <label>Shop Address <input name="shop_address" value="${esc(s.shop_address || "")}" /></label>
        <button class="btn btn-glow" type="submit">Save Settings</button>
      </form>
    </div>`;
  $("set-form").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/settings", { method: "PUT", body: JSON.stringify({ settings: Object.fromEntries(new FormData(ev.target).entries()) }) });
      toast("Settings saved");
    } catch (err) { toast(err.message, "err"); }
  };
}

/* ---------------- Magical Visual Effects Engine ---------------- */

function initMagicalEffects() {
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Scroll Reveal Observer (shows all visible cards cleanly)
  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && !reduced) {
    const obs = new IntersectionObserver(
      (entries) => {
        entries.forEach((en) => {
          if (en.isIntersecting) {
            en.target.classList.add("reveal-visible");
            obs.unobserve(en.target);
          }
        });
      },
      { threshold: 0.12 }
    );
    reveals.forEach((el) => obs.observe(el));
  } else {
    reveals.forEach((el) => el.classList.add("reveal-visible"));
  }

  // Delegated button ripple micro-interaction
  document.addEventListener("click", (e) => {
    if (reduced) return;
    const btn = e.target.closest(".btn");
    if (!btn || btn.disabled) return;
    const rect = btn.getBoundingClientRect();
    const size = Math.max(rect.width, rect.height);
    const rip = document.createElement("span");
    rip.className = "btn-ripple";
    rip.style.width = `${size}px`;
    rip.style.height = `${size}px`;
    rip.style.left = `${e.clientX - rect.left - size / 2}px`;
    rip.style.top = `${e.clientY - rect.top - size / 2}px`;
    btn.appendChild(rip);
    setTimeout(() => rip.remove(), 580);
  });

  if (reduced) return;

  // Lightweight Floating Starfield Canvas
  const canvas = $("magic-particles");
  if (canvas && canvas.getContext) {
    const ctx = canvas.getContext("2d");
    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener("resize", resize);

    const dots = Array.from({ length: 42 }, (_, i) => ({
      x: Math.random() * window.innerWidth,
      y: Math.random() * window.innerHeight,
      r: 0.9 + Math.random() * 1.8,
      vx: (Math.random() - 0.5) * 0.25,
      vy: -0.12 - Math.random() * 0.28,
      color: i % 5 === 0 ? "#59D585" : i % 7 === 0 ? "#FFD500" : "#24DCFF",
      alpha: 0.22 + Math.random() * 0.55,
    }));

    const tick = () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      for (const d of dots) {
        d.x += d.vx;
        d.y += d.vy;
        if (d.y < -10) { d.y = canvas.height + 10; d.x = Math.random() * canvas.width; }
        if (d.x < -10) d.x = canvas.width + 10;
        if (d.x > canvas.width + 10) d.x = -10;
        ctx.globalAlpha = d.alpha;
        ctx.fillStyle = d.color;
        ctx.beginPath();
        ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2);
        ctx.fill();
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  // Interactive Cursor Glow + 3D Card Tilt (fine pointer devices)
  const isFinePointer = window.matchMedia && window.matchMedia("(pointer: fine)").matches;
  const glow = $("cursor-glow");
  let activeTilt = null;

  if (isFinePointer && glow) {
    document.addEventListener("pointermove", (e) => {
      glow.style.opacity = "1";
      glow.style.left = `${e.clientX}px`;
      glow.style.top = `${e.clientY}px`;

      const card = e.target.closest(".tilt-card, .kpi-card, .product-tile");
      if (activeTilt && activeTilt !== card) {
        activeTilt.style.transform = "";
        activeTilt = null;
      }
      if (card && !card.classList.contains("out")) {
        activeTilt = card;
        const r = card.getBoundingClientRect();
        const px = (e.clientX - r.left) / r.width - 0.5;
        const py = (e.clientY - r.top) / r.height - 0.5;
        card.style.transform = `perspective(900px) rotateX(${(-py * 5.5).toFixed(2)}deg) rotateY(${(px * 6.5).toFixed(2)}deg) translateY(-2px) scale(1.012)`;
      }
    });

    document.addEventListener("pointerleave", () => {
      glow.style.opacity = "0";
      if (activeTilt) {
        activeTilt.style.transform = "";
        activeTilt = null;
      }
    });

    // Hero 3D Glass Cube pointer interaction
    const stage = $("hero-cube-stage");
    const cube = $("hero-cube-3d");
    if (stage && cube) {
      stage.addEventListener("pointermove", (e) => {
        const r = stage.getBoundingClientRect();
        const px = (e.clientX - r.left) / r.width - 0.5;
        const py = (e.clientY - r.top) / r.height - 0.5;
        cube.style.animationPlayState = "paused";
        cube.style.transform = `rotateX(${(-py * 48).toFixed(1)}deg) rotateY(${(px * 58 + 25).toFixed(1)}deg)`;
      });
      stage.addEventListener("pointerleave", () => {
        cube.style.transform = "";
        cube.style.animationPlayState = "running";
      });
    }
  }

  // Smooth Parallax Scroll
  let parallaxTicking = false;
  window.addEventListener(
    "scroll",
    () => {
      if (parallaxTicking) return;
      parallaxTicking = true;
      requestAnimationFrame(() => {
        const sy = window.scrollY || 0;
        document.querySelectorAll("[data-parallax]").forEach((el) => {
          const factor = Number(el.dataset.parallax || 0);
          el.style.transform = `translate3d(0, ${(sy * factor).toFixed(1)}px, 0)`;
        });
        parallaxTicking = false;
      });
    },
    { passive: true }
  );
}

/* ---------------- Bootstrap ---------------- */

window.addEventListener("DOMContentLoaded", async () => {
  applyTheme(state.theme);
  startClock();
  initMagicalEffects();

  $("landing-theme-btn").onclick = toggleTheme;
  $("login-theme-btn").onclick = toggleTheme;
  $("theme-toggle-btn").onclick = toggleTheme;
  $("landing-signin-btn").onclick = showLogin;
  $("hero-launch-btn").onclick = showLogin;
  $("footer-signin-btn").onclick = showLogin;
  $("back-to-landing-btn").onclick = showLanding;
  $("user-switch-btn").onclick = openUserSwitchModal;
  $("modal-close").onclick = closeModal;
  $("modal-backdrop").onclick = (e) => { if (e.target === $("modal-backdrop")) closeModal(); };
  $("mobile-menu-btn").onclick = () => $("mobile-nav-drawer").classList.toggle("hidden");

  $("role-mode-btn").onclick = () => {
    if (!state.user || state.user.role !== "Admin") return;
    state.rolePreview = state.rolePreview === "Admin" ? "Cashier" : "Admin";
    updateUserHeaderUI();
    renderNavigation();
    navigate(state.currentView);
    toast(`Switched view mode to ${state.rolePreview}`);
  };

  $("login-form").onsubmit = async (ev) => {
    ev.preventDefault();
    $("login-error").classList.add("hidden");
    const username = $("login-username").value.trim();
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username,
          password: $("login-password").value,
        }),
      });
      if ($("remember-default-user").checked) {
        localStorage.setItem("anzish_default_user", username);
      }
      await showApp(res.user);
    } catch (err) {
      $("login-error").textContent = err.message;
      $("login-error").classList.remove("hidden");
    }
  };

  try {
    const health = await api("/api/health");
    if (health.is_vercel) $("vercel-login-notice").classList.remove("hidden");
    const me = await api("/api/auth/me");
    await showApp(me.user);
  } catch {
    showLanding();
    const savedDefault = localStorage.getItem("anzish_default_user");
    if (savedDefault && $("login-username")) $("login-username").value = savedDefault;
  } finally {
    const loader = $("app-loader");
    if (loader) setTimeout(() => loader.classList.add("done"), 260);
  }
});
