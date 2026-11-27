// PO Desk front end. Plain JavaScript, no build step.
// The UI only hides buttons the server would refuse anyway; every rule is
// enforced by the API (see app/permissions.py).
"use strict";

const $app = document.getElementById("app");
let ME = null;

// ---------- tiny helpers ----------
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid))); // text only: no HTML injection
  }
  return el;
}
function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), 3500);
}
function inr(v) {
  if (v === null || v === undefined || v === "") return "—";
  const n = String(v); const neg = n.startsWith("-");
  let [whole, frac = "00"] = n.replace("-", "").split(".");
  frac = (frac + "00").slice(0, 2);
  if (whole.length > 3) {
    let head = whole.slice(0, -3); const tail = whole.slice(-3); const g = [];
    while (head.length > 2) { g.unshift(head.slice(-2)); head = head.slice(0, -2); }
    if (head) g.unshift(head);
    whole = g.concat(tail).join(",");
  }
  return (neg ? "-" : "") + "₹" + whole + "." + frac;
}
function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const p = (x) => String(x).padStart(2, "0");
  return `${p(d.getDate())}-${p(d.getMonth() + 1)}-${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
const METHOD = { text_layer: "Read from PDF text", ocr: "Read by OCR — verify", manual: "Entered by hand" };
const statusBadge = (s) => h("span", { class: `badge s-${s}` }, s);
const methodBadge = (m) => h("span", { class: `badge m-${m}` }, METHOD[m] || m);

class ApiErr extends Error {
  constructor(status, body) {
    super((body && body.error && body.error.message) || `Request failed (${status})`);
    this.status = status; this.fields = (body && body.error && body.error.fields) || [];
  }
}
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", credentials: "same-origin", headers: {} };
  if (opts.json !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.json); }
  if (opts.form) init.body = opts.form;
  let res;
  try { res = await fetch(path, init); }
  catch { throw new ApiErr(0, { error: { message: "Cannot reach the server. Check your connection and try again." } }); }
  let body = null;
  try { body = await res.json(); } catch { /* non-JSON */ }
  if (res.status === 401 && !path.startsWith("/api/auth/login")) { ME = null; renderWho(); location.hash = "#/login"; }
  if (!res.ok) throw new ApiErr(res.status, body);
  return body;
}

// ---------- router ----------
async function route() {
  const hash = location.hash || "#/";
  if (!ME && hash !== "#/login") {
    try { ME = (await api("/api/auth/me")).user; } catch { location.hash = "#/login"; return; }
    renderWho();
  }
  const m = hash.match(/^#\/po\/(\d+)$/);
  if (hash === "#/login") return viewLogin();
  if (hash === "#/upload") return viewUpload();
  if (hash === "#/new") return viewPO(null);
  if (m) return viewPO(Number(m[1]));
  const tab = (hash.match(/^#\/list\/(\w+)$/) || [])[1];
  return viewList(tab);
}
window.addEventListener("hashchange", route);

function renderWho() {
  const w = document.getElementById("whoami");
  w.replaceChildren();
  if (!ME) return;
  w.append(
    h("span", {}, ME.display_name, " · ", h("span", { class: "muted", style: "color:inherit;opacity:.8" }, ME.roles.join(" + "))),
    h("button", { onclick: async () => { await api("/api/auth/logout", { method: "POST" }).catch(() => {}); ME = null; renderWho(); location.hash = "#/login"; } }, "Log out")
  );
}

// ---------- login ----------
function viewLogin() {
  const err = h("div");
  const user = h("input", { name: "username", autocomplete: "username", required: true, autofocus: true });
  const pass = h("input", { name: "password", type: "password", autocomplete: "current-password", required: true });
  const form = h("form", { class: "card login", onsubmit: async (e) => {
    e.preventDefault(); err.replaceChildren();
    try {
      const r = await api("/api/auth/login", { method: "POST", json: { username: user.value.trim(), password: pass.value } });
      ME = r.user; renderWho(); location.hash = "#/";
    } catch (ex) { err.replaceChildren(h("div", { class: "notice bad" }, ex.message)); }
  } },
    h("h1", {}, "Sign in"),
    h("p", { class: "muted small" }, "Purchase orders: upload, check, approve."),
    h("label", {}, "Username"), user, h("div", { style: "height:10px" }),
    h("label", {}, "Password"), pass, err, h("div", { style: "height:12px" }),
    h("button", { class: "primary", type: "submit" }, "Sign in"));
  $app.replaceChildren(form);
}

// ---------- list ----------
async function viewList(tab) {
  const isC = ME.roles.includes("creator"), isA = ME.roles.includes("approver");
  const tabs = [];
  if (isC) tabs.push(["mine", "My POs"]);
  if (isA) tabs.push(["queue", "Waiting for my decision"], ["decided", "Approved / rejected"]);
  tab = tab || (isA && !isC ? "queue" : "mine");
  const head = h("div", { class: "row" },
    h("h1", { style: "margin:0" }, "Purchase orders"), h("div", { class: "spacer" }),
    isC && h("a", { class: "btn primary", href: "#/upload" }, "Upload PO PDF"),
    isC && h("a", { class: "btn", href: "#/new" }, "Enter PO by hand"));
  const tabBar = h("div", { class: "tabs" }, tabs.map(([k, l]) => h("a", { href: `#/list/${k}`, class: k === tab ? "active" : "" }, l)));
  const body = h("div", { class: "card" }, h("p", { class: "muted" }, "Loading…"));
  $app.replaceChildren(head, h("div", { style: "height:12px" }), tabBar, body);
  try {
    const { items } = await api(`/api/pos?scope=${tab}`);
    if (!items.length) {
      body.replaceChildren(h("p", { class: "muted" }, tab === "queue" ? "Nothing is waiting for your decision." : "No purchase orders yet."));
      return;
    }
    body.replaceChildren(h("table", {},
      h("thead", {}, h("tr", {}, ["PO number", "Vendor", "PO date", "Total", "Status", "Raised by", "Updated"].map((t, i) => h("th", { class: i === 3 ? "num" : "" }, t)))),
      h("tbody", {}, items.map((p) => h("tr", { class: "clickable", onclick: () => (location.hash = `#/po/${p.id}`) },
        h("td", {}, h("a", { href: `#/po/${p.id}` }, p.po_number || "(no number yet)")),
        h("td", {}, p.vendor_name || "—"), h("td", {}, p.po_date_display || "—"),
        h("td", { class: "num" }, inr(p.document_total)), h("td", {}, statusBadge(p.status)),
        h("td", {}, p.creator), h("td", { class: "small muted" }, when(p.updated_at)))))));
  } catch (ex) { body.replaceChildren(h("div", { class: "notice bad" }, ex.message)); }
}

// ---------- upload ----------
function viewUpload() {
  const MAX = 5 * 1024 * 1024;
  const msg = h("div");
  const input = h("input", { type: "file", accept: "application/pdf,.pdf", style: "display:none" });
  const drop = h("div", { class: "drop" },
    h("p", {}, h("b", {}, "Drop a PO PDF here"), " or ", h("a", { href: "#", onclick: (e) => { e.preventDefault(); input.click(); } }, "choose a file")),
    h("p", { class: "muted small" }, "One PDF, up to 5 MB. Digital PDFs are read instantly; scans are tried with OCR."));
  async function send(file) {
    msg.replaceChildren();
    if (!file) return;
    if (file.size > MAX) return msg.replaceChildren(h("div", { class: "notice bad" }, "That file is larger than 5 MB."));
    const fd = new FormData(); fd.append("file", file);
    msg.replaceChildren(h("div", { class: "notice info" }, `Reading ${file.name}…`));
    try {
      const po = await api("/api/pos/upload", { method: "POST", form: fd });
      toast("PDF read. Please review the details.");
      location.hash = `#/po/${po.id}`;
    } catch (ex) { msg.replaceChildren(h("div", { class: "notice bad" }, ex.message)); }
  }
  input.addEventListener("change", () => send(input.files[0]));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); send(e.dataTransfer.files[0]); });
  $app.replaceChildren(h("p", {}, h("a", { href: "#/" }, "← All POs")), h("div", { class: "card" }, h("h1", {}, "Upload a purchase order"), drop, input, msg));
}

// ---------- PO page ----------
async function viewPO(id) {
  $app.replaceChildren(h("p", { class: "muted" }, "Loading…"));
  let po;
  if (id === null) {
    po = { id: null, status: "DRAFT", lines: [], history: [], extraction_method: "manual", is_mine: true,
           can: { edit: true, submit: false, decide: false }, checks: null };
  } else {
    try { po = await api(`/api/pos/${id}`); }
    catch (ex) { $app.replaceChildren(h("p", {}, h("a", { href: "#/" }, "← All POs")), h("div", { class: "notice bad" }, ex.message)); return; }
  }
  renderPO(po);
}

function renderPO(po, extraErrors, topMessage) {
  const editable = po.can.edit;
  const ro = editable ? null : true;
  const fieldErrors = {};
  for (const e of [...((po.checks && po.checks.errors) || []), ...(extraErrors || [])]) {
    const list = (fieldErrors[e.field] = fieldErrors[e.field] || []);
    if (!list.includes(e.message)) list.push(e.message);
  }
  const errCls = (f) => (fieldErrors[f] ? "err" : null);
  const fieldHint = (f) => fieldErrors[f] ? h("div", { class: "hint bad" }, fieldErrors[f].join(" ")) : null;

  const f = {
    po_number: h("input", { value: po.po_number || "", readonly: ro, class: errCls("po_number"), placeholder: "PO-2026-001" }),
    po_date: h("input", { value: po.po_date_display || "", readonly: ro, class: errCls("po_date"), placeholder: "DD-MM-YYYY" }),
    vendor_name: h("input", { value: po.vendor_name || "", readonly: ro, class: errCls("vendor_name") }),
    document_total: h("input", { value: po.document_total || "", readonly: ro, class: errCls("document_total"), inputmode: "decimal", placeholder: "124500.00" }),
  };

  // line items
  const tbody = h("tbody");
  const calcOut = h("b");
  function lineRow(ln, i) {
    const p = `lines.${i}`;
    const c = {
      sku: h("input", { value: ln.sku || "", readonly: ro, class: errCls(`${p}.sku`) }),
      description: h("input", { value: ln.description || "", readonly: ro, class: errCls(`${p}.description`) }),
      quantity: h("input", { value: ln.quantity || "", readonly: ro, class: errCls(`${p}.quantity`), inputmode: "decimal" }),
      unit_price: h("input", { value: ln.unit_price || "", readonly: ro, class: errCls(`${p}.unit_price`), inputmode: "decimal" }),
      line_total: h("input", { value: ln.line_total || "", readonly: ro, class: errCls(`${p}.line_total`), inputmode: "decimal" }),
    };
    const hint = h("div", { class: "hint" });
    const tr = h("tr", {},
      h("td", { class: "c-sku" }, c.sku), h("td", {}, c.description, fieldHint(`${p}.description`)),
      h("td", { class: "c-qty" }, c.quantity, fieldHint(`${p}.quantity`)),
      h("td", { class: "c-money" }, c.unit_price, fieldHint(`${p}.unit_price`)),
      h("td", { class: "c-money" }, c.line_total, hint, fieldHint(`${p}.line_total`)),
      h("td", { class: "c-x" }, editable && h("button", { type: "button", title: "Remove line", onclick: () => { tr.remove(); recalc(); } }, "×")));
    tr._cells = c; tr._hint = hint;
    for (const inp of Object.values(c)) inp.addEventListener("input", recalc);
    return tr;
  }
  const num = (s) => { const v = parseFloat(String(s).replace(/[₹,\s]|rs\.?|inr/gi, "")); return isNaN(v) ? null : v; };
  function recalc() { // instant feedback only; the server re-checks on save/submit
    let sum = 0;
    for (const tr of tbody.children) {
      const q = num(tr._cells.quantity.value), u = num(tr._cells.unit_price.value), t = num(tr._cells.line_total.value);
      if (q !== null && u !== null) {
        const exp = Math.round(q * u * 100) / 100;
        tr._hint.textContent = `qty × price = ${inr(exp.toFixed(2))}`;
        tr._hint.className = "hint" + (t !== null && Math.abs(exp - t) > 1 ? " bad" : "");
      } else tr._hint.textContent = "";
      if (t !== null) sum += t;
    }
    calcOut.textContent = tbody.children.length ? inr(sum.toFixed(2)) : "—";
  }
  po.lines.forEach((ln, i) => tbody.append(lineRow(ln, i)));
  const addBtn = editable && h("button", { type: "button", onclick: () => { tbody.append(lineRow({}, tbody.children.length)); recalc(); } }, "+ Add line");

  function collect() {
    return {
      po_number: f.po_number.value, po_date: f.po_date.value, vendor_name: f.vendor_name.value,
      document_total: f.document_total.value,
      lines: [...tbody.children].map((tr) => Object.fromEntries(Object.entries(tr._cells).map(([k, v]) => [k, v.value]))),
    };
  }
  async function save(quiet) {
    try {
      const saved = po.id === null
        ? await api("/api/pos", { method: "POST", json: collect() })
        : await api(`/api/pos/${po.id}`, { method: "PUT", json: collect() });
      if (po.id === null) { history.replaceState(null, "", `#/po/${saved.id}`); }
      if (!quiet) { toast("Saved."); renderPO(saved); }
      return saved;
    } catch (ex) {
      if (ex.fields.length) renderPOKeep(ex); else toast(ex.message);
      return null;
    }
  }
  function renderPOKeep(ex) { // keep what the user typed, highlight the bad fields
    const draft = Object.assign({}, po, collect(), { po_date_display: f.po_date.value, checks: null });
    renderPO(draft, ex.fields, ex.message);
  }
  async function act(path, json) {
    try { const r = await api(`/api/pos/${po.id}/${path}`, { method: "POST", json }); toast(`PO ${r.status.toLowerCase()}.`); renderPO(r); }
    catch (ex) {
      if (path === "submit" && ex.fields.length) renderPO(await api(`/api/pos/${po.id}`), ex.fields, ex.message);
      else { toast(ex.message); if (ex.status === 409) renderPO(await api(`/api/pos/${po.id}`), [], ex.message); }
    }
  }

  // banners: extraction note, checks, rejection
  const banner = h("div");
  if (topMessage) banner.append(h("div", { class: "notice bad" }, topMessage));
  if (po.extraction_note && po.status === "DRAFT") {
    banner.append(h("div", { class: `notice ${po.extraction_method === "text_layer" ? "info" : "warn"}` }, po.extraction_note));
  }
  if (po.status === "REJECTED" && po.rejection_reason) {
    banner.append(h("div", { class: "notice bad" }, h("b", {}, "Rejected: "), po.rejection_reason, editable ? " — fix the PO and submit it again." : ""));
  }
  const ch = po.checks;
  let checksBox = null;
  if (ch) {
    checksBox = h("div", {},
      ch.errors.length
        ? h("div", { class: "notice bad" }, h("b", {}, `${ch.errors.length} problem${ch.errors.length > 1 ? "s" : ""} to fix before submitting:`), h("ul", {}, ch.errors.map((e) => h("li", {}, e.message))))
        : h("div", { class: "notice ok" }, "✓ All checks passed: required fields present, line maths and PO total add up, PO number is unique."),
      ch.warnings.map((w) => h("div", { class: "notice warn" }, w.message)));
  }

  // action buttons
  const reason = h("textarea", { rows: 2, placeholder: "Reason for rejection (required)" });
  const actions = h("div", { class: "row" },
    editable && h("button", { onclick: () => save(false) }, po.id === null ? "Create draft" : "Save changes"),
    po.can.submit && h("button", { class: "primary", onclick: async () => { const s = await save(true); if (s) { po = s; act("submit"); } } },
      po.status === "REJECTED" ? "Save & resubmit" : "Save & submit for approval"),
    po.has_pdf && h("a", { class: "btn", href: `/api/pos/${po.id}/pdf`, target: "_blank", rel: "noopener" }, "View original PDF"));
  let decide = null;
  if (po.can.decide) {
    decide = h("div", { class: "card" }, h("h2", {}, "Your decision"),
      h("div", { class: "row" }, h("button", { class: "good", onclick: () => act("approve", {}) }, "Approve")),
      h("div", { style: "height:10px" }), h("label", {}, "Or reject with a reason"), reason, h("div", { style: "height:8px" }),
      h("button", { class: "bad", onclick: () => { if (!reason.value.trim()) { reason.classList.add("err"); toast("Please write a reason."); return; } act("reject", { reason: reason.value }); } }, "Reject"));
  } else if (po.status === "SUBMITTED" && po.is_mine && ME.roles.includes("approver")) {
    decide = h("div", { class: "notice info" }, "You raised this PO, so another approver must decide it.");
  }

  const page = [
    h("p", {}, h("a", { href: "#/" }, "← All POs")),
    h("div", { class: "row" }, h("h1", { style: "margin:0" }, po.po_number || (po.id === null ? "New purchase order" : "Purchase order")),
      po.id !== null && statusBadge(po.status), methodBadge(po.extraction_method), h("div", { class: "spacer" }),
      po.creator && h("span", { class: "muted small" }, "Raised by ", po.creator)),
    banner, checksBox, decide,
    h("div", { class: "card" }, h("h2", {}, "PO details"),
      h("div", { class: "grid" },
        h("div", {}, h("label", {}, "PO number"), f.po_number, fieldHint("po_number")),
        h("div", {}, h("label", {}, "PO date"), f.po_date, fieldHint("po_date")),
        h("div", {}, h("label", {}, "Vendor"), f.vendor_name, fieldHint("vendor_name")),
        h("div", {}, h("label", {}, "PO total (as printed)"), f.document_total, fieldHint("document_total"))),
      h("div", { class: "totals" },
        h("div", {}, h("span", { class: "muted small" }, "Printed PO total"), h("b", {}, inr(po.document_total))),
        h("div", {}, h("span", { class: "muted small" }, "Sum of line totals"), calcOut),
        po.totals_match === true ? h("div", {}, h("span", { class: "badge s-APPROVED" }, "Totals match")) :
        po.totals_match === false ? h("div", {}, h("span", { class: "badge s-REJECTED" }, "Totals do not match")) : null)),
    h("div", { class: "card" }, h("h2", {}, "Line items"),
      h("div", { style: "overflow-x:auto" }, h("table", { class: "lines" },
        h("thead", {}, h("tr", {}, h("th", {}, "SKU"), h("th", {}, "Description"), h("th", {}, "Qty"), h("th", {}, "Unit price ₹"), h("th", {}, "Line total ₹"), h("th", {}))),
        tbody)),
      fieldHint("lines"), h("div", { style: "height:8px" }), addBtn),
    h("div", { class: "card" }, actions),
    po.history && po.history.length ? h("div", { class: "card" }, h("h2", {}, "History"),
      h("ol", { class: "history" }, po.history.map((a) => h("li", {},
        h("b", {}, a.action), " by ", a.by, " · ", h("span", { class: "muted" }, when(a.at)),
        a.from_status && a.to_status && a.from_status !== a.to_status ? h("span", { class: "muted" }, ` (${a.from_status} → ${a.to_status})`) : null,
        a.remark ? h("div", { class: "small" }, a.remark) : null)))) : null,
  ];
  $app.replaceChildren(...page.filter(Boolean));
  recalc();
}

route();
