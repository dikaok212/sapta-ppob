
(() => {
"use strict";

const API = "";

const state = {
  csrf: "",
  username: "",
  categories: [],
  sources: [],
  providers: [],
  providerId: null,
  page: "dashboard",
  deferredInstall: null,
  report: null
};

const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];

const money = n =>
  new Intl.NumberFormat("id-ID", {
    style: "currency",
    currency: "IDR",
    maximumFractionDigits: 0
  }).format(Number(n || 0));

const dateFmt = d =>
  d
    ? new Date(`${String(d).slice(0, 10)}T00:00:00`).toLocaleDateString(
        "id-ID",
        { day: "2-digit", month: "short", year: "numeric" }
      )
    : "—";

const today = () => {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
};

const esc = s =>
  String(s ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[c]));

const toast = (message, type = "success") => {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  $("#toast-region").append(el);
  setTimeout(() => el.remove(), 3800);
};

// ============================================================
// API REQUEST
// ============================================================

async function request(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {})
  };

  if (
    state.csrf &&
    !["GET", "HEAD"].includes(
      (options.method || "GET").toUpperCase()
    )
  ) {
    headers["X-CSRF-Token"] = state.csrf;
  }

  const response = await fetch(`${API}${path}`, {
    credentials: "same-origin",
    ...options,
    headers
  });

  let data = {};

  try {
    data = await response.json();
  } catch {}

  if (response.status === 401) {
    showLogin();
    throw new Error(
      data.message || "Sesi berakhir. Silakan login kembali."
    );
  }

  if (!response.ok || data.success === false) {
    throw new Error(
      data.message || `Permintaan gagal (${response.status})`
    );
  }

  return data.data;
}

// ============================================================
// LOGIN DAN SESSION
// ============================================================

function showLogin() {
  state.csrf = "";
  $("#workspace").classList.add("hidden");
  $("#login-screen").classList.remove("hidden");
}

function showWorkspace(username) {
  state.username = username || "Administrator";

  $("#profile-name").textContent = state.username;
  $("#login-screen").classList.add("hidden");
  $("#workspace").classList.remove("hidden");

  $("#today-label").textContent = new Date().toLocaleDateString(
    "id-ID",
    {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric"
    }
  );

  navigate("dashboard");
  refreshAll();
}

async function checkSession() {
  try {
    const d = await request("/api/session");

    if (d.authenticated) {
      state.csrf = d.csrf_token;
      showWorkspace(d.username);
    } else {
      showLogin();
    }
  } catch {
    showLogin();
  }
}

async function login(e) {
  e.preventDefault();

  $("#login-error").textContent = "";

  const btn = e.submitter;
  btn.disabled = true;
  btn.textContent = "Memeriksa akses...";

  try {
    const d = await request("/api/login", {
      method: "POST",
      body: JSON.stringify({
        username: $("#login-username").value.trim(),
        password: $("#login-password").value
      })
    });

    state.csrf = d.csrf_token;
    $("#login-password").value = "";

    showWorkspace(d.username);
    toast("Selamat datang di SAPTA PPOB.");

  } catch (err) {
    $("#login-error").textContent = err.message;

  } finally {
    btn.disabled = false;
    btn.innerHTML = 'Masuk ke dashboard <span>↗</span>';
  }
}

// ============================================================
// NAVIGASI
// ============================================================

function navigate(page) {
  state.page = page;

  $$(".page").forEach(p => {
    p.classList.toggle("active", p.id === `page-${page}`);
  });

  $$("[data-page]").forEach(b => {
    b.classList.toggle("active", b.dataset.page === page);
  });

  const labels = {
    dashboard: "Ringkasan",
    transactions: "Buku kas",
    advances: "Talangan dana",
    providers: "Deposit provider",
    reports: "Laporan",
    categories: "Kategori"
  };

  $("#page-crumb").textContent = labels[page] || page;

  if (page === "transactions") loadTransactions();
  if (page === "advances") loadAdvances();
  if (page === "providers") loadProviders();
  if (page === "reports") loadReport();
  if (page === "categories") loadCategories();
}

// ============================================================
// REFRESH DATA
// ============================================================

async function refreshAll() {
  try {
    const [
      dash,
      cats,
      adv,
      providers,
      sources
    ] = await Promise.all([
      request("/api/dashboard"),
      request("/api/categories"),
      request("/api/advances"),
      request("/api/providers"),
      request("/api/fund-sources")
    ]);

    state.categories = cats || [];
    state.providers = providers || [];
    state.sources = sources || [];

    const mitra = state.providers.find(
      p => (p.provider_name || "").toLowerCase() === "mitra shopee"
    ) || state.providers[0];

    state.providerId =
      mitra?.id || mitra?.provider_account_id || null;

    renderDashboard(dash, adv, mitra);
    loadTransactions(true);

  } catch (e) {
    toast(e.message, "error");
  }
}

// ============================================================
// DASHBOARD
// ============================================================

function renderDashboard(d, adv, provider) {
  $("#dash-balance").textContent = money(d.current_balance);
  $("#dash-income").textContent = money(d.month_income);
  $("#dash-expense").textContent = money(d.month_expense);
  $("#dash-net").textContent = money(d.month_net);

  $("#dash-provider").textContent = money(
    provider?.current_balance
  );

  const remaining = (adv || []).reduce(
    (a, x) => a + Number(x.remaining_amount || 0),
    0
  );

  $("#dash-advance").textContent = money(remaining);

  $("#dash-month").textContent = new Date().toLocaleDateString(
    "id-ID",
    { month: "long", year: "numeric" }
  );

  $("#dash-date").textContent = dateFmt(d.date);
}

// ============================================================
// TABEL TRANSAKSI
// ============================================================

function txRows(rows, compact = false) {
  if (!rows?.length) {
    return '<div class="empty-state">Belum ada transaksi pada periode ini.</div>';
  }

  return `
    <table class="data-table">
      <thead>
        <tr>
          <th>Tanggal</th>
          <th>Keterangan</th>
          <th>Kategori</th>
          <th>Jenis</th>
          <th style="text-align:right">Nominal</th>
          ${compact ? "" : "<th>Aksi</th>"}
        </tr>
      </thead>
      <tbody>
        ${rows.map(r => `
          <tr>
            <td>${dateFmt(r.transaction_date)}</td>
            <td>
              <b>${esc(r.description)}</b>
              ${
                r.reference_number
                  ? `<br><small>${esc(r.reference_number)}</small>`
                  : ""
              }
            </td>
            <td>${esc(r.category_name || "—")}</td>
            <td>
              <span class="type-pill ${r.transaction_type}">
                ${
                  r.transaction_type === "income"
                    ? "Pemasukan"
                    : "Pengeluaran"
                }
              </span>
            </td>
            <td
              class="${
                r.transaction_type === "income"
                  ? "amount-income"
                  : "amount-expense"
              }"
              style="text-align:right"
            >
              ${r.transaction_type === "income" ? "+" : "−"}
              ${money(r.amount)}
            </td>
            ${
              compact
                ? ""
                : `
                  <td>
                    <button
                      class="row-action"
                      data-delete-tx="${esc(r.id)}"
                    >
                      Hapus
                    </button>
                  </td>
                `
            }
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
}

async function loadTransactions(silent = false) {
  try {
    const p = new URLSearchParams({
      limit: "500"
    });

    if ($("#transaction-filter")?.value) {
      p.set("type", $("#transaction-filter").value);
    }

    if ($("#tx-start")?.value) {
      p.set("start_date", $("#tx-start").value);
    }

    if ($("#tx-end")?.value) {
      p.set("end_date", $("#tx-end").value);
    }

    const rows = await request(`/api/transactions?${p}`);

    $("#transactions-table").innerHTML = txRows(rows);
    $("#tx-count").textContent = `${rows.length} catatan`;

    $("#recent-transactions").innerHTML = txRows(
      rows.slice(0, 6),
      true
    );

  } catch (e) {
    if (!silent) toast(e.message, "error");
  }
}

// ============================================================
// TALANGAN
// ============================================================

async function loadAdvances() {
  try {
    const rows = await request("/api/advances");

    $("#advance-count").textContent = `${rows.length} catatan`;

    if (!rows.length) {
      $("#advances-table").innerHTML =
        '<div class="empty-state">Belum ada talangan tercatat.</div>';
      return;
    }

    $("#advances-table").innerHTML = `
      <table class="data-table">
        <thead>
          <tr>
            <th>Tanggal</th>
            <th>Sumber</th>
            <th>Tujuan</th>
            <th>Nilai awal</th>
            <th>Sudah kembali</th>
            <th>Sisa</th>
            <th>Status</th>
            <th>Aksi</th>
          </tr>
        </thead>
        <tbody>
          ${rows.map(x => `
            <tr>
              <td>${dateFmt(x.advance_date)}</td>
              <td><b>${esc(x.source_name)}</b></td>
              <td>${esc(x.purpose)}</td>
              <td>${money(x.amount)}</td>
              <td>${money(x.repaid_amount)}</td>
              <td><b>${money(x.remaining_amount)}</b></td>
              <td>
                <span class="status-pill ${esc(x.status)}">
                  ${
                    x.status === "paid"
                      ? "Lunas"
                      : x.status === "partial"
                        ? "Sebagian"
                        : "Belum lunas"
                  }
                </span>
              </td>
              <td>
                ${
                  Number(x.remaining_amount) > 0
                    ? `
                      <button
                        class="row-action"
                        data-repay="${esc(x.id)}"
                        data-remaining="${esc(x.remaining_amount)}"
                        data-source="${esc(x.source_name)}"
                      >
                        Kembalikan
                      </button>
                    `
                    : "—"
                }
              </td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;

  } catch (e) {
    toast(e.message, "error");
  }
}

// ============================================================
// PROVIDER DEPOSIT
// ============================================================

async function loadProviders() {
  try {
    const list = await request("/api/providers");

    state.providers = list || [];

    const p = list.find(
      x => (x.provider_name || "").toLowerCase() === "mitra shopee"
    ) || list[0];

    state.providerId =
      p?.id || p?.provider_account_id || null;

    $("#provider-balance").textContent = money(
      p?.current_balance
    );

    if (!state.providerId) {
      $("#provider-table").innerHTML =
        '<div class="empty-state">Akun provider belum tersedia.</div>';
      return;
    }

    const rows = await request(
      `/api/providers/${state.providerId}/entries?limit=500`
    );

    $("#provider-count").textContent = `${rows.length} mutasi`;

    $("#provider-table").innerHTML = rows.length
      ? `
        <table class="data-table">
          <thead>
            <tr>
              <th>Tanggal</th>
              <th>Jenis mutasi</th>
              <th>Keterangan</th>
              <th>Referensi</th>
              <th style="text-align:right">Nominal</th>
              <th>Aksi</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map(x => {
              const plus = [
                "opening",
                "deposit",
                "adjustment_in",
                "refund"
              ].includes(x.entry_type);

              const names = {
                opening: "Saldo awal",
                deposit: "Top-up",
                usage: "Penggunaan",
                adjustment_in: "Penyesuaian masuk",
                adjustment_out: "Penyesuaian keluar",
                refund: "Pengembalian"
              };

              return `
                <tr>
                  <td>${dateFmt(x.entry_date)}</td>
                  <td>
                    <b>${names[x.entry_type] || esc(x.entry_type)}</b>
                  </td>
                  <td>${esc(x.description)}</td>
                  <td>${esc(x.reference_number || "—")}</td>
                  <td
                    class="${plus ? "amount-income" : "amount-expense"}"
                    style="text-align:right"
                  >
                    ${plus ? "+" : "−"} ${money(x.amount)}
                  </td>
                  <td>
                    ${
                      x.entry_type === "deposit" && x.cash_transaction_id
                        ? `<button class="row-action" data-delete-provider-entry="${esc(x.id)}">Hapus</button>`
                        : "—"
                    }
                  </td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      `
      : '<div class="empty-state">Belum ada mutasi deposit.</div>';

  } catch (e) {
    toast(e.message, "error");
  }
}

// ============================================================
// KATEGORI
// ============================================================

async function loadCategories() {
  try {
    state.categories = await request("/api/categories");

    for (const type of ["income", "expense"]) {
      const arr = state.categories.filter(
        x => x.transaction_type === type
      );

      $(`#${type}-categories`).innerHTML = arr.length
        ? arr.map(x => `
            <div class="category-item">
              <span
                class="category-dot"
                style="background:${
                  type === "income" ? "#6cb49c" : "#d68b8b"
                }"
              ></span>
              <span>${esc(x.name)}</span>
              <small>${x.is_system ? "Sistem" : "Kustom"}</small>
              ${
                !x.is_system
                  ? `<button class="row-action" data-delete-category="${esc(x.id)}" data-category-name="${esc(x.name)}">Hapus</button>`
                  : ""
              }
            </div>
          `).join("")
        : '<div class="empty-state">Belum ada kategori.</div>';
    }

  } catch (e) {
    toast(e.message, "error");
  }
}

// ============================================================
// REKAP KATEGORI LAPORAN
// ============================================================

function renderCategoryTable(rows, type) {
  if (!Array.isArray(rows) || !rows.length) {
    return '<div class="empty-state">Belum ada transaksi kategori ini.</div>';
  }

  const total = rows.reduce(
    (sum, item) => sum + Number(item.total || 0),
    0
  );

  return `
    <table class="data-table">
      <thead>
        <tr>
          <th>Kategori</th>
          <th style="text-align:center">Jumlah transaksi</th>
          <th style="text-align:right">Total nominal</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map(item => `
          <tr>
            <td><b>${esc(item.category_name || "Tanpa kategori")}</b></td>
            <td style="text-align:center">
              ${Number(item.transaction_count || 0)}
            </td>
            <td
              class="${type === "income" ? "amount-income" : "amount-expense"}"
              style="text-align:right"
            >
              ${money(item.total)}
            </td>
          </tr>
        `).join("")}
        <tr>
          <td colspan="2"><b>Total ${type === "income" ? "pemasukan" : "pengeluaran"}</b></td>
          <td style="text-align:right">
            <b>${money(total)}</b>
          </td>
        </tr>
      </tbody>
    </table>
  `;
}

function renderCategorySummary(report) {
  let container = $("#report-category-summary");

  if (!container) {
    container = document.createElement("div");
    container.id = "report-category-summary";
    container.className = "report-category-summary";

    const reportTable = $("#report-table");

    if (reportTable?.parentElement) {
      reportTable.parentElement.insertBefore(
        container,
        reportTable
      );
    }
  }

  const incomeRows = report.income_categories || [];
  const expenseRows = report.expense_categories || [];

  container.innerHTML = `
    <div style="
      display:grid;
      grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));
      gap:16px;
      margin:18px 0;
    ">
      <section class="panel" style="min-width:0">
        <div class="panel-heading">
          <div>
            <span class="eyebrow">INCOME SUMMARY</span>
            <h3>Rekap pemasukan per kategori</h3>
          </div>
        </div>
        <div class="table-wrap">
          ${renderCategoryTable(incomeRows, "income")}
        </div>
      </section>

      <section class="panel" style="min-width:0">
        <div class="panel-heading">
          <div>
            <span class="eyebrow">EXPENSE SUMMARY</span>
            <h3>Rekap pengeluaran per kategori</h3>
          </div>
        </div>
        <div class="table-wrap">
          ${renderCategoryTable(expenseRows, "expense")}
        </div>
      </section>
    </div>
  `;
}

// ============================================================
// LAPORAN BULANAN
// ============================================================

async function loadReport() {
  const now = new Date();
  const month = $("#report-month");

  if (!month.options.length) {
    month.innerHTML = Array.from(
      { length: 12 },
      (_, i) => `
        <option value="${i + 1}">
          ${new Date(2000, i, 1).toLocaleDateString(
            "id-ID",
            { month: "long" }
          )}
        </option>
      `
    ).join("");

    month.value = now.getMonth() + 1;

    $("#report-year").innerHTML = Array.from(
      { length: 8 },
      (_, i) => `<option>${now.getFullYear() - i}</option>`
    ).join("");
  }

  try {
    const r = await request(
      `/api/reports/monthly?year=${$("#report-year").value}&month=${$("#report-month").value}`
    );

    state.report = r;

    $("#report-summary").innerHTML = [
      ["Saldo awal", r.opening_balance],
      ["Pemasukan", r.total_income],
      ["Pengeluaran", r.total_expense],
      ["Saldo akhir", r.closing_balance]
    ].map((x, i) => `
      <article class="metric-card">
        <span class="metric-name">${x[0]}</span>
        <strong>${money(x[1])}</strong>
        <small class="metric-foot">
          ${
            i === 1
              ? "Arus masuk"
              : i === 2
                ? "Arus keluar"
                : "Posisi kas"
          }
        </small>
      </article>
    `).join("");

    renderCategorySummary(r);

    $("#report-table").innerHTML = r.transactions.length
      ? `
        <table class="data-table">
          <thead>
            <tr>
              <th>Tanggal</th>
              <th>Keterangan</th>
              <th>Kategori</th>
              <th>Pemasukan</th>
              <th>Pengeluaran</th>
              <th>Saldo berjalan</th>
            </tr>
          </thead>
          <tbody>
            ${r.transactions.map(x => `
              <tr>
                <td>${dateFmt(x.transaction_date)}</td>
                <td><b>${esc(x.description)}</b></td>
                <td>${esc(x.category_name || "—")}</td>
                <td class="amount-income">
                  ${
                    x.transaction_type === "income"
                      ? money(x.amount)
                      : "—"
                  }
                </td>
                <td class="amount-expense">
                  ${
                    x.transaction_type === "expense"
                      ? money(x.amount)
                      : "—"
                  }
                </td>
                <td><b>${money(x.running_balance)}</b></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `
      : '<div class="empty-state">Tidak ada transaksi pada periode ini.</div>';

  } catch (e) {
    toast(e.message, "error");
  }
}

// ============================================================
// FORM FIELD
// ============================================================

function field(
  name,
  label,
  type = "text",
  value = "",
  opts = {}
) {
  const full = opts.full ? " full" : "";
  let input;

  if (type === "select") {
    input = `
      <select
        name="${name}"
        ${opts.required === false ? "" : "required"}
      >
        ${(opts.options || []).map(o => `
          <option
            value="${esc(o.value)}"
            ${String(o.value) === String(value) ? "selected" : ""}
          >
            ${esc(o.label)}
          </option>
        `).join("")}
      </select>
    `;

  } else if (type === "textarea") {
    input = `
      <textarea
        name="${name}"
        placeholder="${esc(opts.placeholder || "")}"
      >${esc(value)}</textarea>
    `;

  } else {
    input = `
      <input
        name="${name}"
        type="${type}"
        value="${esc(value)}"
        ${opts.required === false ? "" : "required"}
        ${opts.min !== undefined ? `min="${opts.min}"` : ""}
        ${opts.max !== undefined ? `max="${opts.max}"` : ""}
        ${opts.step ? `step="${opts.step}"` : ""}
        placeholder="${esc(opts.placeholder || "")}"
      >
    `;
  }

  return `
    <label class="field${full}">
      ${label}
      ${input}
      ${
        opts.hint
          ? `<small class="hint">${opts.hint}</small>`
          : ""
      }
    </label>
  `;
}

// ============================================================
// MODAL
// ============================================================

function openModal(title, kicker, fields, submitLabel, handler) {
  $("#modal-title").textContent = title;
  $("#modal-kicker").textContent = kicker;
  $("#modal-fields").innerHTML = fields;
  $("#modal-submit").textContent = submitLabel;
  $("#modal-error").textContent = "";

  $("#modal-backdrop").classList.remove("hidden");

  $("#modal-form").onsubmit = async e => {
    e.preventDefault();

    const btn = $("#modal-submit");
    btn.disabled = true;
    btn.textContent = "Menyimpan...";

    const data = Object.fromEntries(
      new FormData(e.currentTarget).entries()
    );

    try {
      await handler(data);
      closeModal();

    } catch (err) {
      $("#modal-error").textContent = err.message;

    } finally {
      btn.disabled = false;
      btn.textContent = submitLabel;
    }
  };
}

function closeModal() {
  $("#modal-backdrop").classList.add("hidden");
  $("#modal-form").onsubmit = null;
}

// ============================================================
// FORM TRANSAKSI — DIPERBAIKI
// ============================================================

async function transactionModal(type) {
  // Ambil kategori terbaru setiap kali form transaksi dibuka.
  try {
    state.categories = await request("/api/categories") || [];
  } catch (error) {
    toast("Gagal memuat kategori: " + error.message, "error");
    return;
  }

  const categoryOptions = selectedType =>
    state.categories
      .filter(x =>
        x.transaction_type === selectedType &&
        x.is_active !== false
      )
      .map(x => ({
        value: x.id,
        label: x.name
      }));

  const initialOptions = categoryOptions(type);

  openModal(
    type === "income"
      ? "Catat pemasukan"
      : "Catat pengeluaran",

    "BUKU KAS · TRANSAKSI BARU",

    field(
      "transaction_date",
      "Tanggal",
      "date",
      today()
    ) +

    field(
      "transaction_type",
      "Jenis",
      "select",
      type,
      {
        options: [
          { value: "income", label: "Pemasukan" },
          { value: "expense", label: "Pengeluaran" }
        ]
      }
    ) +

    field(
      "category_id",
      "Kategori",
      "select",
      initialOptions[0]?.value || "",
      {
        options: initialOptions.length
          ? initialOptions
          : [{
              value: "",
              label: "Belum ada kategori untuk jenis ini"
            }],
        required: true,
        hint: initialOptions.length
          ? "Pilih kategori dari Master Kategori."
          : "Tambahkan kategori terlebih dahulu melalui menu Kategori."
      }
    ) +

    field(
      "amount",
      "Nominal (Rp)",
      "number",
      "",
      { step: "0.01", min: "0.01" }
    ) +

    field(
      "description",
      "Keterangan",
      "text",
      "",
      {
        full: true,
        placeholder: "Contoh: Komisi transaksi PPOB"
      }
    ) +

    field(
      "reference_number",
      "Nomor referensi (opsional)",
      "text",
      ""
    ) +

    field(
      "notes",
      "Catatan tambahan (opsional)",
      "textarea",
      "",
      { full: true, required: false }
    ),

    "Simpan transaksi",

    async d => {
      if (!d.category_id) {
        throw new Error(
          "Kategori belum tersedia. Tambahkan kategori terlebih dahulu."
        );
      }

      await request("/api/transactions", {
        method: "POST",
        body: JSON.stringify(d)
      });

      toast("Transaksi berhasil dicatat.");

      await refreshAll();

      if (state.page === "transactions") {
        loadTransactions();
      }
    }
  );

  const typeSelect = $(
    "#modal-fields select[name=transaction_type]"
  );

  const categorySelect = $(
    "#modal-fields select[name=category_id]"
  );

  typeSelect.addEventListener("change", () => {
    const options = categoryOptions(typeSelect.value);

    categorySelect.innerHTML = options.length
      ? options.map(o => `
          <option value="${esc(o.value)}">
            ${esc(o.label)}
          </option>
        `).join("")
      : '<option value="">Belum ada kategori untuk jenis ini</option>';

    categorySelect.value = options[0]?.value || "";

    $("#modal-title").textContent =
      typeSelect.value === "income"
        ? "Catat pemasukan"
        : "Catat pengeluaran";

    const hint = categorySelect
      .closest(".field")
      ?.querySelector(".hint");

    if (hint) {
      hint.textContent = options.length
        ? "Pilih kategori dari Master Kategori."
        : "Tambahkan kategori terlebih dahulu melalui menu Kategori.";
    }
  });
}

// ============================================================
// FORM TALANGAN
// ============================================================

function advanceModal() {
  openModal(
    "Catat dana talangan",
    "INTERNAL FUNDING · DANA MASUK",

    field(
      "advance_date",
      "Tanggal diterima",
      "date",
      today()
    ) +

    field(
      "fund_source_id",
      "Sumber dana",
      "select",
      "",
      {
        options: state.sources.map(x => ({
          value: x.id,
          label: x.name
        }))
      }
    ) +

    field(
      "amount",
      "Nominal talangan (Rp)",
      "number",
      "",
      { min: "0.01", step: "0.01" }
    ) +

    field(
      "purpose",
      "Tujuan talangan",
      "text",
      "",
      {
        full: true,
        placeholder: "Keperluan penambahan saldo PPOB"
      }
    ) +

    field(
      "notes",
      "Catatan (opsional)",
      "textarea",
      "",
      { full: true, required: false }
    ),

    "Simpan talangan",

    async d => {
      await request("/api/advances", {
        method: "POST",
        body: JSON.stringify(d)
      });

      toast("Talangan berhasil dicatat.");

      await refreshAll();
      loadAdvances();
    }
  );
}

// ============================================================
// FORM PENGEMBALIAN TALANGAN
// ============================================================

function repaymentModal(id, remaining, source) {
  openModal(
    "Pengembalian talangan",
    `PEMBAYARAN · ${source}`,

    field(
      "transaction_date",
      "Tanggal pengembalian",
      "date",
      today()
    ) +

    field(
      "amount",
      "Nominal pengembalian (Rp)",
      "number",
      "",
      {
        min: "0.01",
        max: remaining,
        step: "0.01",
        hint: `Sisa kewajiban: ${money(remaining)}`
      }
    ) +

    field(
      "notes",
      "Catatan (opsional)",
      "textarea",
      "",
      { full: true, required: false }
    ),

    "Catat pengembalian",

    async d => {
      await request(`/api/advances/${id}/repayments`, {
        method: "POST",
        body: JSON.stringify(d)
      });

      toast("Pengembalian talangan berhasil dicatat.");

      await refreshAll();
      loadAdvances();
    }
  );
}

// ============================================================
// FORM TOP-UP PROVIDER
// ============================================================

function providerTopup() {
  if (!state.providerId) {
    toast("Akun Mitra Shopee tidak ditemukan.", "error");
    return;
  }

  openModal(
    "Catat top-up deposit",
    "MITRA SHOPEE · KAS KELUAR / DEPOSIT MASUK",

    field(
      "entry_date",
      "Tanggal top-up",
      "date",
      today()
    ) +

    field(
      "amount",
      "Nominal top-up (Rp)",
      "number",
      "",
      { min: "0.01", step: "0.01" }
    ) +

    field(
      "description",
      "Keterangan",
      "text",
      "",
      {
        full: true,
        placeholder: "Top-up saldo Mitra Shopee"
      }
    ) +

    field(
      "reference_number",
      "Nomor referensi (opsional)",
      "text",
      ""
    ) +

    field(
      "notes",
      "Catatan (opsional)",
      "textarea",
      "",
      { full: true, required: false }
    ),

    "Simpan top-up",

    async d => {
      await request(
        `/api/providers/${state.providerId}/topups`,
        {
          method: "POST",
          body: JSON.stringify(d)
        }
      );

      toast(
        "Top-up tercatat pada buku kas dan deposit provider."
      );

      await refreshAll();
      loadProviders();
    }
  );
}

// ============================================================
// FORM MUTASI PROVIDER
// ============================================================

function providerEntry(kind) {
  if (!state.providerId) {
    toast("Akun provider tidak ditemukan.", "error");
    return;
  }

  const map = {
    usage: [
      "Catat penggunaan saldo",
      "usage"
    ],
    adjustment: [
      "Penyesuaian saldo",
      "adjustment_in"
    ]
  };

  const [title, defaultType] = map[kind];

  openModal(
    title,
    "MUTASI SALDO PROVIDER",

    field(
      "entry_date",
      "Tanggal mutasi",
      "date",
      today()
    ) +

    field(
      "entry_type",
      "Jenis mutasi",
      "select",
      defaultType,
      {
        options: [
          { value: "usage", label: "Penggunaan saldo" },
          { value: "adjustment_in", label: "Penyesuaian masuk" },
          { value: "adjustment_out", label: "Penyesuaian keluar" },
          { value: "refund", label: "Pengembalian saldo" }
        ]
      }
    ) +

    field(
      "amount",
      "Nominal (Rp)",
      "number",
      "",
      { min: "0.01", step: "0.01" }
    ) +

    field(
      "description",
      "Keterangan",
      "text",
      "",
      { full: true }
    ) +

    field(
      "reference_number",
      "Nomor referensi (opsional)",
      "text",
      ""
    ) +

    field(
      "notes",
      "Catatan (opsional)",
      "textarea",
      "",
      { full: true, required: false }
    ),

    "Simpan mutasi",

    async d => {
      await request(
        `/api/providers/${state.providerId}/entries`,
        {
          method: "POST",
          body: JSON.stringify(d)
        }
      );

      toast("Mutasi deposit berhasil dicatat.");

      loadProviders();
      refreshAll();
    }
  );
}

// ============================================================
// FORM KATEGORI
// ============================================================

function categoryModal() {
  openModal(
    "Tambah kategori",
    "MASTER DATA",

    field(
      "name",
      "Nama kategori",
      "text",
      "",
      { full: true }
    ) +

    field(
      "transaction_type",
      "Jenis kategori",
      "select",
      "income",
      {
        options: [
          { value: "income", label: "Pemasukan" },
          { value: "expense", label: "Pengeluaran" }
        ]
      }
    ) +

    field(
      "description",
      "Deskripsi (opsional)",
      "textarea",
      "",
      { full: true, required: false }
    ),

    "Tambah kategori",

    async d => {
      await request("/api/categories", {
        method: "POST",
        body: JSON.stringify(d)
      });

      toast("Kategori berhasil ditambahkan.");
      await loadCategories();
    }
  );
}

// ============================================================
// LOGOUT
// ============================================================

async function logout() {
  try {
    await request("/api/logout", {
      method: "POST",
      body: "{}"
    });
  } catch {}

  showLogin();
  toast("Sesi telah diakhiri.");
}

// ============================================================
// EVENT LISTENERS
// ============================================================

document.addEventListener("click", e => {
  const nav = e.target.closest("[data-page]");

  if (nav) {
    e.preventDefault();
    navigate(nav.dataset.page);
    return;
  }

  const action = e.target.closest("[data-action]")?.dataset.action;

  if (action) {
    if (action === "new-transaction") {
      transactionModal("income");
    }

    if (action === "new-income") {
      transactionModal("income");
    }

    if (action === "new-expense") {
      transactionModal("expense");
    }

    if (action === "new-advance") {
      advanceModal();
    }

    if (action === "provider-topup") {
      providerTopup();
    }

    if (action === "provider-usage") {
      providerEntry("usage");
    }

    if (action === "provider-adjustment") {
      providerEntry("adjustment");
    }

    if (action === "new-category") {
      categoryModal();
    }

    return;
  }

  const repay = e.target.closest("[data-repay]");

  if (repay) {
    repaymentModal(
      repay.dataset.repay,
      repay.dataset.remaining,
      repay.dataset.source
    );
    return;
  }

  const deleteProviderEntry = e.target.closest("[data-delete-provider-entry]");
  if (deleteProviderEntry) {
    const entryId = deleteProviderEntry.dataset.deleteProviderEntry;
    if (!state.providerId) return;
    if (confirm(
      "Hapus catatan top-up ini? Transaksi pengeluaran kas yang terhubung juga akan dihapus. Tindakan ini tidak dapat dibatalkan."
    )) {
      request(
        `/api/providers/${state.providerId}/entries/${entryId}`,
        { method: "DELETE", body: "{}" }
      )
        .then(async () => {
          toast("Top-up dan pengeluaran kas terkait berhasil dihapus.");
          await refreshAll();
          await loadProviders();
          await loadTransactions(true);
        })
        .catch(x => toast(x.message, "error"));
    }
    return;
  }

  const deleteCategory = e.target.closest("[data-delete-category]");
  if (deleteCategory) {
    const categoryId = deleteCategory.dataset.deleteCategory;
    const categoryName = deleteCategory.dataset.categoryName || "kategori ini";
    if (confirm(
      `Hapus kategori "${categoryName}"? Jika sudah dipakai transaksi, kategori hanya dinonaktifkan agar riwayat tetap aman.`
    )) {
      request(`/api/categories/${categoryId}`, {
        method: "DELETE",
        body: "{}"
      })
        .then(async result => {
          toast(
            result?.action === "deactivated"
              ? "Kategori dinonaktifkan; riwayat transaksi tetap tersimpan."
              : "Kategori berhasil dihapus permanen."
          );
          await refreshAll();
          await loadCategories();
        })
        .catch(x => toast(x.message, "error"));
    }
    return;
  }

  const del = e.target.closest("[data-delete-tx]");

  if (del) {
    if (
      confirm(
        "Hapus transaksi ini? Tindakan ini tidak dapat dibatalkan."
      )
    ) {
      request(
        `/api/transactions/${del.dataset.deleteTx}`,
        {
          method: "DELETE",
          body: "{}"
        }
      )
        .then(() => {
          toast("Transaksi dihapus.");
          refreshAll();
          loadTransactions();
        })
        .catch(x => toast(x.message, "error"));
    }
  }
});

// ============================================================
// INITIALIZATION
// ============================================================

$("#login-form").addEventListener("submit", login);

$("#toggle-password").addEventListener("click", () => {
  $("#login-password").type =
    $("#login-password").type === "password"
      ? "text"
      : "password";
});

$("#logout-btn").addEventListener("click", logout);
$("#refresh-btn").addEventListener("click", refreshAll);

$("#modal-close").addEventListener("click", closeModal);
$("#modal-cancel").addEventListener("click", closeModal);

$("#modal-backdrop").addEventListener("click", e => {
  if (e.target.id === "modal-backdrop") {
    closeModal();
  }
});

$("#apply-tx-filter").addEventListener(
  "click",
  () => loadTransactions()
);

$("#load-report").addEventListener(
  "click",
  loadReport
);

async function exportMonthlyExcel() {
  const button = $("#print-report");
  const year = $("#report-year").value;
  const month = $("#report-month").value;

  if (!year || !month) {
    toast("Pilih bulan dan tahun laporan terlebih dahulu.", "error");
    return;
  }

  const originalText = button.textContent;
  button.disabled = true;
  button.textContent = "Menyiapkan Excel...";

  try {
    const response = await fetch(
      `/api/reports/monthly/export.xlsx?year=${encodeURIComponent(year)}&month=${encodeURIComponent(month)}`,
      {
        method: "GET",
        credentials: "same-origin"
      }
    );

    if (response.status === 401) {
      showLogin();
      throw new Error("Sesi berakhir. Silakan login kembali.");
    }

    if (!response.ok) {
      let message = "Gagal mengunduh laporan Excel.";
      try {
        const data = await response.json();
        if (data.message) message = data.message;
      } catch {}
      throw new Error(message);
    }

    const blob = await response.blob();
    if (!blob.size) {
      throw new Error("File Excel yang diterima kosong.");
    }

    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const selectedMonth = $("#report-month").selectedOptions[0];
    const monthName = selectedMonth
      ? selectedMonth.textContent.trim().toLowerCase()
      : `bulan-${month}`;

    link.href = url;
    link.download = `Laporan_SAPTA_PPOB_${monthName}_${year}.xlsx`;
    document.body.appendChild(link);
    link.click();
    link.remove();

    // Beri waktu browser memulai unduhan sebelum URL dibersihkan.
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    toast("Laporan Excel berhasil diunduh.");
  } catch (error) {
    toast(error.message || "Ekspor Excel gagal.", "error");
  } finally {
    button.disabled = false;
    button.textContent = originalText;
  }
}

$("#print-report").addEventListener("click", exportMonthlyExcel);

// ============================================================
// PWA INSTALLATION
// ============================================================

window.addEventListener("beforeinstallprompt", e => {
  e.preventDefault();
  state.deferredInstall = e;
  $("#install-btn").classList.remove("hidden");
});

$("#install-btn").addEventListener("click", async () => {
  if (!state.deferredInstall) return;

  state.deferredInstall.prompt();

  await state.deferredInstall.userChoice;

  state.deferredInstall = null;
  $("#install-btn").classList.add("hidden");
});

// ============================================================
// SERVICE WORKER
// ============================================================

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker
      .register("/sw.js")
      .catch(() => {});
  });
}

// ============================================================
// START APPLICATION
// ============================================================

(async () => {
  try {
    state.sources = await request("/api/fund-sources");
  } catch {}

  await checkSession();
})();

})();
