// ARTE 논문 가이드 리더: 왼쪽 가이드(md) 항목 ↔ 오른쪽 PDF 문단 하이라이트 + 화살표.
// 필요한 마크업: #app[data-base] > [data-view] > #guidePane > #guide, #paperPane > #pages, #pageNow, #followToggle, #tabGuide/#tabPaper, #zoomIn/#zoomOut/#zoomFit
(function () {
  const app = document.getElementById("app");
  const BASE = (app && app.dataset.base) || "";
  const VQ = app && app.dataset.version ? "?v=" + app.dataset.version : ""; // 캐시 무효화

  // ---------- 쪽 지도 (실제 번호는 regions.json의 _pages에서 로드) ----------
  const SECTIONS = [
    { re: /^0\./, id: "map", p: 1 },
    { re: /^Abstract/, id: "abs", p: 1 },
    { re: /^1\. Introduction/, id: "intro", p: 1, sub: { P1: 1, P2: 1, P3: 1, P4: 1, P5: 1, P6: 2, Figure: 2 } },
    { re: /^2\. Background/, id: "2", p: 2 },
    { re: /^2\.1/, id: "2.1", p: 2 }, { re: /^2\.2/, id: "2.2", p: 3 }, { re: /^2\.3/, id: "2.3", p: 3 },
    { re: /^3\. Method/, id: "3", p: 3 },
    { re: /^3\.1/, id: "3.1", p: 3, sub: { P1: 3, P2: 3, P3: 3, Figure: 4 } },
    { re: /^3\.2/, id: "3.2", p: 3, sub: { P1: 3, P2: 4, P3: 4, P4: 4, P5: 5, P6: 5 } },
    { re: /^3\.3/, id: "3.3", p: 5, sub: { P1: 5, P2: 5, P3: 5, P4: 5, Figure: 6 } },
    { re: /^3\.4/, id: "3.4", p: 5, sub: { P1: 5, P2: 5, P3: 6, P4: 6, P5: 6 } },
    { re: /^3\.5/, id: "3.5", p: 6, sub: { P1: 6, P2: 6 } },
    { re: /^4\. Experiments/, id: "4", p: 7 },
    { re: /^4\.1/, id: "4.1", p: 7 }, { re: /^4\.2/, id: "4.2", p: 7 }, { re: /^4\.3/, id: "4.3", p: 8 }, { re: /^4\.4/, id: "4.4", p: 9 },
    { re: /^5\. Conclusion/, id: "5", p: 9 },
    { re: /^부록/, id: "app", p: 12 },
  ];
  let FIG = { 1: 2, 2: 4, 3: 6, 4: 8, 5: 10 };
  let TAB = { 1: 4, 2: 4, 3: 7, 4: 8, 5: 8, 6: 11, 7: 14, 8: 15, 9: 15, 10: 16, 11: 18 };
  let SEC = { "2.1": 2, "2.2": 3, "2.3": 3, "3.1": 3, "3.2": 3, "3.3": 5, "3.4": 5, "3.5": 6, "4.1": 7, "4.2": 7, "4.3": 8, "4.4": 9 };
  let APP = { A: 12, "A.1": 12, "A.2": 13, "A.3": 13, B: 13, C: 14, D: 15, E: 16, F: 16, "F.1": 16, "F.2": 16, "F.3": 16, "F.4": 17, "F.5": 17, "F.6": 18 };

  const split = document.querySelector("[data-view]");
  const guidePane = document.getElementById("guidePane");
  const guideEl = document.getElementById("guide");
  const pagesEl = document.getElementById("pages");
  const paperPane = document.getElementById("paperPane");
  const followToggle = document.getElementById("followToggle");
  const narrow = () => window.matchMedia("(max-width: 900px)").matches;
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let REGIONS = {};
  let ALG_P = 5, EQ_P = 5;
  // regions.json 의 _pages 가 있으면 하드코딩한 쪽 번호 대신 쓴다 (PDF 를 다시 만들 때 자동으로 맞춰짐).
  function applyPages(P) {
    if (!P) return;
    SECTIONS.forEach((s) => { if (P.sec && P.sec[s.id]) s.p = P.sec[s.id]; });
    if (P.fig) FIG = P.fig;
    if (P.tab) TAB = P.tab;
    if (P.app) APP = P.app;
    if (P.sec) { const m = {}; Object.keys(SEC).forEach((k) => { m[k] = P.sec[k] || SEC[k]; }); SEC = m; }
    if (P.alg) ALG_P = P.alg;
    if (P.eq) EQ_P = P.eq;
  }

  try {
    const saved = localStorage.getItem("arteFollow");
    if (saved !== null) followToggle.checked = saved === "1";
  } catch (e) {}
  followToggle.addEventListener("change", () => {
    try { localStorage.setItem("arteFollow", followToggle.checked ? "1" : "0"); } catch (e) {}
  });

  // 페이지 자체는 움직이지 않는다 (두 칸만 스크롤). 무언가 밀어 올리면 되돌린다.
  window.addEventListener("scroll", () => { if (window.scrollY) window.scrollTo(0, 0); });

  // ---------- 탭 (좁은 화면) ----------
  const tabGuide = document.getElementById("tabGuide");
  const tabPaper = document.getElementById("tabPaper");
  function setView(v) {
    split.dataset.view = v;
    tabGuide.setAttribute("aria-selected", v === "guide");
    tabPaper.setAttribute("aria-selected", v === "paper");
    if (v === "paper") { renderVisible(); updateNow(); }
    drawArrow();
  }
  tabGuide.addEventListener("click", () => setView("guide"));
  tabPaper.addEventListener("click", () => setView("paper"));

  // ---------- PDF ----------
  let pdf = null, scale = null, fitMode = true, baseW = 595.28, baseH = 841.89;
  const pageNodes = [];
  const rendered = new Map();
  let current = 1;

  function computeFitScale() {
    return Math.min(Math.max(240, pagesEl.clientWidth - 32) / baseW, 2.2);
  }
  function layoutPages() {
    if (fitMode) scale = computeFitScale();
    pageNodes.forEach((n) => {
      n.style.width = Math.round(baseW * scale) + "px";
      n.style.height = Math.round(baseH * scale) + "px";
    });
  }
  async function renderPage(i) {
    if (!pdf) return;
    const node = pageNodes[i - 1];
    if (rendered.get(i) === scale) return;
    rendered.set(i, scale);
    const page = await pdf.getPage(i);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const vp = page.getViewport({ scale: scale * dpr });
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(vp.width);
    canvas.height = Math.floor(vp.height);
    canvas.setAttribute("aria-label", "논문 " + i + "쪽");
    await page.render({ canvasContext: canvas.getContext("2d"), viewport: vp }).promise;
    if (rendered.get(i) !== scale) return;
    const old = node.querySelector("canvas");
    if (old) old.replaceWith(canvas); else node.prepend(canvas);
  }
  function renderVisible() {
    const top = paperPane.scrollTop, h = paperPane.clientHeight;
    pageNodes.forEach((n, k) => {
      const y = n.offsetTop, b = y + n.offsetHeight;
      if (b > top - h && y < top + 2 * h) renderPage(k + 1);
    });
  }
  function updateNow() {
    const mid = paperPane.scrollTop + paperPane.clientHeight * 0.35;
    let best = 1;
    pageNodes.forEach((n, k) => { if (n.offsetTop <= mid) best = k + 1; });
    current = best;
    document.getElementById("pageNow").textContent = "p. " + best + " / " + (pdf ? pdf.numPages : "–");
  }
  let raf = 0;
  paperPane.addEventListener("scroll", () => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => { renderVisible(); updateNow(); drawArrow(); });
  });
  let rz = 0;
  window.addEventListener("resize", () => {
    clearTimeout(rz);
    rz = setTimeout(() => {
      if (!pdf) return;
      const keep = current;
      layoutPages(); goTo(keep, { flash: false, smooth: false }); renderVisible(); drawArrow();
    }, 150);
  });
  function setZoom(next) {
    if (!pdf) return;
    const keep = current;
    fitMode = next === "fit";
    if (!fitMode) scale = Math.max(0.5, Math.min(3, next));
    layoutPages(); goTo(keep, { flash: false, smooth: false }); renderVisible(); drawArrow();
  }
  document.getElementById("zoomIn").addEventListener("click", () => setZoom((scale || 1) * 1.15));
  document.getElementById("zoomOut").addEventListener("click", () => setZoom((scale || 1) / 1.15));
  document.getElementById("zoomFit").addEventListener("click", () => setZoom("fit"));

  function scrollPaperTo(y, smooth) {
    paperPane.scrollTo({ top: Math.max(0, y), behavior: smooth === false || reduceMotion ? "auto" : "smooth" });
  }
  function goTo(p, opts) {
    opts = opts || {};
    const node = pageNodes[p - 1];
    if (!node) return;
    if (narrow() && opts.fromClick) setView("paper");
    scrollPaperTo(node.offsetTop - 52, opts.smooth);
    if (opts.flash !== false) {
      node.classList.add("flash");
      setTimeout(() => node.classList.remove("flash"), 1200);
    }
  }

  // ---------- 하이라이트 ----------
  const pct = (v, base) => (v / base * 100).toFixed(3) + "%";
  function placeBox(el, r) {
    el.style.left = pct(r[1], baseW); el.style.top = pct(r[2], baseH);
    el.style.width = pct(r[3] - r[1], baseW); el.style.height = pct(r[4] - r[2], baseH);
  }
  let active = null; // { rid, item, target }
  let followHoldUntil = 0; // 클릭 직후에는 스크롤 따라가기를 잠시 멈춘다
  function clearHighlights() {
    pagesEl.querySelectorAll(".hl-para, .hl-key").forEach((e) => e.remove());
    guideEl.querySelectorAll(".item.active").forEach((e) => e.classList.remove("active"));
  }
  function regionTop(r) {
    const node = pageNodes[r[0] - 1];
    return node ? node.offsetTop + (r[2] / baseH) * node.offsetHeight : 0;
  }
  function regionVisible(r) {
    const y = regionTop(r), h = ((r[4] - r[2]) / baseH) * pageNodes[r[0] - 1].offsetHeight;
    const top = paperPane.scrollTop + 48, bot = paperPane.scrollTop + paperPane.clientHeight;
    return y >= top && y + Math.min(h, 120) <= bot;
  }
  function activate(rid, item, mode) {
    const reg = REGIONS[rid];
    if (!reg || !pageNodes.length) return;
    if (active && active.rid === rid && active.item === item && mode !== "click") return;
    clearHighlights();
    let target = null;
    reg.para.forEach((r, k) => {
      const node = pageNodes[r[0] - 1];
      if (!node) return;
      const d = document.createElement("div");
      d.className = "hl-para" + (k === 0 ? " first" : "");
      placeBox(d, r);
      node.querySelector(".hl-layer").appendChild(d);
      if (k === 0) target = d;
    });
    reg.key.forEach((r) => {
      const node = pageNodes[r[0] - 1];
      if (!node) return;
      const d = document.createElement("div");
      d.className = "hl-key";
      placeBox(d, r);
      node.querySelector(".hl-layer").appendChild(d);
    });
    if (item) item.classList.add("active");
    if (mode === "click" || mode === "hit") followHoldUntil = performance.now() + 1500;
    active = { rid, item, target };
    const first = reg.para[0];
    if (mode === "click" && narrow()) setView("paper");
    if (mode === "click" || !regionVisible(first)) {
      scrollPaperTo(regionTop(first) - paperPane.clientHeight * 0.18, mode === "click" ? undefined : true);
    }
    animateArrow();
  }

  // ---------- 화살표 ----------
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("class", "link-arrow");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = '<defs><marker id="arteArrowHead" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"></path></marker></defs><circle r="3.5"></circle><path class="line" marker-end="url(#arteArrowHead)"></path>';
  document.body.appendChild(svg);
  const line = svg.querySelector("path.line"), dot = svg.querySelector("circle");
  function drawArrow() {
    if (!active || !active.item || !active.target || narrow()) { svg.style.display = "none"; return; }
    const gp = guidePane.getBoundingClientRect(), pp = paperPane.getBoundingClientRect();
    const ir = active.item.getBoundingClientRect(), tr = active.target.getBoundingClientRect();
    const iy = Math.max(ir.top + 14, Math.min(ir.top + Math.min(26, ir.height / 2), ir.bottom - 6));
    if (ir.bottom < gp.top + 8 || ir.top > gp.bottom - 8 || iy < gp.top || iy > gp.bottom) { svg.style.display = "none"; return; }
    const x1 = Math.min(ir.right, gp.right) - 2, y1 = iy;
    const bar = 46; // PDF 도구줄
    let x2 = tr.left - 3, y2 = tr.top + Math.min(14, tr.height / 2), off = false;
    if (y2 < pp.top + bar) { y2 = pp.top + bar + 6; off = true; }
    if (y2 > pp.bottom - 8) { y2 = pp.bottom - 8; off = true; }
    x2 = Math.max(x2, pp.left + 6);
    const dx = Math.max(40, (x2 - x1) * 0.45);
    line.setAttribute("d", `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`);
    line.classList.toggle("off", off);
    dot.setAttribute("cx", x1); dot.setAttribute("cy", y1);
    svg.style.display = "block";
  }
  let arrowUntil = 0;
  function animateArrow() {
    arrowUntil = performance.now() + 900;
    const tick = () => { drawArrow(); if (performance.now() < arrowUntil) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }

  // ---------- PDF 문단 → 가이드 ----------
  const itemsByRid = new Map();
  function buildHits() {
    pageNodes.forEach((n) => n.querySelectorAll(".hit").forEach((h) => h.remove()));
    itemsByRid.forEach((item, rid) => {
      const reg = REGIONS[rid];
      if (!reg || /^(fig|tab|alg):/.test(rid)) return;
      reg.para.forEach((r) => {
        const node = pageNodes[r[0] - 1];
        if (!node) return;
        const h = document.createElement("button");
        h.type = "button"; h.className = "hit"; h.dataset.rid = rid;
        h.title = "가이드에서 이 문단 설명 보기";
        placeBox(h, r);
        node.querySelector(".hl-layer").appendChild(h);
      });
    });
  }
  pagesEl.addEventListener("click", (e) => {
    const h = e.target.closest(".hit");
    if (!h) return;
    const item = itemsByRid.get(h.dataset.rid);
    if (!item) return;
    if (narrow()) setView("guide");
    // scrollIntoView 는 페이지 전체까지 밀어 올려 상단 막대를 가린다. 가이드 칸만 움직인다.
    const y = item.getBoundingClientRect().top - guidePane.getBoundingClientRect().top + guidePane.scrollTop;
    guidePane.scrollTo({ top: Math.max(0, y - guidePane.clientHeight * 0.3), behavior: reduceMotion ? "auto" : "smooth" });
    activate(h.dataset.rid, item, "hit");
  });

  (async function loadPdf() {
    try {
      pdfjsLib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
      pdf = await pdfjsLib.getDocument({ url: BASE + "paper.pdf" + VQ }).promise;
      const first = await pdf.getPage(1);
      const vp = first.getViewport({ scale: 1 });
      baseW = vp.width; baseH = vp.height;
      for (let i = 1; i <= pdf.numPages; i++) {
        const n = document.createElement("div");
        n.className = "page"; n.id = "page-" + i;
        const layer = document.createElement("div");
        layer.className = "hl-layer";
        const lab = document.createElement("span");
        lab.className = "num"; lab.textContent = "p." + i;
        n.append(layer, lab);
        pagesEl.appendChild(n); pageNodes.push(n);
      }
      layoutPages(); renderVisible(); updateNow();
      ready();
    } catch (e) {
      document.getElementById("paperErr").style.display = "block";
      console.error(e);
    }
  })();

  // ---------- 가이드 ----------
  function chip(p, label) {
    const b = document.createElement("button");
    b.className = "pg"; b.type = "button"; b.dataset.page = p;
    b.textContent = label || "p." + p;
    b.title = "논문 " + p + "쪽으로";
    return b;
  }
  const REF_RE = /(Figure\s?(\d+))|(Table\s?(\d+))|(Algorithm 1)|(Eq\. \(1\))|(부록\s+([A-F](?:\.\d)?))|((?<![\w.])([A-F]\.\d)(?![\d]))|((?<![\d.\w])([2-4]\.[1-5])(?![\d%.]))/g;
  function refTarget(m) {
    if (m[2]) return { p: FIG[m[2]], rid: "fig:" + m[2] };
    if (m[4]) return { p: TAB[m[4]], rid: "tab:" + m[4] };
    if (m[5]) return { p: ALG_P, rid: "alg:1" };
    if (m[6]) return { p: EQ_P };
    if (m[8]) return { p: APP[m[8]] };
    if (m[10]) return { p: APP[m[10]] };
    if (m[12]) return { p: SEC[m[12]] };
    return {};
  }
  function linkify(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        const p = n.parentElement;
        if (!p || p.closest("pre, code, h1, h2, h3, button, a")) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((t) => {
      const s = t.nodeValue;
      REF_RE.lastIndex = 0;
      let m, last = 0, frag = null;
      while ((m = REF_RE.exec(s))) {
        const tg = refTarget(m);
        if (!tg.p) continue;
        frag = frag || document.createDocumentFragment();
        frag.appendChild(document.createTextNode(s.slice(last, m.index)));
        const b = document.createElement("button");
        b.type = "button"; b.className = "ref"; b.dataset.page = tg.p;
        if (tg.rid && REGIONS[tg.rid]) b.dataset.rid = tg.rid;
        b.textContent = m[0]; b.title = "논문 " + tg.p + "쪽으로";
        frag.appendChild(b);
        last = m.index + m[0].length;
      }
      if (frag) {
        frag.appendChild(document.createTextNode(s.slice(last)));
        t.replaceWith(frag);
      }
    });
    root.querySelectorAll("table").forEach((tb) => {
      const th = tb.querySelector("th");
      if (!th || th.textContent.trim() !== "부록") return;
      tb.querySelectorAll("tbody tr").forEach((tr) => {
        const td = tr.querySelector("td");
        const key = td && td.textContent.trim();
        if (key && APP[key]) { td.textContent = ""; td.appendChild(chip(APP[key], key)); }
      });
    });
  }
  const ROW_KEY = /^(P\d|Table \d+|Figure \d+|Algorithm 1|Limitations P\d|Conclusion|Data|Backtesting|Baselines|Agent|\d+(?:–\d+)?)/;
  function ridFor(sec, key) {
    if (!sec || !key) return null;
    if (REGIONS[sec + "|" + key]) return sec + "|" + key;
    let m;
    if ((m = key.match(/^Figure (\d+)/)) && REGIONS["fig:" + m[1]]) return "fig:" + m[1];
    if ((m = key.match(/^Table (\d+)/)) && REGIONS["tab:" + m[1]]) return "tab:" + m[1];
    if (key === "Algorithm 1") return "alg:1";
    return null;
  }
  // h3 + 뒤따르는 내용을 한 항목으로 묶고, 표의 행도 항목으로 만든다.
  function buildItems() {
    let sec = null, wrap = null;
    Array.from(guideEl.children).forEach((el) => {
      const tag = el.tagName;
      if (tag === "H1" || tag === "H2") {
        wrap = null;
        const hit = SECTIONS.find((s) => s.re.test(el.textContent.trim()));
        if (hit) sec = hit.id; else if (tag === "H1") sec = null;
      } else if (tag === "H3") {
        wrap = null;
        const key = (el.textContent.trim().match(/^(P\d|Figure)/) || [])[1];
        const rid = ridFor(sec, key);
        if (rid) {
          wrap = document.createElement("div");
          wrap.className = "item"; wrap.dataset.rid = rid;
          el.before(wrap); wrap.appendChild(el);
          itemsByRid.set(rid, wrap);
        }
      } else if (tag === "HR") {
        wrap = null;
      } else if (wrap) {
        wrap.appendChild(el);
      }
      if (tag !== "H3" && !wrap && (tag === "UL" || tag === "OL")) {
        // "- **P1** 한 줄 설명" 같은 목록 줄도 항목으로 만든다.
        Array.from(el.children).forEach((li) => {
          const key = (li.textContent.trim().match(ROW_KEY) || [])[1];
          const rid = ridFor(sec, key);
          if (rid) {
            li.classList.add("item"); li.dataset.rid = rid;
            if (!itemsByRid.has(rid)) itemsByRid.set(rid, li);
          }
        });
      }
      if (tag !== "H3" && !wrap) {
        el.querySelectorAll && el.querySelectorAll("tbody tr").forEach((tr) => {
          const td = tr.querySelector("td");
          const key = td && (td.textContent.trim().match(ROW_KEY) || [])[1];
          const rid = ridFor(sec, key);
          if (rid) {
            tr.classList.add("item"); tr.dataset.rid = rid;
            if (!itemsByRid.has(rid)) itemsByRid.set(rid, tr);
          }
        });
      }
    });
  }
  function annotateHeadings(root) {
    let sec = null;
    root.querySelectorAll("h1, h2, h3").forEach((h) => {
      const txt = h.textContent.trim();
      let p = null;
      if (h.tagName !== "H3") {
        const hit = SECTIONS.find((s) => s.re.test(txt));
        if (hit) { sec = hit; p = hit.p; }
        else if (h.tagName === "H1") sec = null;
      } else if (sec) {
        const key = (txt.match(/^(P\d|Figure)/) || [])[1];
        const reg = key && REGIONS[sec.id + "|" + key];
        p = reg ? reg.para[0][0] : (sec.sub && key ? sec.sub[key] : null);
      }
      if (p) { h.dataset.page = p; h.appendChild(chip(p)); }
    });
  }
  function markWarnings(root) {
    root.querySelectorAll("li, p").forEach((el) => {
      const first = el.firstElementChild;
      if (first && first.tagName === "STRONG" && /^주의/.test(first.textContent)) el.classList.add("warn");
    });
  }

  guideEl.addEventListener("click", (e) => {
    const sel = window.getSelection && window.getSelection();
    if (sel && !sel.isCollapsed && sel.toString().trim()) return;
    const ref = e.target.closest(".ref");
    if (ref) {
      if (ref.dataset.rid) activate(ref.dataset.rid, null, "click");
      else goTo(+ref.dataset.page, { fromClick: true });
      return;
    }
    const item = e.target.closest(".item");
    if (item) { activate(item.dataset.rid, item, "click"); return; }
    const pg = e.target.closest(".pg");
    if (pg) goTo(+pg.dataset.page, { fromClick: true });
  });
  guidePane.addEventListener("scroll", () => {
    drawArrow();
    if (!followToggle.checked || narrow()) return;
    cancelAnimationFrame(followRaf);
    followRaf = requestAnimationFrame(followRead);
  });
  let followRaf = 0;
  // 읽는 선(창 위쪽 30%)에 걸린 항목을 따라간다.
  function followRead() {
    if (performance.now() < followHoldUntil) return;
    const gp = guidePane.getBoundingClientRect();
    const lineY = gp.top + gp.height * 0.3;
    let best = null;
    itemsByRid.forEach((item) => {
      if (item.tagName === "TR") return;
      const r = item.getBoundingClientRect();
      if (r.top <= lineY && r.bottom >= lineY) best = item;
    });
    if (!best || best === lastFollowed) return;
    lastFollowed = best;
    const reg = REGIONS[best.dataset.rid];
    if (reg && pageNodes.length && !regionVisible(reg.para[0])) {
      scrollPaperTo(regionTop(reg.para[0]) - paperPane.clientHeight * 0.18, true);
    }
  }
  let lastFollowed = null;

  let guideReady = false, pdfReady = false;
  function ready() {
    pdfReady = true;
    if (guideReady) buildHits();
  }

  Promise.all([
    fetch(BASE + "guide.md" + VQ, { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error(r.status); return r.text(); }),
    fetch(BASE + "regions.json" + VQ, { cache: "no-cache" }).then((r) => r.ok ? r.json() : {}).catch(() => ({})),
  ]).then(([md, regions]) => {
    REGIONS = regions;
    applyPages(regions._pages);
    guideEl.innerHTML = marked.parse(md, { gfm: true });
    guideEl.querySelectorAll("table").forEach((t) => {
      const w = document.createElement("div"); w.className = "tablewrap";
      t.replaceWith(w); w.appendChild(t);
    });
    markWarnings(guideEl);
    buildItems();
    annotateHeadings(guideEl);
    linkify(guideEl);
    guideReady = true;
    if (pdfReady) buildHits();
  }).catch(() => {
    guideEl.innerHTML = '<p class="loading">가이드를 불러오지 못했다. 새로고침해 보세요.</p>';
  });
})();
