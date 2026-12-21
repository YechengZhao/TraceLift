const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? "").replace(
    /[<>&"']/g,
    (c) =>
      ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const num = (x) => x.toLocaleString("zh-CN");
const sign = (x) => (x > 0 ? "+" : "") + x.toFixed(2);
const tint = (x) => (x < 0 ? "neg" : x > 0 ? "pos" : "");
const clock = (x) => new Date(x).toLocaleString("zh-CN", { hour12: false });
const tag = (id) => "AB-" + String(id).padStart(4, "0");
let account, events;
let cfg,
  run,
  epoch = 0,
  timer,
  chart = "rate",
  offset = 0,
  toastTimer;
async function request(path, data) {
  const r = await fetch(
    "/api/v1" + path,
    data
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            ...(path === "/runs"
              ? { "Idempotency-Key": crypto.randomUUID() }
              : {}),
          },
          body: JSON.stringify(data),
        }
      : {},
  );
  const j = await r.json();
  if (r.status === 401 && !path.startsWith("/auth/")) {
    location.reload();
  }
  if (!r.ok) throw Error(j.detail || "请求失败");
  return j;
}
function notify(text) {
  $("toast").hidden = false;
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), 3300);
}
const act = (id, text, cls = "") =>
  `<button class="${cls}" data-act="${id}">${text}</button>`;
function openModal(title, html) {
  $("content").innerHTML =
    `<div class="line"><h2>${title}</h2>${act("close", "×", "close")}</div>${html}`;
  $("modal").showModal();
}
function signal() {
  return `<svg class="wave" viewBox="0 0 470 165" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="fade"><stop stop-color="#54cbae" stop-opacity="0"/><stop offset=".6" stop-color="#69dbb8" stop-opacity=".65"/><stop offset="1" stop-color="#c7f8ac"/></linearGradient></defs>
    <g fill="none" stroke="url(#fade)" stroke-width="1.05">${Array.from(
      { length: 25 },
      (_, i) =>
        `<path d="M0 ${130 + i * 2} C130 ${110 - i * 6} 205 ${215 - i * 2} 310 ${85 + i * 2} S430 ${15 + i * 4} 495 ${45 + i * 6}"/>`,
    ).join("")}</g></svg>`;
}
function stats(o) {
  const a = o.allocation,
    u = o.uplift,
    w = o.standardize;
  const item = (label, v, unit, hint, c = "") =>
    `<div class="stat"><div class="muted">${label}</div><strong class="${c}">${v} <em>${unit}</em></strong><small>${hint}</small></div>`;
  return `<div class="stats">
    ${item("总样本量", num(a.total), "", "A " + num(u.a_n) + "  ·  B " + num(u.b_n))}
    ${item("总体转化差", sign(u.gap), "pp", "A " + u.a_rate.toFixed(2) + "%  ·  B " + u.b_rate.toFixed(2) + "%", tint(u.gap))}
    ${w ? item("同权转化差", sign(w.adjusted), "pp", "按两组平均人群占比加权", tint(w.adjusted)) : item("业务门槛", sign(run.params.threshold), "pp", "需由区间下界超过")}
    ${w ? item("人群结构贡献", sign(w.composition), "pp", "总体转化差 − 同权转化差") : item("实际 B 组占比", a.observed_b.toFixed(2), "%", "计划占比 " + a.expected_b.toFixed(2) + "%")}
  </div>`;
}
function bars(o) {
  const s = o.segments,
    parts = s.parts,
    field = chart === "rate" ? "rate" : "weight";
  const max = Math.max(
    0.01,
    ...parts.flatMap((p) => [p["a_" + field], p["b_" + field]]),
  );
  const bar = (v) =>
    `<div class="bar" style="width:${(v / max) * 98}%"><i>${+v.toFixed(2)}%</i></div>`;
  const leader = parts
    .slice()
    .sort(
      (a, b) =>
        Math.abs(b.b_weight - b.a_weight) - Math.abs(a.b_weight - a.a_weight),
    )[0];
  const hint =
    chart === "weight"
      ? `<b>${esc(leader.name)}</b> 在 A 组占 ${leader.a_weight.toFixed(2)}%，在 B 组占 ${leader.b_weight.toFixed(2)}%。人群占比按各版本总样本量计算。`
      : s.reversal
        ? `<b>为什么方向反了？</b> ${parts.length} 个人群的变化方向都与总体相反。切换到「流量占比」，看看两组中哪些人群占比不同。`
        : "每一行只比较同一人群。右侧显示 B 组减 A 组的差值，正值表示 B 组更高。";
  return `<div class="line"><h2>人群对比</h2><div class="tabs">${act("rate", "转化率", chart === "rate" ? "on" : "")}${act("weight", "流量占比", chart === "weight" ? "on" : "")}</div></div>
    <div class="legend"><span>A 对照组</span><span>B 实验组</span><small>差值 (pp)</small></div>
    ${parts
      .map((p) => {
        const a = p["a_" + field],
          b = p["b_" + field];
        return `<div class="barRow"><b>${esc(p.name)}</b><div class="track">${bar(a)}${bar(b)}</div><strong class="${tint(b - a)}">${sign(b - a)}</strong></div>`;
      })
      .join("")}
    <div class="caption">${hint}</div>`;
}
function timeline() {
  return `<article class="panel"><div class="line"><h2>Agent 调查轨迹</h2><small class="dot">${run.steps.length} 次统计计算</small></div>
    <div class="timeline">${run.steps
      .map(
        (
          s,
        ) => `<details><summary><div class="line">${esc(s.label)}<small>${s.source === "local" ? "本地" : "模型"}　⌄</small></div><p>${esc(s.summary)}</p></summary>
    <pre>${esc(s.tool)} · ${s.elapsed_ms} ms\n${esc(JSON.stringify(s.evidence, (_, v) => (typeof v === "number" ? +v.toPrecision(6) : v), 2))}</pre></details>`,
      )
      .join("")}</div></article>`;
}
function rawTable(p, o) {
  let u = o.uplift;
  return `<article class="panel"><div class="line"><h2>原始数据快照</h2><small>转化人数 / 样本量</small></div>
    <div class="scroller"><table><thead><tr><th>人群</th><th>A 对照组</th><th>B 实验组</th></tr></thead><tbody>
    ${p.rows.map((t) => `<tr><td>${esc(t.segment)}</td><td>${num(t.a_yes)} / ${num(t.a_n)}</td><td>${num(t.b_yes)} / ${num(t.b_n)}</td></tr>`).join("")}</tbody></table></div>
    <small>目标 B 占比 ${p.expected_b}%　·　门槛 ${p.threshold} pp　·　${p.focus === "launch" ? "上线评审" : "稳健性排查"}<br>
    ${u.low === null ? "样本计数不足，未计算置信区间。" : `总体差 95% 区间 [${sign(u.low)}, ${sign(u.high)}] pp　·　双侧 p ${u.p < 0.0001 ? "&lt; 0.0001" : "= " + u.p.toFixed(4)}`}</small></article>`;
}
function showRun() {
  let p = run.params,
    r = run.result,
    rv = run.review,
    o = Object.fromEntries(run.steps.map((s) => [s.tool, s.evidence]));
  let header = `<div class="head"><div><h1>${esc(run.title)}</h1><div class="sub"><span class="id">${tag(run.id)}</span>· <span>${clock(run.created)}</span>· <span class="dot">${p.mode === "local" ? "本地策略" : p.mode==="assist"?"收尾诊断":"逐轮决策"}${run.note && run.status === "done" ? "（已回退）" : ""}</span></div></div>
    <div class="actions">${act("rerun", "调整重跑")}${r ? `<a class="button" href="/api/v1/runs/${run.id}/report" download>↓ 导出报告</a>${rv ? "" : act("review", "人工复核", "primary")}` : ""}</div></div>`;
  if (run.note) header += `<div class="notice">${esc(run.note)}</div>`;
  if (!r) {
    $("main").innerHTML =
      header +
      `<div class="paper"><h2>${run.status === "failed" ? "调查中断" : run.status === "queued" ? "已排队，等待任务领取" : "正在调查，请稍候…"}</h2><p>已完成 ${run.steps.length} 次工具调用。可以切换到档案页，任务仍在后台运行。</p></div>` +
      timeline();
    return;
  }
  $("main").innerHTML =
    header +
    `<section class="hero">${signal()}<div class="tools"><span class="chip ${r.level}">${{ stop: "风险提示", wait: "继续观察", pass: "通过初筛" }[r.level]}</span> 调查结论　/　${rv ? (rv.decision === "ack" ? "已确认" : "要求重查") : "待人工复核"}</div>
    <h2>${esc(r.heading)}</h2><p>${esc(r.next_step)}</p></section>${stats(o)}
    ${diagnose(r)}<section class="grid"><div><article id="compare" class="panel">${bars(o)}</article>${simulation(o.reweight)}${rawTable(p, o)}${references(r)}</div>
    <div>${timeline()}${metricsPanel(run)}<article class="panel review"><h2>人工复核</h2>
      ${r.advice ? `<p>模型建议（待核查）<br>${esc(r.advice)}</p>` : ""}
      ${
        rv
          ? `<p>${rv.decision === "ack" ? "已确认结论" : "要求重查"}　${esc(rv.comment)}</p>${rv.lesson?"<p>复盘经验 · "+esc(rv.lesson)+"</p>":""}<small>${clock(rv.created)}</small>`
          : `<p>核实分组、数据口径与实验周期后，可留下复核意见。系统不会自动发布改版。</p>${act("review", "填写意见 →", "link")}`
      }</article></div></section>`;
}
function createForm(repeat) {
  const p = repeat ? run.params : null;
  openModal(
    repeat ? "调整后重新调查" : "新建实验调查",
    `<form id="form">
    <label for="sample">选择数据</label><select id="sample"><option value="-1">自定义数据</option>${cfg.examples.map((x, i) => `<option value="${i}">示例 ${i + 1} · ${esc(x.title)}</option>`).join("")}</select>
    <label for="title">实验名称</label><input id="title" maxlength="64" required>
    <label for="background">业务背景 · 可选</label><input id="background" maxlength="300" placeholder="例如，大促期间召回短信仅发给部分老客">
    <div class="line"><label for="csv">分层数据 · CSV</label>${act("file", "导入 CSV ↑", "link")}</div>
    <input hidden style="display:none" type="file" accept=".csv,text/csv" id="upload">
    <textarea id="csv" rows="4" wrap="off" required maxlength="32000" spellcheck="false"></textarea>
    <small>人群、A 样本量、A 转化人数、B 样本量、B 转化人数。仅导入互斥人群汇总。</small>
    <div class="pair"><div><label for="share">预期 B 占比 (%)</label><input type="number" id="share" required min="5" max="95" step="any" value="${p?.expected_b ?? 50}"></div>
    <div><label for="threshold">最小提升 (pp)</label><input type="number" id="threshold" min="0" max="50" required step="any" value="${p?.threshold ?? 0.5}"></div></div>
    <div class="pair"><div><label for="focus">调查目标</label><select id="focus"><option value="launch">上线评审</option><option value="robust">稳健性排查</option></select></div>
    <div><label for="mode">决策模式</label><select id="mode"><option value="local">本地策略</option><option value="assist" ${cfg.model_ready ? "" : "disabled"}>仅收尾诊断</option><option value="model" ${cfg.model_ready ? "" : "disabled"}>${cfg.model_ready ? "模型选工具" : "模型未配置"}</option></select></div></div>
    <div id="privacy" class="notice" hidden>模型模式会发送去名统计、目标和手册。<label class="consent"><input id="consent" type="checkbox">另允许将业务背景、命中片段和复盘摘要发送给所配置的模型</label></div>
    <div class="err" id="err"></div><div class="foot"><small>重跑会保留原调查记录</small><button class="primary" type="submit">开始调查 →</button></div></form>`,
  );
  const form = $("form");
  form.querySelector("[data-act=file]").type = "button";
  $("mode").onchange = () =>
    ($("privacy").hidden = $("mode").value === "local");
  $("sample").onchange = () => {
    const e = cfg.examples[+$("sample").value];
    $("title").value = e?.title || "";
    $("csv").value = e?.csv_text || "segment,a_n,a_yes,b_n,b_yes\n";
  };
  if (p) {
    $("title").value = run.title;
    $("focus").value = p.focus;
    $("background").value = p.context || "";
    $("csv").value =
      "segment,a_n,a_yes,b_n,b_yes\n" +
      p.rows
        .map((t) =>
          [
            `"${t.segment.replaceAll('"', '""')}"`,
            t.a_n,
            t.a_yes,
            t.b_n,
            t.b_yes,
          ].join(","),
        )
        .join("\n");
  } else {
    $("sample").value = "0";
    $("sample").onchange();
  }
  $("csv").oninput = () => ($("sample").value = "-1");
  $("upload").onchange = async () => {
    const file = $("upload").files[0];
    if (!file) return;
    if (file.size > 32000) {
      $("err").textContent = "请使用小于 32 KB 的 UTF-8 文件";
      return;
    }
    $("csv").value = await file.text();
    $("title").value = file.name.replace(/\.csv$/i, "").slice(0, 64);
    $("sample").value = "-1";
    $("err").textContent = "";
  };
  form.onsubmit = (e) =>
    submit(e, "/runs", {
      title: $("title").value,
      csv_text: $("csv").value,
      expected_b: +$("share").value,
      threshold: +$("threshold").value,
      mode: $("mode").value,
      focus: $("focus").value,
      context: $("background").value,
      share_evidence: $("mode").value !== "local" && $("consent").checked,
    });
}
async function submit(e, path, obj) {
  e.preventDefault();
  const button = e.submitter;
  if (button) button.disabled = true;
  try {
    const x = await request(path, obj);
    $("modal").close();
    go("run/" + x.id);
  } catch (error) {
    $("err").textContent = error.message;
    if (button) button.disabled = false;
  }
}
function reviewForm() {
  openModal(
    "记录复核意见",
    `<form id="form"><label for="decision">复核结果</label><select id="decision"><option value="ack">确认调查结论</option><option value="recheck">要求重新排查</option></select>
  <label for="comment">私人备注 · 不参与检索</label><textarea id="comment" placeholder="例如：核对老用户分配规则" maxlength="300"></textarea>
  <div class="err" id="err"></div><label for="lesson">可复用经验 · 可选</label><textarea id="lesson" maxlength="240" placeholder="只在确认后进入本账号检索。填写已核实的原因和解决方法，删除个人信息。"></textarea><div class="foot"><small>每份调查仅可复核一次</small><button type="submit" class="primary">提交复核</button></div></form>`,
  );
  const id = run.id;
  $("form").onsubmit = (e) =>
    submit(e, "/runs/" + id + "/review", {
      decision: $("decision").value,
      comment: $("comment").value,
      lesson: $("decision").value==="ack"?$("lesson").value:"",
    });
}
function guide() {
  return `<div class="head"><h1>方法手册</h1>${act("new", "试跑示例", "primary")}</div><div class="paper">
    <h2>01　先用四个案例认识调查流程</h2>
    <p>点击「新建调查」选择示例。结算页案例出现分层反转，搜索案例达到门槛，横幅案例触发分流异常，新客案例样本偏少。全部为合成数据。</p>
    <h2>02　数据口径与判断条件</h2>
    <p>只接受固定样本、每人最多一次转化、两组独立的随机实验。人群必须互斥且在分组前定义。pp 是百分点，10% 到 12% 即上升 2 pp。计划占比和门槛应在看数据前确定。</p>
    <p>先用总体分流检验筛查异常，p 小于 0.001 时优先排查。总体转化采用双侧两比例 z 检验与 95% Wald 区间，各组成功和失败人数均至少为 10。只有区间下界超过门槛且未触发风险规则时，才建议提交评审。</p>
    <h2>03　如何理解反转</h2>
    <p>各层变化都与总体相反即为严格辛普森反转。任一人群占比差达到 2 pp 触发结构复核。用 A、B 各层占比的算术平均值作为共同权重，计算层内转化差的加权和。原始差减去该结果即结构项。2 pp 是本项目的筛查规则，并非显著性水平。</p>
    <h2>04　工具与边界</h2>
    <p>本地策略按已有证据选工具，模型可逐轮选择工具和补查资料，也可只在收尾时生成核查建议。点击调查轨迹查看每步输入对应的数值结果。稳健性排查会对多层实验追加逐层剔除检查。模型请求失败时自动回到本地策略。点击调查档案可查看自己的历史调查。历史案例只检索本账号已确认的结论和可复用经验。私人备注不参与检索。</p>
    <p>分解与敏感性检查仅用于诊断。本工具不能替代随机化核验、序贯检验、多重比较校正或人工业务审批。</p>
    </div>`;
}
function go(hash) {
  if (location.hash === "#" + hash) route();
  else location.hash = hash;
}
async function route() {
  const seq = ++epoch;
  clearTimeout(timer);
  events?.close();
  const page = location.hash.slice(1);
  const current = ["history", "guide","knowledge","metrics"].includes(page) ? page : "home";
  document
    .querySelectorAll("nav button")
    .forEach((b) => b.classList.toggle("on", b.dataset.go === current));
  try {
    if (!account) {
      try {
        account = await request("/auth/me");
      } catch {
        loginPage();
        return;
      }
    }
    if (!cfg) cfg = await request("/config");
    if (seq !== epoch) return;
    document.body.classList.remove("signed-out");
    $("account").textContent = account.name + " · 退出";
    if (current==="knowledge") return await knowledge(seq);
    if (current==="metrics") return await metricsPage(seq);
    if (current === "guide") {
      $("main").innerHTML = guide();
      return;
    }
    if (current === "history") {
      const rows = await request("/runs?offset=" + offset);
      if (seq !== epoch) return;
      $("main").innerHTML =
        `<div class="head"><h1>调查档案</h1>${act("reload", "刷新")}</div>` +
        rows
          .map(
            (
              x,
            ) => `<button class="listitem" data-go="run/${x.id}"><div><b>${esc(x.title)}</b><div class="sub">${tag(x.id)} · ${clock(x.created)} · ${x.review ? "已复核" : "未复核"}</div></div>
          <span class="chip ${x.result?.level || ""}">${esc(x.result?.heading || (x.status === "failed" ? "调查中断" : "正在调查"))}</span></button>`,
          )
          .join("") +
        `<div class="actions">${offset ? act("prev", "上一页") : ""}${rows.length === 50 ? act("next", "下一页") : ""}</div>`;
      return;
    }
    const id = /^run\/\d+$/.test(page)
      ? page.slice(4)
      : (await request("/runs"))[0].id;
    const detail = await request("/runs/" + id);
    if (seq !== epoch) return;
    if (run?.id !== detail.id) chart = "rate";
    run = detail;
    showRun();
    if (["queued", "running"].includes(run.status)) {
      const connection = new EventSource("/api/v1/runs/" + run.id + "/events");
      events = connection;
      connection.addEventListener("progress", (event) => {
        if (seq !== epoch) return;
        run = JSON.parse(event.data);
        showRun();
        if (["done", "failed"].includes(run.status)) connection.close();
      });
      connection.onerror = () => {
        connection.close();
        if (seq === epoch) timer = setTimeout(route, 1500);
      };
    }
  } catch (error) {
    if (seq === epoch)
      $("main").innerHTML =
        `<div class="paper">${esc(error.message)}　${act("reload", "重试")}</div>`;
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.go) {
    offset = 0;
    go(b.dataset.go);
    return;
  }
  const a = b.dataset.act;
  if (!a) return;
  if (a === "logout") {
    request("/auth/logout", {}).finally(() =>
      location.replace(location.pathname),
    );
    return;
  }
  if (a === "new" || a === "rerun") {
    if (!cfg) return notify("服务连接中");
    createForm(a === "rerun");
  }
  if (a === "file") $("upload").click();
  if (a === "close") $("modal").close();
  if (a === "review") reviewForm();
  if (a==="cite") {
    const item=document.getElementById("cite-"+b.dataset.key);
    if (item){ item.open=true; item.scrollIntoView({behavior:"smooth",block:"center"}); item.querySelector("summary").focus({preventScroll:true}); }
  }
  if (a === "rate" || a === "weight") {
    chart = a;
    $("compare").innerHTML = bars(
      Object.fromEntries(run.steps.map((s) => [s.tool, s.evidence])),
    );
  }
  if (a === "next" || a === "prev") {
    offset += a === "next" ? 50 : -50;
    route();
  }
  if (a === "reload") route();
});
window.addEventListener("hashchange", () => {
  $("modal").close();
  window.scrollTo(0, 0);
  route();
});
route();

function simulation(tool) {
  if (!tool) return "";
  const { start, end, crossing } = tool;
  return `<article class="panel sim"><div class="line"><h2>流量结构模拟</h2>
  <button class="link" data-act="reset-mix">复位</button></div>
  <p>假设每个人群的转化率保持不变，只让 B 组的流量占比逐渐接近 A 组。此处 A 组固定，与上方两组同时调整的同权计算不同。</p>
  <div class="line"><label for="mix">调整进度 <b id="progress">0%</b></label>
  <output id="projected" for="mix" class="${tint(start)}">${sign(start)} pp</output></div>
  <input type="range" id="mix" min="0" max="100" step=".1" value="0" data-start="${start}" data-end="${end}">
  <div class="line"><small>当前 B 组</small><small>与 A 组构成一致</small></div>
  <div class="caption">${crossing === null ? "沿这条路径未出现严格反转。" : `进度约为 <b>${crossing.toFixed(1)}%</b> 时，模拟转化差为零。`} 完全调整后差值为 ${sign(end)} pp。仅作情景分析。</div></article>`;
}
document.addEventListener("input", (e) => {
  if (e.target.id !== "mix") return;
  const x = +e.target.value;
  const { start, end } = e.target.dataset;
  const y = +start + ((+end - start) * x) / 100;
  $("progress").textContent = x + "%";
  $("projected").textContent = sign(Math.abs(y) < 0.005 ? 0 : y) + " pp";
  $("projected").className = tint(y);
});
document.addEventListener("click", (e) => {
  if (e.target.dataset.act === "reset-mix") {
    $("mix").value = "0";
    $("mix").dispatchEvent(new Event("input", { bubbles: true }));
  }
});

function loginPage(register = false) {
  document.body.classList.add("signed-out");
  $("main").innerHTML = `<div class="entrance">
  <section class="hero intro">${signal()}<div class="tools">TRACELIFT　/　实验调查工作台</div>
  <h1>转化率提高了，<br>为什么还要暂缓上线？</h1>
  <p>在同一份实验里，对比分层数据、追踪每次工具调用，亲手验证流量结构对结论的影响。</p>
  <div class="sample"><b>+3.30 pp</b> &nbsp; 总体差　 /　 <b>−1.35 pp</b> &nbsp; 同权差</div>
  <small>内置示例 · 结算页一键支付改版</small></section>
  <section class="panel"><h2>${register ? "创建本地账号" : "登录工作台"}</h2>
  <p class="muted">${register ? "注册后自动载入一份模拟实验。" : "第一次使用请先注册，数据按账号分开保存。"}</p>
  <form id="auth"><label for="name">用户名</label><input id="name" autocomplete="username" placeholder="3 至 32 位英文、数字或下划线" pattern="[a-zA-Z0-9_]{3,32}" required>
  <label for="password">密码</label><input id="password" type="password" minlength="8" maxlength="128" placeholder="至少 8 个字符" autocomplete="${register ? "new-password" : "current-password"}" required>
  <div class="err" id="autherr"></div>
  <button class="primary" type="submit">${register ? "注册并进入工作台" : "登录"}</button></form>
  <button class="link" id="switch">${register ? "已有账号，去登录" : "首次使用，注册账号 →"}</button></section></div>`;
  $("switch").onclick = () => loginPage(!register);
  $("auth").onsubmit = async (e) => {
    e.preventDefault();
    const button = e.submitter;
    button.disabled = true;
    try {
      account = await request(register ? "/auth/register" : "/auth/login", {
        name: $("name").value,
        password: $("password").value,
      });
      go("home");
    } catch (error) {
      $("autherr").textContent = error.message;
      button.disabled = false;
    }
  };
}

function metricsPanel(row) {
  const m = row.metrics;
  const tokens =
    m.calls === 0
      ? "无模型调用"
      : m.complete
        ? num(m.prompt_tokens + m.completion_tokens) + " tokens"
        : "计量不完整";
  return `<article class="panel telemetry"><h2>执行记录</h2>
 <div class="line"><small>处理耗时</small><b>${num(m.elapsed_ms)} ms</b></div>
 <div class="line"><small>模型请求</small><b>${m.calls} 次 · ${tokens}</b></div>
 ${m.model ? `<div class="line"><small>模型</small><b>${esc(m.model)}</b></div>` : ""}
 ${m.calls ? `<div class="line"><small>估算费用</small><b>${m.estimated_cny === null ? "未计价" : "¥ " + m.estimated_cny}</b></div>` : ""}
 <div class="line"><small>存储与执行</small><b>${esc(cfg.storage)} · ${cfg.queue ? "Celery" : "本地进程"}</b></div>
 ${m.quality_reason ? `<div class="notice">已隐藏模型提议 · ${esc(m.quality_reason)}</div>` : ""}
 ${m.blocked_advice ? '<div class="notice">模型建议含发布措辞，已隐藏。请依据统计证据复核。</div>' : ""}
 </article>`;
}
function diagnose(r) {
  const d=r.diagnosis;
  if(!d) return "";
  return `<article class="panel diagnose"><div class="line"><h2>待验证的解释</h2><small>先看统计事实，再核对日志</small></div>
    <div class="facts">${d.facts.map(x=>`<span>${esc(x.text)}</span>`).join("")}</div>
    <div class="explain">${d.items.map(x=>`<section>
    <small>${x.source==="model"?"模型假设":"规则提示"} · ${esc(x.tool)}</small>
    <h3>${esc(x.hypothesis)}</h3>
    <p><b>核查</b>　${esc(x.check)}</p><p><b>反证</b>　${esc(x.against)}</p>
    ${x.ref?`<button class="link" data-act="cite" data-key="${esc(x.ref)}">查看证据 ${esc(x.ref)} ↓</button>`:""}</section>`).join("")}</div>
    <small>${esc(d.boundary)}</small></article>`;
}
function card(x,open=false) {
  const s=x.scores||{};
  const scores=[["tags","标签"],["bm25","BM25"],["dense","余弦"],["rrf","RRF"]].filter(([k])=>s[k]!=null)
    .map(([k,label])=>label+" "+(+s[k]).toFixed(k==="rrf"?4:3)).join("　·　");
  return `<details class="evidence" id="cite-${esc(x.key)}" ${open?"open":""}><summary>
    <span class="kind">${({history:"复盘",guide:"手册",document:"文档"})[x.kind]}</span>
    ${esc(x.title)}<small>　${esc(x.location || x.key || "")}</small></summary>
    <p>${esc(x.text)}</p><small>${esc(x.key)}　${esc(scores)}</small>
    ${x.kind==="history"?`<a href="#run/${+x.id}">　打开档案 ↗</a>`:""}</details>`;
}
function references(r) {
  const a=r.retrieval;
  return `<article class="panel review"><h2>参考依据</h2>
    ${a?`<p class="sub">${a.degraded?"向量不可用 · 词面与标签检索":"BGE 语义重排"} · ${a.candidates} 条候选 · ${a.elapsed_ms} ms</p>${a.follow_up?"<p>补查 · "+esc(a.follow_up)+"</p>":""}`:""}
    ${r.references.map(x=>card(x)).join("")}</article>`;
}
function optionsOf(labels) {
  return '<option value="">不限风险类型</option>'+Object.entries(labels).map(([k,v])=>`<option value="${esc(k)}">${esc(v)}</option>`).join("");
}
async function knowledge(seq) {
  const lib=await request("/knowledge");
  if(seq!==epoch)return;
  $("main").innerHTML=`<div class="head"><div><h1>调查知识库</h1><div class="sub">按账号隔离　·　向量在本地计算　·　${lib.handbook.length} 个内置章节</div></div>
    ${act("new","新建调查","primary")}</div>
    <section class="grid"><div><article class="panel"><h2>检索实验台</h2>
    <form id="finder"><label for="question">描述需要排查的现象</label>
    <input id="question" required maxlength="300" value="老客被短信召回，为什么各组都下降，总体却提升？">
    <div class="pair"><div><label for="topic">实验标签</label><select id="topic">${optionsOf(lib.labels)}</select></div>
    <div><label for="engine">检索策略</label><select id="engine"><option value="rerank">融合后语义重排</option><option value="hybrid">加权 RRF</option><option value="dense">BGE 中文向量</option><option value="bm25">BM25 词面</option><option value="tags">Jaccard 标签</option></select></div></div>
    <div class="foot"><small>查看前五条匹配及原始分数</small><button class="primary">查找依据</button></div></form>
    <div id="kbanswer" aria-live="polite"></div></article>
    <article class="panel"><h2>内置排查手册</h2>${lib.handbook.map(d=>card(d)).join("")}</article></div>
    <div><article class="panel"><h2>导入复盘与规范</h2>
    <form id="uploader"><label for="kbfile">UTF-8 文本、Markdown 或文字版 PDF</label><input type="file" accept=".md,.txt,.pdf" id="kbfile" required>
    <small>限 2 MB / 30 页 / 3 万字。仅导入可信的脱敏材料。</small>
    <label for="ktag">补充标签 · 可选</label><select id="ktag">${optionsOf(lib.labels)}</select>
    <div class="foot"><small>自动分块并建立索引</small><button class="primary">导入知识库</button></div></form>
    <div id="kberr" class="err"></div></article>
    <article class="panel"><h2>我的文档 · ${lib.files.length}</h2>
    ${lib.files.map(f=>`<div class="line kbfile"><div><b>${esc(f.title)}</b><br><small>${f.chunks} 个片段 · ${clock(f.created)}</small></div>
    <button class="link" data-remove="${esc(f.digest)}">移除</button></div>`).join("")||"<p>尚未导入。可试用项目 examples 目录的复盘示例。</p>"}
    <small>移除后不再参与检索，已生成报告保留引用快照。</small></article></div></section>`;
  $("topic").value="reversal";
  const answer=$("kbanswer");
  $("finder").onsubmit=async e=>{
    e.preventDefault(); answer.textContent="正在检索…";
    const topic=$("topic").value;
    try {
      const res=await request("/knowledge/search",{text:$("question").value,mode:$("engine").value,labels:topic?[topic]:[]});
      answer.innerHTML=`<p class="caption">${res.candidates} 条候选　·　${res.elapsed_ms} ms　·　${res.degraded?"向量不可用，已降级":res.encoder?"BGE-small-zh · 512 维":"词面或标签检索"}</p>`+
        (res.hits.map((x,i)=>card(x,!i)).join("")||"没有匹配项，请更换标签或检索词。");
    }catch(error){answer.textContent=error.message;}
  };
  $("uploader").onsubmit=async e=>{
    e.preventDefault();
    const f=$("kbfile").files[0],btn=e.submitter, info=$("kberr"), t=$("ktag").value;
    if(f.size>2000000) {info.textContent="请使用小于 2 MB 的文件";return;}
    btn.disabled=true;info.textContent="分块和向量化中…";
    try{
      const buf=new Uint8Array(await f.arrayBuffer());let raw="";
      for(let i=0;i<buf.length;i+=16384)raw+=String.fromCharCode(...buf.subarray(i,i+16384));
      const result=await request("/knowledge",{filename:f.name,payload:btoa(raw),tags:t?[t]:[]});
      if(seq===epoch){notify("已写入 "+result.chunks+" 个知识片段");route();}
    }catch(error){info.textContent=error.message;}finally{btn.disabled=false;}
  };
  document.querySelectorAll("[data-remove]").forEach(b=>b.onclick=async()=>{
    if(!confirm("从知识库移除这份文档？已有报告保留快照。"))return;
    try{await request("/knowledge/"+b.dataset.remove+"/remove",{});route();}catch(err){notify(err.message);}
  });
}
async function metricsPage(seq) {
  const res=await fetch("/evaluation.json",{cache:"no-store"});
  const m=await res.json();
  if(seq!==epoch)return;
  const percent=(x,total)=>(100*x/total).toFixed(1)+"%";
  $("main").innerHTML=`<div class="head"><div><h1>离线评测</h1><div class="sub">随包测试快照 · 合成数据 · 非线上业务指标</div></div><button data-go="knowledge">试试同一条查询 ↗</button></div>
  <article class="panel"><h2>案例检索 · 前三条中找到目标案例的比例</h2>
  <p>32 份历史复盘，64 条问题，每条问题指定一份相关案例。五种策略共用候选集。</p>
  ${Object.entries(m.retrieval).map(([key,v])=>`<div class="resultrow"><div>${({tags:"标签基线",dense:"BGE 向量",bm25:"BM25",hybrid:"加权 RRF",rerank:"融合后重排"})[key]}</div><div><div class="track"><div style="width:${percent(v.hit3,64)}"></div></div><small>首位 ${v.hit1}/64　·　MRR ${v.mrr}</small></div><b>${v.hit3}/64　${percent(v.hit3,64)}</b></div>`).join("")}
  <small>MRR 为目标排名倒数的平均值。用这组问题做过开发比较，不代表新业务上的表现。</small></article>
  <article class="panel"><h2>调查报告 · 两条历史引用里能找到目标吗？</h2><p>同样的 64 个问题，写入 32 条已确认的复盘，再加入 16 条手册，经过实际数据库查询和来源配额筛选。</p><p>标签 ${m.history.tags}/64　·　BM25 ${m.history.bm25}/64　·　向量 ${m.history.dense}/64　·　融合 ${m.history.hybrid}/64　·　融合后重排 <b>${m.history.rerank}/64（${percent(m.history.rerank,64)}）</b></p><small>按指定的风险标签测量历史案例入选率，未评估模型是否正确使用该证据。</small></article>
  <section class="grid"><article class="panel"><h2>模型成本 · 6 项调查</h2><p>同一组输入，Qwen2.5 0.5B 量化模型。比较两种调用策略。</p>
  ${m.models.map(x=>`<div class="kbfile"><b>${x.name}</b><p>${x.calls} 次 HTTP 请求　·　${num(x.tokens)} tokens　·　保留 ${x.retained} 条模型建议</p></div>`).join("")}
  <small>保留表示通过结构及基础过滤，未评定建议正确率。风险等级由规则决定。</small></article>
  <article class="panel"><h2>队列与接口 · 两次启动共六轮</h2><p>Redis + Celery · SQLite · 最多 10 份在途</p>
  ${m.load.map((x,i)=>`<p>第 ${i+1} 轮　${x.completed}/100　·　完成 P95　${x.end_p95_ms} ms</p>`).join("")}
  <small>合并 600 个任务的完成 P95 为 ${m.pooled_p95} ms，包含轮询等待。采用本地策略与 BGE，不包含生成模型耗时。</small></article></section>
  <article class="panel"><h2>故障注入与恢复</h2><p>5 类模拟模型异常 · ${m.recovery.model_faults_passed}/${m.recovery.faults} 次回退通过　　4 个线程竞争同一任务 · ${m.recovery.recoveries_passed}/${m.recovery.recoveries} 次续跑通过</p><small>临时 SQLite，模拟租约过期。检查已完成的步骤记录得到保留、最终每种工具只有一条落库记录。</small></article>`;
}
