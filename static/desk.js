const main = document.querySelector("#main");
const dialog = document.querySelector("#dialog");
const form = document.querySelector("#edit-form");
const announce = document.querySelector("#announce");
const sidebar = document.querySelector("#sidebar");
const queueToggle = document.querySelector("#queue-toggle");
const samplesToggle = document.querySelector("#samples-toggle");
const sampleList = document.querySelector("#sample-list");
let desk, invoice, activeId, activeLine = 0, toastTimer;

const esc = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[character]));
function money(value, currency = desk.currency) {
  if (value == null) return "—";
  if (!currency || !/^[A-Z]{3}$/.test(currency)) return amount(value);
  return new Intl.NumberFormat(navigator.language, {style: "currency", currency,
    minimumFractionDigits: 2, maximumFractionDigits: 2}).format(Number(value));
}
const amount = value => value == null ? "—" : new Intl.NumberFormat(navigator.language,
  {minimumFractionDigits: 2, maximumFractionDigits: 2}).format(Number(value));
const signed = (value, currency) => value == null ? "—" : Number(value) > 0 ? "+" + money(value, currency) : money(value, currency);
const signedAmount = value => value == null ? "—" : Number(value) > 0 ? "+" + amount(value) : amount(value);
const statusClass = status => status.toLowerCase().replaceAll(" ", "-");
// Red for anything that disagrees with the PO; amber for anything the clerk still has to confirm or fill in.
const severity = issue => /variance|absent|more than once|above|not on PO|mismatch|duplicate|does not|superseded/i.test(issue) ? "bad" : "check";
const industrial = () => desk.profile === "industrial";
const shortDate = value => value ? new Date(value + "T12:00:00").toLocaleDateString(navigator.language, {day: "numeric", month: "short"}) : "";
const roleChip = role => role ? `<span class="role">${esc(role)}</span>` : "";

async function request(url, payload) {
  const settings = payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
  };
  const response = await fetch(url, settings);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function notify(message, error = false) {
  announce.textContent = message;
  announce.className = error ? "error visible" : "visible";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => announce.className = "", 4300);
}

async function refresh(id) {
  desk = await request("/api/desk");
  activeId = id ?? desk.invoices[0]?.id;
  invoice = activeId == null ? null : await request("/api/invoices/" + activeId);
  render();
}

function setMenu(open, focusFirst = false) {
  sampleList.hidden = !open;
  samplesToggle.setAttribute("aria-expanded", String(open));
  if (open && focusFirst) sampleList.querySelector("button")?.focus();
}

function setQueue(open) {
  sidebar.classList.toggle("reveal", open);
  queueToggle.setAttribute("aria-expanded", String(open));
}

function renderChrome() {
  document.querySelector("#demo-strip").hidden = !desk.demo;
  document.querySelector("#queue-count").textContent = desk.invoices.length;
  document.querySelector("#queue").innerHTML = desk.invoices.length ? desk.invoices.map(entry => `
    <button class="queue-row ${entry.id === activeId ? "selected" : ""}" type="button" data-invoice="${entry.id}" ${entry.id === activeId ? 'aria-current="true"' : ""}>
      <span class="queue-line"><strong>${esc(entry.number)}</strong><span class="state ${statusClass(entry.status)}">${esc(entry.status === "Waiting for goods receipt" ? "Waiting for GR" : entry.status)}</span></span>
      <span class="queue-meta">${esc(entry.supplier || "Supplier invoice")}</span>
      <span class="queue-meta">${entry.po ? esc(entry.po) : '<span class="missing">PO required</span>'}</span>
      ${entry.approved_by === "system" ? '<span class="queue-meta">Approved automatically</span>' : ""}
      ${entry.discount_until && entry.status !== "Approved" ? `<span class="queue-meta skonto">Skonto until ${esc(shortDate(entry.discount_until))}</span>` : ""}
    </button>`).join("") : '<p class="queue-empty">No invoices yet.</p>';
  document.querySelector("#samples-menu").hidden = !desk.demo;
  sampleList.innerHTML = Object.entries(desk.samples).map(([key, name]) => `
    <div class="menu-row"><button type="button" data-sample="${key}">${esc(key.slice(0, 2))} ${esc(name)}</button>
    <a href="/samples/${esc(desk.sample_files[key])}" aria-label="Download ${esc(name)}">${esc(desk.sample_files[key].split(".").pop().toUpperCase())}</a></div>`).join("");
  document.querySelector("#upload").disabled = Boolean(desk.setup_error);
}

function render() {
  renderChrome();
  if (!invoice) {
    main.innerHTML = `<section class="empty">
      <h1>${desk.setup_error ? "Set up your workspace" : "Invoice queue"}</h1>${desk.setup_error ?
        `<p>Create a workspace JSON file with a parts catalogue, purchase orders and a PDF layout. The Parts Ledger README describes the file formats. Restart the app afterwards.</p><p class="setup-error">${esc(desk.setup_error)}</p>` :
        `<p>No invoices yet. Upload a text PDF${industrial() ? " or e-invoice" : ""} from ${esc(desk.supplier)} to check it against the purchase orders.</p>
         ${desk.inbox ? `<p>Files dropped into <code>${esc(desk.inbox)}</code> are loaded automatically.</p>` : ""}
         <button class="button primary" type="button" data-upload>Upload PDF</button>`}</section>`;
    main.setAttribute("aria-busy", "false");
    return;
  }
  const lines = invoice.lines;
  activeLine = Math.min(activeLine, Math.max(lines.length - 1, 0));
  const hasIssues = !invoice.ready;
  const supplier = invoice.supplier || desk.supplier || "Supplier invoice";
  const locked = invoice.status === "Approved";
  const onHold = invoice.status === "On hold";
  const waiting = invoice.status === "Waiting for goods receipt";
  const currency = invoice.currency;
  const actions = locked ? `<a class="button primary" href="/api/invoices/${activeId}/export">Export CSV</a>` : `
    <button class="button secondary" type="button" data-action="${onHold ? "resume" : "hold"}">${onHold ? "Resume review" : "Hold invoice"}</button>
    <button class="button primary" type="button" data-action="approve" ${hasIssues || onHold || waiting || desk.setup_error ? 'disabled title="Reconcile every line and resume review before approval"' : ""}>Approve</button>`;
  const variance = Number(invoice.net);
  main.innerHTML = `
    ${desk.setup_error ? `<div class="notice error-notice"><strong>Workspace configuration needs attention.</strong> ${esc(desk.setup_error)}</div>` : ""}
    ${desk.data_error ? `<div class="notice error-notice"><strong>ERP export problem.</strong> ${esc(desk.data_error)}</div>` : ""}
    <section class="bill-head" aria-label="Invoice">
      <div class="bill-id">
        <div class="title-line"><h1>Invoice ${esc(invoice.number)}</h1><span class="badge state ${statusClass(invoice.status)}">${esc(invoice.status)}</span></div>
        <dl class="bill-meta">
          <div><dt>Supplier</dt><dd>${esc(supplier)}</dd></div>
          <div><dt>Purchase order</dt><dd>${invoice.po ? esc(invoice.po) : '<span class="missing">Required</span>'}</dd></div>
          <div><dt>Currency</dt><dd>${currency ? esc(currency) : '<span class="missing">Required</span>'}</dd></div>
          ${industrial() ? `<div><dt>Format</dt><dd>${esc(invoice.format || "PDF")}</dd></div>
          ${invoice.invoice_date ? `<div><dt>Invoice date</dt><dd>${esc(shortDate(invoice.invoice_date))}</dd></div>` : ""}
          ${invoice.discount ? `<div><dt>Skonto</dt><dd>${esc(amount(invoice.discount.percent))} % until ${esc(shortDate(invoice.discount.until))}${invoice.discount_amount ? ` (${money(invoice.discount_amount, currency)})` : ""}</dd></div>` : ""}` : ""}
          ${locked ? "" : '<div class="meta-edit"><button class="link-button" type="button" data-action="header">Edit details</button></div>'}
        </dl>
      </div>
      <div class="bill-actions">${actions}</div>
    </section>
    <dl class="metrics ${industrial() ? "wide" : ""}" aria-label="Invoice summary">
      <div><dt>${industrial() ? "Net" : "Invoice total"}</dt><dd>${money(invoice.total, currency)}${invoice.incomplete ? '<small>Readable lines only</small>' : ""}</dd></div>
      ${industrial() ? `<div><dt>VAT</dt><dd>${money(invoice.vat, currency)}</dd></div><div><dt>Gross</dt><dd>${money(invoice.gross, currency)}</dd></div>` : ""}
      <div><dt>PO total</dt><dd>${money(invoice.po_total)}</dd></div>
      <div><dt>Variance</dt><dd class="${variance > 0 ? "over" : variance < 0 ? "under" : ""}">${signed(invoice.net)}</dd></div>
      <div><dt>Lines reconciled</dt><dd>${invoice.reconciled} of ${lines.length}</dd></div>
    </dl>
    ${statusNotice(hasIssues, locked, onHold, waiting)}
    <section class="lines" aria-labelledby="lines-title">
      <div class="section-head"><h2 id="lines-title">Invoice lines</h2>
        <p>Amounts in ${esc(currency || desk.currency || "invoice currency")}${invoice.po ? `, checked against ${esc(invoice.po)}` : ""}</p></div>
      <div class="table-wrap"><table class="line-table" aria-labelledby="lines-title">
        <thead><tr>
          <th scope="col" class="n">#</th><th scope="col">Supplier code</th><th scope="col">Description</th><th scope="col">Catalogue part</th>
          <th scope="col" class="n">Qty billed</th>${industrial() ? '<th scope="col">Unit</th>' : ""}<th scope="col" class="n">Unit price billed</th><th scope="col" class="n">PO qty</th><th scope="col" class="n">PO price</th>${industrial() ? '<th scope="col" class="n" title="Received on the goods receipts and not yet billed">Open GR</th>' : ""}
          <th scope="col" class="n">Line total</th><th scope="col" class="n">Variance</th><th scope="col">Status</th><th scope="col"><span class="visually-hidden">Actions</span></th>
        </tr></thead>
        <tbody>${lines.map((line, index) => lineRow(line, index, locked)).join("")}</tbody>
      </table></div>
    </section>
    <div class="lower">
      <section class="panel source-panel" aria-labelledby="source-title">
        <div class="panel-head"><div><h2 id="source-title">Source PDF</h2><p class="source-file">${esc(invoice.filename)}</p></div>
          <a class="button secondary small" href="/api/source/${invoice.digest}#page=${lines[activeLine]?.page ?? 1}" target="_blank" rel="noopener">View PDF</a></div>
        <div class="evidence">
          <div class="evidence-head" aria-hidden="true"><span>Line</span><span>Page</span><span>Extracted text</span></div>
          ${lines.map((line, index) => `
            <button class="evidence-row ${activeLine === index ? "active" : ""}" type="button" data-line="${index}" aria-pressed="${activeLine === index}" aria-label="Line ${index + 1}, page ${line.page}: ${esc(line.source)}">
              <span class="n">${index + 1}</span><span class="n">${line.page}</span><code>${esc(line.source)}</code>
            </button>`).join("")}
        </div>
      </section>
      <section class="panel history-panel" aria-labelledby="history-title">
        <div class="panel-head"><h2 id="history-title">History</h2></div>
        <ol class="history">${invoice.history.slice().reverse().map(entry => `
          <li><span class="event">${esc(entry.event)}${entry.by ? ` <span class="by">by ${esc(entry.by)}</span>` : ""}${entry.source ? ` <a href="/api/source/${entry.source}" target="_blank" rel="noopener">View copy</a>` : ""}</span>
          <time datetime="${esc(entry.at)}">${esc(new Date(entry.at).toLocaleString(navigator.language, {dateStyle: "medium", timeStyle: "short"}))}</time></li>`).join("")}</ol>
      </section>
    </div>`;
  main.setAttribute("aria-busy", "false");
}

function statusNotice(hasIssues, locked, onHold, waiting) {
  if (locked && invoice.approved_by === "system") return '<div class="notice good"><strong>Approved automatically.</strong> Every line matched the purchase order, the goods receipt and the VAT, so nobody had to look at it. The posting is recorded and every CSV export returns this snapshot.</div>';
  if (locked) return '<div class="notice good"><strong>Approved for accounting.</strong> The posting is recorded and every CSV export returns this snapshot.</div>';
  if (waiting) return `<div class="notice hold"><p><strong>Waiting for goods receipt.</strong> More is billed than has been received so far. The desk checks again with every goods-receipt export and approves the invoice if it then matches.${invoice.waiting_until ? ` If nothing arrives by ${esc(shortDate(invoice.waiting_until))}, it goes to the maintenance planner.` : ""}</p>
    <p><button class="link-button" type="button" data-action="resume">Review it now instead</button></p></div>`;
  const held = onHold ? invoice.history.slice().reverse().find(entry => entry.event.startsWith("Held: ")) : null;
  const holdLine = onHold ? `<p><strong>On hold.</strong> ${held ? esc(held.event.slice(6)) : ""} Resume review, or upload the supplier's corrected copy under the same invoice number.</p>` : "";
  if (!hasIssues) {
    return `<div class="notice ${onHold ? "hold" : "good"}">${holdLine}<p><strong>Invoice and purchase order reconcile.</strong>${onHold ? "" : " Approve to record the posting."}</p></div>`;
  }
  const items = [
    ...invoice.lines.flatMap((line, index) => line.issues.map((issue, n) =>
      `<li><button class="link-button" type="button" data-line="${index}">Line ${index + 1}: ${esc(issue)}</button>${roleChip(line.routes?.[n])}</li>`)),
    ...invoice.header_issues.map((issue, n) => `<li>${esc(issue)}${roleChip(invoice.header_routes?.[n])}</li>`),
  ];
  const request = industrial() ? '<button class="button secondary small" type="button" data-action="request">Draft supplier request</button>' : "";
  const owners = industrial() && invoice.waiting_on?.length ? ` <span class="owners">Waiting on: ${invoice.waiting_on.map(esc).join(", ")}</span>` : "";
  return `<div class="notice ${onHold ? "hold" : "warning"}">${holdLine}
    <div class="issue-summary"><strong>To resolve before approval</strong>${owners}<ul>${items.join("")}</ul>${request}</div></div>`;
}

function lineRow(line, index, locked) {
  const has = issue => line.issues.some(found => found.startsWith(issue));
  const flag = (...issues) => {
    const found = issues.find(has);
    return found ? `flag-${severity(line.issues.find(issue => issue.startsWith(found)))}` : "";
  };
  const modelButton = desk.model && !line.part && !locked
    ? `<button class="link-button" type="button" data-model="${index}">Ask local model</button>` : "";
  let part;
  if (line.charge) {
    part = `<span class="hint">Surcharge: ${esc(line.charge.toLowerCase())}</span>`;
  } else if (line.part && line.suggestion && line.suggestion !== line.part) {
    part = `<span class="part-value">${esc(line.part)} <span class="hint">replaced by ${esc(line.suggestion)}</span></span>
      ${locked ? "" : `<span class="cell-actions"><button class="button small confirm" type="button" data-map="${index}" aria-label="Use ${esc(line.suggestion)} for line ${index + 1}">Use ${esc(line.suggestion)}</button></span>`}`;
  } else if (line.part) {
    part = esc(line.part);
  } else if (line.suggestion) {
    part = `<span class="part-value">${esc(line.suggestion)} <span class="hint">suggested</span></span>
      ${locked ? "" : `<span class="cell-actions"><button class="button small confirm" type="button" data-map="${index}" aria-label="Confirm ${esc(line.suggestion)} for line ${index + 1}">Confirm match</button>${modelButton}</span>`}`;
  } else {
    part = `<span class="part-value">Not matched</span>${modelButton ? `<span class="cell-actions">${modelButton}</span>` : ""}`;
  }
  const status = (line.issues.length
    ? line.issues.map((issue, n) => `<span class="flag ${severity(issue)}">${esc(issue)}</span>${roleChip(line.routes?.[n])}`).join("")
    : '<span class="flag ok">Reconciled</span>') + (line.notes || []).map(note => `<span class="note">${esc(note)}</span>`).join("");
  const capped = line.expected && line.expected[2] === "cap";
  const poQty = !line.expected || capped ? "—" : industrial() ? `${line.expected[0]} ${esc(line.expected[2])}` : line.expected[0];
  const poPrice = line.expected ? (capped ? "up to " : "") + amount(line.expected[1]) : "—";
  const varianceValue = Number(line.variance);
  return `
    <tr id="line-${index}" data-index="${index}" class="${index === activeLine ? "selected" : ""}" tabindex="-1">
      <td class="n line-no" data-label="Line">${index + 1}</td>
      <td class="code ${flag("Supplier code missing")}" data-label="Supplier code">${line.code ? esc(line.code) : "Missing"}</td>
      <td class="${flag("Description missing")}" data-label="Description">${line.description ? esc(line.description) : "Missing"}</td>
      <td class="part ${flag("Confirm catalogue match", "Part absent from PO", "Part mapped more than once", "Part not on PO", "Superseded part", "Surcharge not on PO")}" data-label="Catalogue part">${part}</td>
      <td class="n ${flag("Quantity variance", "Quantity unreadable", "Billed above quantity")}" data-label="Qty billed">${line.qty ?? "Unreadable"}</td>
      ${industrial() ? `<td class="${flag("Unit of measure")}" data-label="Unit">${esc(line.uom || "")}</td>` : ""}
      <td class="n ${flag("Unit price variance", "Unit price unreadable", "Unit price above", "Unit price below", "Surcharge above")}" data-label="Unit price billed">${line.unit == null ? "Unreadable" : amount(line.unit)}</td>
      <td class="n" data-label="PO qty">${poQty}</td>
      <td class="n ${flag("PO price above contract")}" data-label="PO price">${poPrice}</td>
      ${industrial() ? `<td class="n" data-label="Received, not yet billed">${line.open_qty ?? "—"}</td>` : ""}
      <td class="n" data-label="Line total">${amount(line.billed)}</td>
      <td class="n ${varianceValue > 0 ? "over" : varianceValue < 0 ? "under" : "zero"}" data-label="Variance">${signedAmount(line.variance)}</td>
      <td class="status" data-label="Status">${status}</td>
      <td class="row-actions">${locked ? "" : `<button class="link-button" type="button" data-edit="${index}" aria-label="Edit line ${index + 1}">Edit</button>`}</td>
    </tr>`;
}

function promptEdit(action, index, modelPart) {
  form.dataset.action = action;
  form.dataset.index = index ?? "";
  const close = '<button class="button secondary" type="button" data-close>Cancel</button>';
  if (action === "edit") {
    const line = invoice.lines[index];
    form.innerHTML = `<h2>Edit line ${index + 1}</h2><p class="dialog-note">Extracted from page ${line.page} of the supplier PDF.</p>
      ${modelPart ? `<p class="dialog-note">The local model suggests <strong>${esc(modelPart)}</strong>. Check it before saving.</p>` : ""}
      <code class="modal-source">${esc(line.source)}</code>
      <label>Supplier code<input name="code" value="${esc(line.code)}" maxlength="100"></label>
      <label>Description<input name="description" value="${esc(line.description)}" maxlength="200"></label>
      <label>Catalogue part<select name="part"><option value="">Unassigned</option>
      ${Object.values(desk.catalogue).map(row => `<option ${(modelPart || line.part) === row.part ? "selected" : ""} value="${esc(row.part)}">${esc(row.part)} (${esc(row.description)})</option>`).join("")}</select></label>
      <div class="input-row"><label>Quantity<input inputmode="numeric" name="qty" value="${esc(line.qty)}"></label>
      ${industrial() ? `<label>Unit<input name="uom" maxlength="6" value="${esc(line.uom)}"></label>` : ""}
      <label>Unit price${invoice.currency ? " (" + esc(invoice.currency) + ")" : ""}<input inputmode="decimal" name="unit" value="${esc(line.unit)}"></label></div>
      <footer>${close}<button class="button primary">Save line</button></footer>`;
  } else if (action === "header") {
    form.innerHTML = `<h2>Edit invoice details</h2><label>Purchase order<select name="po"><option value="">Select a PO</option>
      ${desk.orders.map(po => `<option ${invoice.po === po ? "selected" : ""}>${esc(po)}</option>`).join("")}</select></label>
      <label>Currency<input name="currency" maxlength="3" value="${esc(invoice.currency)}"></label>
      <footer>${close}<button class="button primary">Save details</button></footer>`;
  } else if (action === "request") {
    form.innerHTML = `<h2>Supplier request for ${esc(invoice.number)}</h2>
      <p class="dialog-note">A draft for the buyer to check and send from their own mail. The desk sends nothing.</p>
      <label>Subject<input name="subject" readonly value="${esc(modelPart.subject)}"></label>
      <label>Message<textarea name="body" readonly rows="14">${esc(modelPart.body)}</textarea></label>
      <footer>${close}<button class="button primary">Copy text</button></footer>`;
  } else if (action === "approve") {
    form.innerHTML = `<h2>Approve ${esc(invoice.number)}</h2><p class="dialog-note">Count the item rows on the
      <a href="/api/source/${invoice.digest}" target="_blank" rel="noopener">original PDF</a>
      across every page.</p>
      <label>Number of item rows on the PDF<input name="verified_count" inputmode="numeric" pattern="[0-9]+" required></label>
      <footer>${close}<button class="button primary">Approve and record posting</button></footer>`;
  } else {
    form.innerHTML = `<h2>Hold ${esc(invoice.number)}</h2><label>Hold reason<textarea name="note" required maxlength="500" placeholder="Requested supplier credit for price variance"></textarea></label>
      <footer>${close}<button class="button primary">Place on hold</button></footer>`;
  }
  dialog.showModal();
}

function outcome() {
  if (!industrial() || !invoice) return "Invoice loaded for review.";
  if (invoice.status === "Approved") return "Clean three-way match: approved automatically.";
  if (invoice.status === "Waiting for goods receipt") return "Waiting for the goods receipt.";
  return `Loaded for review. Waiting on: ${invoice.waiting_on.join(", ") || "AP clerk"}.`;
}

async function change(payload, message) {
  await request("/api/invoices/" + activeId, {...payload, digest: invoice.digest});
  await refresh(activeId);
  if (dialog.open) dialog.close();
  notify(message);
}

function selectLine(index, button) {
  activeLine = index;
  render();
  if (button.classList.contains("evidence-row")) {
    document.querySelector(`.evidence-row[data-line="${index}"]`).focus({preventScroll: true});
  } else {
    const row = document.querySelector(`#line-${index}`);
    row.scrollIntoView({block: "nearest"});
    row.focus({preventScroll: true});
  }
}

document.addEventListener("click", async event => {
  if (!sampleList.hidden && !event.target.closest("#samples-menu")) setMenu(false);
  const button = event.target.closest("button");
  const row = event.target.closest(".line-table tbody tr");
  if (!button && !event.target.closest("a") && row && Number(row.dataset.index) !== activeLine) {
    // Selecting a line highlights its extracted row in the source panel.
    activeLine = Number(row.dataset.index);
    render();
  }
  if (!button) return;
  const {dataset, id} = button;
  try {
    if (id === "upload" || "upload" in dataset) document.querySelector("#file").click();
    if (id === "samples-toggle") setMenu(sampleList.hidden, event.detail === 0);
    if (id === "queue-toggle") {
      setQueue(!sidebar.classList.contains("reveal"));
      if (sidebar.classList.contains("reveal")) document.querySelector("#queue button")?.focus();
    }
    if (dataset.invoice) {
      activeLine = 0;
      setQueue(false);
      await refresh(Number(dataset.invoice));
    }
    if (dataset.sample) {
      setMenu(false);
      const result = await request("/api/samples", {name: dataset.sample});
      activeLine = 0;
      await refresh(result.id ?? activeId);
      notify(result.export ? (result.id ? "Goods receipt export loaded; a waiting invoice was matched." : "Goods receipt export loaded.")
        : result.duplicate ? "Opened the existing invoice." : outcome());
    }
    if (dataset.line !== undefined) selectLine(Number(dataset.line), button);
    if (dataset.edit !== undefined) promptEdit("edit", Number(dataset.edit));
    if (dataset.model !== undefined) {
      const id = activeId, digest = invoice.digest, index = Number(dataset.model);
      button.disabled = true;
      button.textContent = "Checking catalogue…";
      try {
        const result = await request(`/api/invoices/${id}/suggest`, {index, digest});
        if (id === activeId && digest === invoice.digest) {
          if (result.part) promptEdit("edit", index, result.part);
          else notify("The model found no catalogue match.");
        }
      } finally {
        button.disabled = false;
        button.textContent = "Ask local model";
      }
    }
    if (dataset.map !== undefined) {
      const index = Number(dataset.map), line = invoice.lines[index];
      await change({action: "edit", index, code: line.code, part: line.suggestion, qty: line.qty, unit: line.unit,
        ...(industrial() ? {uom: line.uom || ""} : {})}, industrial() ? "Match confirmed and saved as a rule." : "Catalogue match confirmed.");
    }
    if (["header", "hold"].includes(dataset.action)) promptEdit(dataset.action);
    if (dataset.action === "resume") await change({action: "resume"}, "Review resumed.");
    if (dataset.action === "request") {
      const {draft} = await request(`/api/invoices/${activeId}/supplier-request`);
      if (draft) promptEdit("request", null, draft);
      else notify("None of the open issues is for the supplier.");
    }
    if (dataset.action === "approve") {
      if (desk.demo || invoice.verified) await change({action: "approve"}, "Approved. Accounting CSV is ready.");
      else promptEdit("approve");
    }
    if ("close" in dataset) dialog.close();
  } catch (error) { notify(error.message, true); }
});

document.addEventListener("keydown", event => {
  if (event.key !== "Escape" || sampleList.hidden) return;
  setMenu(false);
  samplesToggle.focus();
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  if (form.dataset.action === "request") {
    try {
      await navigator.clipboard.writeText(`${data.subject}\n\n${data.body}`);
      notify("Copied. Nothing was sent.");
    } catch { notify("Select the text and copy it by hand.", true); return; }
    dialog.close();
    return;
  }
  try {
    await change({...data, action: form.dataset.action, index: Number(form.dataset.index)},
      {hold: "Invoice placed on hold.", approve: "Approved. Accounting CSV is ready."}[form.dataset.action]
      || "Review changes saved.");
  } catch (error) { notify(error.message, true); }
});

document.querySelector("#file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 5 * 1024 * 1024) throw new Error("Choose a PDF file up to 5 MB.");
    const reader = new FileReader();
    const content = await new Promise((resolve, reject) => {
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(new Error("File could not be opened."));
      reader.readAsDataURL(file);
    });
    const result = await request("/api/upload", {filename: file.name, content});
    activeLine = 0;
    await refresh(result.id);
    notify(result.duplicate ? "Opened the existing invoice." : outcome());
  } catch (error) { notify(error.message, true); }
  finally { event.target.value = ""; }
});

refresh().catch(error => {
  main.textContent = error.message;
  main.setAttribute("aria-busy", "false");
});
