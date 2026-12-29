const $ = selector => document.querySelector(selector);
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[character]));

const agents = [
  ["material", "素材合规"],
  ["copy", "文案违禁词"],
  ["category", "类目属性"],
  ["verifier", "独立复核"]
];
const eventLabels = {
  start: "创建审核",
  input_prepared: "素材采集",
  verification_input_prepared: "独立扫描",
  input_changed: "资料变化",
  dispatch: "委托派发",
  agent_result: "Agent 结论",
  skipped: "跳过执行",
  draft_generated: "生成初审稿",
  verification_compared: "比对复核",
  input_error: "采集异常",
  agent_error: "执行异常",
  final: "最终建议",
  human_review: "人工终审"
};

let cases = [];
let selected = null;
let busy = false;
let records = [];
let config = { categories: {} };
let ruleVersions = [];
let reviewMode = "products";
let filter = "all";
let queueFilter = "all";
let queueQuery = "";
let uploads = [];
let currentRecord = null;
let caseRun = null;
let humanTarget = null;
let resubmitFrom = null;
let selectionVersion = 0;
let toastTimer;

async function api(path, payload) {
  const options = payload === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
  };
  const response = await fetch(path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error || `请求失败 (${response.status})`);
  }
  return response.json();
}

function money(price) {
  return price === null || price === undefined || price === "" ? "¥ —" : `¥ ${Number(price).toFixed(2)}`;
}

function setError(selector, message = "") {
  const element = $(selector);
  element.textContent = message;
  element.hidden = !message;
}

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 4000);
}

const HUMAN_STATUS = { "通过": "人工通过", "驳回": "人工驳回", "要求修改": "待商家修改" };

// 与后端 ProductStore.status 保持一致：登记终审后以人工决定为准。
function humanStatus(report, human) {
  return human ? HUMAN_STATUS[human.decision] : report.status;
}

function statusTone(status) {
  if (status === "人工通过") return "pass";
  if (["人工驳回", "审核已拦截"].includes(status)) return "red";
  return "amber";
}

function updateStats() {
  const approved = records.filter(record => record.status === "人工通过").length;
  const pending = records.filter(record => !record.human_review && record.status === "待人工终审").length;
  const risk = records.filter(record => ["审核已拦截", "待复核", "待商家修改"].includes(record.status)).length;
  for (const [selector, value] of Object.entries({
    "#statTotal": records.length, "#statPending": pending, "#statRisk": risk, "#statApproved": approved,
    "#productCount": records.length, "#approvedCount": approved, "#pendingCount": records.length - approved,
    "#queueBadge": pending
  })) $(selector).textContent = value;
  $("#queueBadge").hidden = !pending;
}

async function refreshRecords() {
  records = await api("/api/products");
  updateStats();
  renderCaseList();
  renderCatalog();
}

function upsertRecord(record) {
  records = [record, ...records.filter(item => item.id !== record.id)]
    .sort((a, b) => b.submitted_at.localeCompare(a.submitted_at));
  updateStats();
  renderCatalog();
}


function agentName(id) {
  return agents.find(([agent]) => agent === id)?.[1] || id;
}

function queueMatches(record) {
  const product = record.product;
  const haystack = `${product.title} ${product.category} ${record.report.run_id}`.toLowerCase();
  if (queueQuery && !haystack.includes(queueQuery)) return false;
  if (queueFilter === "pending") return record.status === "待人工终审";
  if (queueFilter === "risk") return ["审核已拦截", "待复核", "待商家修改", "人工驳回"].includes(record.status);
  if (queueFilter === "done") return record.status === "人工通过";
  return true;
}

function renderCaseList() {
  const items = reviewMode === "cases" ? cases : records.filter(queueMatches);
  $("#queueFilters").hidden = reviewMode === "cases";
  $("#caseList").innerHTML = items.length ? items.map(item => {
    const active = item.id === selected?.id;
    const name = reviewMode === "cases" ? item.title : item.product.title;
    return `<button class="case ${active ? "active" : ""}" data-case="${escapeHtml(item.id)}"
       aria-pressed="${active}" ${busy ? "disabled" : ""}>
       <span title="${escapeHtml(name)}">${escapeHtml(name)}</span>
       ${reviewMode === "products" ? `<small>${escapeHtml(item.status)}</small>` : ""}</button>`;
  }).join("") : `<p class="empty">${reviewMode === "cases" ? "暂无教学样例" : "没有符合筛选条件的审核记录。"}</p>`;
}

function layoutBoxes(frame) {
  const image = frame.querySelector("img");
  const apply = () => {
    const width = image.naturalWidth;
    const height = image.naturalHeight;
    if (!width || !height) return;
    frame.querySelectorAll(".bbox").forEach(box => {
      const [x1, y1, x2, y2] = box.dataset.bbox.split(",").map(Number);
      box.style.left = `${(x1 / width) * 100}%`;
      box.style.top = `${(y1 / height) * 100}%`;
      box.style.width = `${((x2 - x1) / width) * 100}%`;
      box.style.height = `${((y2 - y1) / height) * 100}%`;
      box.hidden = false;
    });
  };
  if (image.complete && image.naturalWidth) apply();
  else image.addEventListener("load", apply, { once: true });
}

function renderProduct(findings = []) {
  const product = selected.product;
  $("#reviewProductTitle").textContent = product.title;
  $("#caseDescription").textContent = selected.description || `提交编号 ${selected.id.slice(0, 8)} · ${product.category}`;
  const attributes = Object.entries(product.attributes || {})
    .map(([key, value]) => key + "：" + value)
    .join(" · ");
  const fields = [
    ["商品编号", product.product_id],
    ["标题", product.title],
    ["详情", product.description],
    ["类目", product.category],
    ["价格", money(product.price)],
    ["属性", attributes || "未提供"]
  ];
  const fieldRows = fields.map(([key, value]) => `
    <div class="field"><dt>${escapeHtml(key)}</dt><dd>${escapeHtml(value)}</dd></div>
  `).join("");
  const boxesByImage = new Map();
  findings.forEach((finding, index) => {
    if (!finding.image_id || !Array.isArray(finding.bbox)) return;
    if (!boxesByImage.has(finding.image_id)) boxesByImage.set(finding.image_id, []);
    boxesByImage.get(finding.image_id).push({ ...finding, index });
  });
  const photos = product.images.map(image => {
    const boxes = boxesByImage.get(image.image_id) || [];
    const preview = image.url
      ? `<div class="photo-frame"><img src="${escapeHtml(image.url)}" alt="${escapeHtml(image.image_id)}">${boxes.map(box => `
          <span class="bbox" data-finding="${box.index}" data-bbox="${escapeHtml(box.bbox.join(","))}"
            title="${escapeHtml(box.rule_id)} · ${escapeHtml(box.matched)}" hidden></span>`).join("")}</div>`
      : `<div class="none">${escapeHtml(image.ocr_text || "暂无可显示图片")}</div>`;
    return `
      <div class="photo">
        ${preview}
        <div class="caption">${escapeHtml(image.image_id || "素材")}${boxes.length ? ` · ${boxes.length} 处风险` : ""}</div>
      </div>`;
  }).join("");
  $("#product").innerHTML = `<dl class="fields">${fieldRows}</dl><div class="images">${photos}</div>`;
  $("#product").querySelectorAll(".photo-frame").forEach(layoutBoxes);
}

function stageTone(decision) {
  switch (decision) {
    case "通过":
      return "pass";
    case "驳回":
      return "red";
    case "修改":
    case "待复核":
    case "执行异常":
      return "amber";
    default:
      return "gray";
  }
}

function renderStages(results = [], events = []) {
  $("#stageCount").textContent = results.length + " / 4 已执行";
  $("#stages").innerHTML = agents.map(([id, name], index) => {
    const result = results.find(item => item.agent === id);
    const skipped = events.find(event => event.event === "skipped" && event.agent === id);
    const error = events.find(event => event.event === "agent_error" && event.agent === id);
    let decision = "等待执行";
    let detail = "等待审核系统派发";

    if (result) {
      decision = result.decision;
      detail = result.reason;
    } else if (skipped) {
      decision = "已跳过";
      detail = "前置门禁或流程降级，未执行";
    } else if (error) {
      decision = "执行异常";
      detail = "请在审计日志中查看原因";
    }
    return `
      <div class="stage" data-tone="${stageTone(decision)}">
        <div class="stage-num">Agent ${index + 1}</div>
        <h3>${name}</h3>
        <strong>${escapeHtml(decision)}</strong>
        <p>${escapeHtml(detail)}</p>
      </div>`;
  }).join("");
}

function clearResult() {
  $("#decision").dataset.tone = "gray";
  $("#decisionLabel").textContent = "审核建议";
  $("#recommendation").textContent = "等待运行";
  $("#reason").textContent = "点击运行审核，查看当前样例的实际结果。";
  $("#meta").innerHTML = "规则版本 —<br>运行编号 —";
  renderStages();
  $("#findings").innerHTML = '<p class="empty">等待审核结果</p>';
  $("#findingCount").textContent = "—";
  $("#logs").innerHTML = '<p class="empty">运行后可查看完整审计轨迹。</p>';
  $("#raw").textContent = "暂无运行数据";
  $("#historyPanel").hidden = true;
  renderProduct();
}

function renderDecision(data) {
  const report = data.report;
  let tone = "amber";
  if (report.recommendation === "建议通过") tone = "pass";
  if (report.recommendation === "建议驳回") tone = "red";

  const final = data.human_review;
  $("#decision").dataset.tone = final ? statusTone(data.status) : tone;
  $("#decisionLabel").textContent = final ? "人工终审结果" : "审核建议";
  $("#recommendation").textContent = final ? data.status : (report.recommendation || report.status);
  $("#reason").textContent = final ? `${final.reviewer} · ${final.reason}` : report.reason;
  const evaluation = data.evaluation
    ? `<br>评估 ${data.evaluation.passed ? "符合预期" : "待检查"}`
    : "";
  const digest = report.rule_digest ? `<br>规则指纹 <span class="mono" title="${escapeHtml(report.rule_digest)}">${escapeHtml(report.rule_digest.slice(0, 12))}…</span>` : "";
  $("#meta").innerHTML = `
    <strong>预审：${escapeHtml(final ? (report.recommendation || report.status) : report.status)}</strong><br>
    规则版本 <span class="mono">${escapeHtml(report.rule_version || "—")}</span>${digest}<br>
    耗时 <span class="mono">${(data.elapsed_ms / 1000).toFixed(2)} s</span><br>
    <span title="${escapeHtml(report.run_id)}" class="mono">${escapeHtml(report.run_id.slice(0, 8))}…</span>
    ${evaluation}`;
}

function collectFindings(results = []) {
  return results.flatMap(result =>
    result.findings.map(finding => ({ ...finding, agent: result.agent }))
  );
}

function renderFindings(results) {
  const findings = collectFindings(results);
  $("#findingCount").textContent = findings.length + " 条证据";
  if (!findings.length) {
    $("#findings").innerHTML = '<p class="empty">当前结果没有已确认的风险命中。</p>';
    return;
  }
  $("#findings").innerHTML = findings.map((finding, index) => {
    const imageLabel = finding.image_id ? " · " + escapeHtml(finding.image_id) : "";
    const coordinates = finding.bbox ? " · 像素框 [" + escapeHtml(finding.bbox.join(", ")) + "]" : "";
    const located = finding.image_id && Array.isArray(finding.bbox);
    return `
      <div class="hit" data-finding="${index}" ${located ? 'tabindex="0" role="button"' : ""}>
        <div class="hit-top">
          <strong>${escapeHtml(finding.matched)}</strong>
          <span class="badge">${escapeHtml(finding.rule_id)}</span>
        </div>
        <p>${escapeHtml(finding.message)}</p>
        <div class="hit-location mono">${escapeHtml(finding.location)}${imageLabel}</div>
        <p>${escapeHtml(agentName(finding.agent))}${coordinates}</p>
      </div>`;
  }).join("");
}

function describeEvent(event) {
  switch (event.event) {
    case "start":
      return "规则版本 " + (event.rule_version || "未加载");
    case "input_prepared":
    case "verification_input_prepared":
      return (event.images || []).map(image => {
        const issues = (image.scan_errors || []).map(code => code === "OCR_LOW_CONFIDENCE" ? "OCR 置信度不足" : code);
        return `${image.image_id} ${image.scan_status}${issues.length ? `（${issues.join("、")}）` : ""}`;
      }).join("、");
    case "dispatch":
      return agentName(event.agent) + " · " + event.goal;
    case "agent_result":
      return event.result.decision + " · " + event.result.reason;
    case "skipped":
      return agentName(event.agent) + " · " + event.reason;
    case "draft_generated":
      return "初审内容已封存，独立复核开始";
    case "verification_compared":
      return event.consistent ? "初审与独立复核一致" : "风险证据存在差异，转人工终审";
    case "final":
      return event.report.status + " · " + (event.report.recommendation || "等待人工判断");
    case "human_review":
      return `${event.reviewer} · ${event.decision} · ${event.reason}`;
    default:
      return event.reason || event.detail || event.error_type || "";
  }
}

function renderLogs(events) {
  $("#logs").innerHTML = events.map(event => `
    <div class="log-row">
      <span class="event">${escapeHtml(eventLabels[event.event] || event.event)}</span>
      <span class="message">${escapeHtml(describeEvent(event))}</span>
    </div>`).join("");
}

function showResult(data) {
  renderDecision(data);
  renderStages(data.report.results, data.events);
  renderFindings(data.report.results);
  renderLogs(data.events);
  renderProduct(collectFindings(data.report.results));
  $("#raw").textContent = JSON.stringify(data.report, null, 2);
}

function showReviewDetail(visible) {
  $("#reviewEmpty").hidden = visible;
  $("#reviewDetail").hidden = !visible;
}

function renderHistory(record) {
  const history = record?.history || [];
  $("#historyPanel").hidden = history.length < 2;
  if (history.length < 2) return;
  $("#historyCount").textContent = history.length + " 次提交";
  $("#history").innerHTML = history.map((item, index) => `
    <div class="history-row ${index === 0 ? "current" : ""}">
      <span class="mono">${escapeHtml(item.run_id.slice(0, 8))}…</span>
      <span>${escapeHtml(item.status)}</span>
      <span class="mono">${escapeHtml(new Date(item.submitted_at).toLocaleString("zh-CN"))}</span>
      ${index === 0 ? "<strong>当前</strong>" : `<a href="#review/${escapeHtml(item.id)}">查看</a>`}
    </div>`).join("");
}

function renderHuman(target) {
  humanTarget = target;
  $("#humanPanel").hidden = !target;
  if (!target) return;
  $("#humanResult").hidden = !target.human_review;
  $("#humanForm").hidden = Boolean(target.human_review);
  $("#humanForm").reset();
  setError("#humanError");
  $("#humanDecision").querySelector('option[value="通过"]').disabled = target.report.status !== "待人工终审";
  if (target.human_review) {
    const human = target.human_review;
    $("#humanResult").innerHTML = `<span class="status-label" data-tone="${statusTone(target.status)}">${escapeHtml(target.status)}</span>
      <p style="margin-top:10px"><strong>${escapeHtml(human.reviewer)}</strong> · ${escapeHtml(human.decision)}</p>
      <p>${escapeHtml(human.reason)}</p>`;
  }
}

function showRecord(record) {
  currentRecord = record;
  selected = record;
  caseRun = null;
  reviewMode = "products";
  renderMode();
  showReviewDetail(true);
  $("#run").hidden = true;
  $("#resubmit").hidden = false;
  showResult(record);
  renderHistory(record);
  renderHuman({
    url: `/api/products/${record.id}/human-review`,
    report: record.report, human_review: record.human_review, status: record.status,
  });
}

function renderMode() {
  document.querySelectorAll("[data-mode]").forEach(button => {
    button.classList.toggle("active", button.dataset.mode === reviewMode);
    button.setAttribute("aria-pressed", String(button.dataset.mode === reviewMode));
  });
  renderCaseList();
}

function switchMode(mode) {
  if (busy) return;
  selectionVersion++;
  reviewMode = mode;
  selected = null;
  currentRecord = null;
  showReviewDetail(false);
  renderMode();
  if (mode === "cases" && cases.length) selectCase(cases[0].id);
}

function selectCase(identifier) {
  const item = cases.find(candidate => candidate.id === identifier);
  if (!item) return;
  selected = item;
  currentRecord = null;
  caseRun = null;
  renderMode();
  showReviewDetail(true);
  $("#run").hidden = false;
  $("#run").disabled = false;
  $("#resubmit").hidden = true;
  renderHuman(null);
  clearResult();
}

async function selectRecord(identifier) {
  const version = ++selectionVersion;
  try {
    const record = await api(`/api/products/${identifier}`);
    if (version === selectionVersion) showRecord(record);
  } catch (error) {
    if (version === selectionVersion) toast(error.message);
  }
}

async function run() {
  if (busy || !selected || reviewMode !== "cases") return;
  busy = true;
  $("#run").disabled = true;
  $("#run").textContent = "审核中…";
  renderCaseList();
  clearResult();
  renderHuman(null);
  $("#recommendation").textContent = "正在执行审核";
  $("#reason").textContent = "正在运行图片检测与 Agent 调度，请稍候。";
  try {
    const data = await api("/api/run", { case: selected.id });
    caseRun = { ...data, status: data.report.status };
    showResult(caseRun);
    renderHuman({
      url: `/api/runs/${data.report.run_id}/human-review`,
      report: data.report, human_review: null, status: caseRun.status,
    });
  } catch (error) {
    $("#decision").dataset.tone = "red";
    $("#recommendation").textContent = "运行失败";
    $("#reason").textContent = error.message;
  } finally {
    busy = false;
    $("#run").disabled = false;
    $("#run").textContent = "运行审核";
    renderCaseList();
    // 样例运行只写审计日志，不改动提交记录；刷新列表与统计即可，不能按残留路由切回提交记录。
    refreshRecords().catch(() => {});
  }
}

$("#caseList").addEventListener("click", event => {
  const button = event.target.closest("[data-case]");
  if (!button || busy) return;
  if (reviewMode === "cases") selectCase(button.dataset.case);
  else {
    const target = `#review/${button.dataset.case}`;
    if (location.hash === target) selectRecord(button.dataset.case);
    else location.hash = target;
  }
});
$("#run").addEventListener("click", run);
$("#tryCases").addEventListener("click", () => switchMode("cases"));
document.querySelectorAll("[data-mode]").forEach(button => button.addEventListener("click", () => switchMode(button.dataset.mode)));

$("#queueSearch").addEventListener("input", event => {
  queueQuery = event.target.value.trim().toLowerCase();
  renderCaseList();
});
document.querySelectorAll("[data-queue-filter]").forEach(button => button.addEventListener("click", () => {
  queueFilter = button.dataset.queueFilter;
  document.querySelectorAll("[data-queue-filter]").forEach(item => {
    item.classList.toggle("active", item === button);
    item.setAttribute("aria-pressed", String(item === button));
  });
  renderCaseList();
}));

function highlightFinding(index) {
  document.querySelectorAll("#product .bbox").forEach(box => box.classList.toggle("active", box.dataset.finding === String(index)));
  document.querySelectorAll("#findings .hit").forEach(hit => hit.classList.toggle("active", hit.dataset.finding === String(index)));
  const box = $(`#product .bbox[data-finding="${index}"]`);
  if (box) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

$("#findings").addEventListener("click", event => {
  const hit = event.target.closest("[data-finding]");
  if (hit) highlightFinding(hit.dataset.finding);
});
$("#findings").addEventListener("keydown", event => {
  const hit = event.target.closest("[data-finding]");
  if (hit && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    highlightFinding(hit.dataset.finding);
  }
});
$("#product").addEventListener("click", event => {
  const box = event.target.closest(".bbox");
  if (box) highlightFinding(box.dataset.finding);
});

$("#humanForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (!humanTarget) return;
  const target = humanTarget;
  const button = $("#humanButton");
  button.disabled = true;
  setError("#humanError");
  try {
    const result = await api(target.url, {
      reviewer: $("#reviewer").value, decision: $("#humanDecision").value, reason: $("#humanReason").value
    });
    if (target.url.startsWith("/api/products/")) {
      upsertRecord(result);
      if (currentRecord?.id === result.id) showRecord(result);
    } else {
      caseRun = {
        ...caseRun, report: result.report, events: result.events,
        human_review: result.human_review,
        status: humanStatus(result.report, result.human_review),
      };
      showResult(caseRun);
      renderHuman({ ...target, human_review: result.human_review, status: caseRun.status });
    }
    toast("人工终审决定已登记");
  } catch (error) {
    setError("#humanError", error.message);
  } finally {
    button.disabled = false;
  }
});

function updatePreview() {
  const category = $("#category").value;
  $("#previewTitle").textContent = $("#title").value || "商品标题";
  $("#previewCategory").textContent = category || "未选类目";
  $("#previewPrice").textContent = money($("#price").value);
  $("#previewDescription").textContent = $("#description").value || "商品详情将在此显示。";
  $("#descriptionCount").textContent = `${$("#description").value.length} / 3000`;
  const image = uploads[0];
  $("#previewImage").innerHTML = image ? `<img src="${escapeHtml(image.url)}" alt="商品主图预览">` : '<span>待上传主图</span>';
}

function renderAttributes(values = {}) {
  const category = config.categories[$("#category").value];
  $("#attributeFields").innerHTML = category ? category.required_attributes.map(name => `
    <div><label>${escapeHtml(name)} <span class="required">*</span><input data-attribute="${escapeHtml(name)}" maxlength="300" value="${escapeHtml(values[name] || "")}" placeholder="填写${escapeHtml(name)}"></label></div>`
  ).join("") : '<p class="empty">选择商品类目后会出现对应的属性输入项。</p>';
}

function renderUploads() {
  $("#uploads").innerHTML = uploads.map((item, index) => `
    <div class="upload-item"><img src="${escapeHtml(item.url)}" alt="${index === 0 ? "主图" : "详情图"}">
    <button type="button" class="remove-image" data-remove="${index}" aria-label="移除图片 ${index + 1}">×</button>
    <small>${index === 0 ? "主图" : `详情图 ${index}`}</small></div>`).join("");
  updatePreview();
}

function addFiles(files) {
  if ($("#submitButton").disabled) return;
  const errors = [];
  for (const file of files) {
    if (uploads.length >= 5) { errors.push("最多上传 5 张图片"); break; }
    if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 5 * 1024 * 1024 || !file.size) {
      errors.push(`${file.name}：请选择 5 MB 以内的 PNG、JPG 或 WebP 图片`);
      continue;
    }
    uploads.push({ file, url: URL.createObjectURL(file) });
  }
  setError("#imageError", errors.join("；"));
  renderUploads();
}

function resetUploads() {
  uploads.forEach(item => URL.revokeObjectURL(item.url));
  uploads = [];
  renderUploads();
}

$("#images").addEventListener("change", event => {
  addFiles(event.target.files);
  event.target.value = "";
});
$("#uploads").addEventListener("click", event => {
  const button = event.target.closest("[data-remove]");
  if (!button || $("#submitButton").disabled) return;
  const [removed] = uploads.splice(Number(button.dataset.remove), 1);
  URL.revokeObjectURL(removed.url);
  setError("#imageError");
  renderUploads();
});
for (const eventName of ["dragover", "dragleave", "drop"]) {
  $("#dropZone").addEventListener(eventName, event => {
    event.preventDefault();
    $("#dropZone").classList.toggle("dragging", eventName === "dragover");
    if (eventName === "drop") addFiles(event.dataTransfer.files);
  });
}
$("#category").addEventListener("change", () => { renderAttributes(); updatePreview(); });
$("#submitForm").addEventListener("input", updatePreview);

async function fillSample() {
  try {
    const response = await fetch("materials/product-cup.jpg");
    if (!response.ok) throw new Error("示例图片不可读取");
    const blob = await response.blob();
    $("#title").value = "简约陶瓷茶杯";
    $("#category").value = "家居";
    $("#price").value = "39.90";
    $("#description").value = "日常家用陶瓷茶杯，圆润杯身，容量约 350 mL。适合茶、咖啡及日常饮水。";
    renderAttributes({ "材质": "陶瓷", "尺寸": "350 mL / 10 cm" });
    resetUploads();
    addFiles([new File([blob], "product-cup.jpg", { type: "image/jpeg" })]);
    setError("#submitError");
    toast("示例商品已载入，可编辑后提交");
  } catch (error) { setError("#submitError", error.message); }
}
$("#fillSample").addEventListener("click", fillSample);
$("#fillSampleAside").addEventListener("click", fillSample);

function encodeFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(new Error("无法读取图片"));
    reader.readAsDataURL(file);
  });
}

function setResubmit(record) {
  resubmitFrom = record ? record.id : null;
  $("#resubmitBanner").hidden = !record;
  if (record) {
    $("#resubmitText").textContent = `基于「${record.product.title}」整改后重新提交，未重新上传的图片将沿用原记录。`;
  }
  $("#submitButton").textContent = record ? "整改重提并重新审核" : "提交并开始审核";
  $("#headerSubmit").textContent = record ? "整改重提" : "提交审核";
}

function startResubmit() {
  if (!currentRecord) return;
  const product = currentRecord.product;
  $("#title").value = product.title;
  $("#description").value = product.description;
  $("#price").value = product.price ?? "";
  const select = $("#category");
  if (![...select.options].some(option => option.value === product.category)) {
    select.insertAdjacentHTML("beforeend", `<option value="${escapeHtml(product.category)}">${escapeHtml(product.category)}</option>`);
  }
  select.value = product.category;
  renderAttributes(product.attributes || {});
  resetUploads();
  setError("#submitError");
  setError("#imageError");
  setResubmit(currentRecord);
  updatePreview();
  location.hash = "submit";
  toast("已载入原商品资料，修改后提交即可重提");
}

$("#resubmit").addEventListener("click", startResubmit);
$("#cancelResubmit").addEventListener("click", () => {
  setResubmit(null);
  $("#submitForm").reset();
  renderAttributes();
  resetUploads();
});

$("#submitForm").addEventListener("submit", async event => {
  event.preventDefault();
  setError("#submitError");
  if (!uploads.length && !resubmitFrom) { setError("#imageError", "请至少上传一张商品图片"); return; }
  const button = $("#submitButton");
  if (button.disabled) return;
  button.disabled = true;
  button.textContent = "正在审核，请稍候…";
  $("#headerSubmit").textContent = "正在审核…";
  const fields = [...$("#submitForm").elements].filter(element => element !== button);
  fields.forEach(element => { element.disabled = true; });
  $("#fillSample").disabled = true;
  $("#fillSampleAside").disabled = true;
  try {
    const attributes = Object.fromEntries([...document.querySelectorAll("[data-attribute]")].map(input => [input.dataset.attribute, input.value.trim()]));
    const payload = {
      title: $("#title").value, description: $("#description").value, category: $("#category").value,
      price: Number($("#price").value), attributes
    };
    if (uploads.length) payload.images = await Promise.all(uploads.map(item => encodeFile(item.file)));
    const result = await api(resubmitFrom ? `/api/products/${resubmitFrom}/resubmit` : "/api/products", payload);
    upsertRecord(result);
    $("#submitForm").reset();
    renderAttributes();
    resetUploads();
    setResubmit(null);
    toast(resubmitFrom ? "整改重提已完成，生成新的审核记录" : "商品已提交，智能审核完成");
    location.hash = `review/${result.id}`;
  } catch (error) { setError("#submitError", error.message); }
  finally {
    fields.forEach(element => { element.disabled = false; });
    button.disabled = false;
    button.textContent = "提交并开始审核";
    $("#headerSubmit").textContent = "提交审核";
    $("#fillSample").disabled = false;
    $("#fillSampleAside").disabled = false;
  }
});

function renderCatalog() {
  const query = $("#searchProducts").value.trim().toLowerCase();
  const matches = records.filter(record => {
    const product = record.product;
    return (filter === "all" || (filter === "approved" && record.status === "人工通过") ||
      (filter === "pending" && record.status !== "人工通过")) &&
      `${product.title} ${product.category}`.toLowerCase().includes(query);
  });
  $("#catalogEmpty").hidden = records.length > 0 || query !== "" || filter !== "all";
  $("#catalog").innerHTML = matches.map(record => {
    const item = record.product;
    return `<article class="product-card"><img class="catalog-photo" src="${escapeHtml(item.images[0].url)}" alt="${escapeHtml(item.title)}">
      <div class="product-body"><div class="product-top"><span class="category-label">${escapeHtml(item.category)}</span><span class="status-label" data-tone="${statusTone(record.status)}">${escapeHtml(record.status)}</span></div>
      <h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description)}</p><div class="product-price">${escapeHtml(money(item.price))}</div>
      <div class="product-actions"><button class="button secondary" data-preview="${record.id}">商品详情</button><a class="button secondary" href="#review/${record.id}">审核记录</a></div></div></article>`;
  }).join("") || (($("#catalogEmpty").hidden) ? '<p class="empty">没有符合筛选条件的商品。</p>' : "");
}

document.querySelectorAll("[data-filter]").forEach(button => button.addEventListener("click", () => {
  filter = button.dataset.filter;
  document.querySelectorAll("[data-filter]").forEach(item => {
    item.classList.toggle("active", item === button);
    item.setAttribute("aria-pressed", String(item === button));
  });
  renderCatalog();
}));
$("#searchProducts").addEventListener("input", renderCatalog);
$("#catalog").addEventListener("click", event => {
  const button = event.target.closest("[data-preview]");
  if (!button) return;
  const record = records.find(item => item.id === button.dataset.preview);
  if (!record) return;
  const product = record.product;
  const attributes = Object.entries(product.attributes).map(([key, value]) => `<div class="field"><dt>${escapeHtml(key)}</dt><dd>${escapeHtml(value)}</dd></div>`).join("");
  $("#dialogBody").innerHTML = `<div class="dialog-product"><div><img id="dialogImage" src="${escapeHtml(product.images[0].url)}" alt="商品主图"><div class="dialog-thumbnails">${product.images.map((image, index) => `<button data-image="${escapeHtml(image.url)}" aria-label="查看图片 ${index + 1}"><img src="${escapeHtml(image.url)}" alt="图片 ${index + 1}"></button>`).join("")}</div></div>
    <div><span class="status-label" data-tone="${statusTone(record.status)}">${escapeHtml(record.status)}</span><h3>${escapeHtml(product.title)}</h3><div class="product-price">${escapeHtml(money(product.price))}</div><p>${escapeHtml(product.description)}</p><dl class="fields"><div class="field"><dt>类目</dt><dd>${escapeHtml(product.category)}</dd></div>${attributes}</dl>
    <p>${record.status === "人工通过" ? "已登记人工通过，当前为本地商品展示预览。" : "当前商品仍在审核流程中，可在审核记录中查看状态。"}</p><a class="button primary" href="#review/${record.id}">查看审核记录</a></div></div>`;
  $("#productDialog").showModal();
});
$("#dialogBody").addEventListener("click", event => {
  const button = event.target.closest("[data-image]");
  if (button) $("#dialogImage").src = button.dataset.image;
  if (event.target.closest("a")) $("#productDialog").close();
});
$("#closeDialog").addEventListener("click", () => $("#productDialog").close());

function route() {
  const [requested, identifier] = location.hash.slice(1).split("/");
  const page = ["submit", "products", "review"].includes(requested) ? requested : "submit";
  document.querySelectorAll(".page").forEach(element => { element.hidden = element.id !== `page-${page}`; });
  document.querySelectorAll("[data-page]").forEach(link => {
    if (link.dataset.page === page) {
      link.setAttribute("aria-current", "page");
      $("#breadcrumb").textContent = { submit: "提交商品审核", products: "商品展示", review: "审核工作台" }[page];
    } else link.removeAttribute("aria-current");
  });
  if (page === "review" && identifier) {
    if (busy) { toast("教学样例正在运行，结束后将显示提交记录"); return; }
    selectRecord(identifier);
  } else if (page === "review" && !busy) {
    switchMode("products");
  }
  if (page === "products") renderCatalog();
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

async function initialize() {
  route();
  try {
    [cases, config, ruleVersions] = await Promise.all([api("/api/cases"), api("/api/config"), api("/api/rules")]);
    $("#category").insertAdjacentHTML("beforeend", Object.keys(config.categories).map(name => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join(""));
    $("#ruleVersions").innerHTML = "可用规则版本：" + ruleVersions.map(item =>
      `<span class="mono${item.active ? " active" : ""}" title="${escapeHtml(item.digest)}">${escapeHtml(item.version)}（${escapeHtml(item.file)}）${item.active ? " · 当前" : ""}</span>`
    ).join(" ");
    await refreshRecords();
    if (reviewMode === "cases" && !selected) switchMode("cases");
  } catch (error) { toast(error.message); }
  updatePreview();
}
initialize();
