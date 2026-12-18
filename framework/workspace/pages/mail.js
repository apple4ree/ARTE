"use strict";

const $ = (id) => document.getElementById(id);
const seoulTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const displayTime = (value) => seoulTime.format(new Date(value)).replaceAll("-", "/") + " KST";
let tasks = [];
let backgrounds = {};
let roots = new Map();
let selected;
let run = new URL(location.href).searchParams.get("run") || "";
const controller = new AbortController();
let loadError = "";
let connected = false;
const mobileLayout = matchMedia("(max-width:720px)");

function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value != null) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function sourceLink(label, url) {
  const link = el("a", label);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

const journalHeadings = [
  "기본정보",
  "작업 정보",
  "이슈 및 특이사항",
  "AI 구조적 활용 기록",
  "추적 요약",
];

// Rebuild the reading view using only formatting elements. Never insert
// GitHub's HTML, original attributes or embedded resources into the live DOM.
const formatting = new Set(
  ("p h1 h2 h3 h4 h5 h6 hr br ul ol li strong b em i del s blockquote " +
   "code pre kbd sub sup table thead tbody tfoot tr th td details summary dl dt dd").split(" "),
);

function readableBody(entry) {
  const box = el("div", null, "body");
  if (entry.html == null) {
    box.classList.add("plain");
    box.textContent = entry.content.replace(/^<!-- arte-(?:request|result|claim):[^>]+ -->\s*/gm, "");
    return box;
  }
  const template = document.createElement("template");
  template.innerHTML = entry.html;
  function copy(parent, source) {
    for (const node of source.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) {
        parent.append(node.data);
        continue;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      const tag = node.localName;
      if (["script","style","iframe","object","svg","math","template"].includes(tag)) continue;
      let target = parent;
      if (formatting.has(tag)) {
        target = el(tag);
        if (tag === "ol" && node.hasAttribute("start")) target.start = node.start;
      } else if (tag === "a" || tag === "img") {
        const href = node.getAttribute(tag === "a" ? "href" : "src") || "";
        const label = tag === "img" ? node.getAttribute("alt") || "첨부 이미지 보기" : "";
        if (tag === "img" && parent.tagName === "A") parent.append(label);
        else if (/^https?:\/\//i.test(href)) target = sourceLink(label, href);
        else if (label) parent.append(label);
      } else if (tag === "input" && node.type === "checkbox") {
        target = el("input");
        target.type = "checkbox";
        target.disabled = true;
        target.checked = node.checked;
      }
      if (target !== parent) parent.append(target);
      copy(target, node);
    }
  }
  copy(box, template.content);
  return box;
}

function requestName(task) {
  if (!task.run) return task.name;
  return task.strategy ? task.strategy + " 전략 결과 조회" : "저장 실험 전체 결과 조회";
}

// Extract only an explicit section from the request's own sanitized Markdown.
function requestParts(entry) {
  const body = readableBody(entry);
  const reason = el("div", null, "body");
  const heading = /^(요청 배경|요청 이유|요청 목적|요청 사유)$/;
  if (body.classList.contains("plain")) {
    const section = /^#{1,6} +(요청 배경|요청 이유|요청 목적|요청 사유)[ \t]*\n([\s\S]*?)(?=^#{1,6} |(?![\s\S]))/m.exec(body.textContent);
    if (section) {
      reason.textContent = section[2].trim();
      reason.classList.add("plain");
      body.textContent = body.textContent.replace(section[0], "").trim();
    }
  } else {
    const start = [...body.children].find(n => /^H[1-6]$/.test(n.tagName) && heading.test(n.textContent.trim()));
    if (start) {
      while (start.nextSibling && !/^H[1-6]$/.test(start.nextSibling.nodeName))
        reason.append(start.nextSibling);
      start.remove();
    }
    const first = body.firstElementChild;
    if (first && /^H[1-6]$/.test(first.tagName) &&
        /^(요청|요청 내용|개선 요청|개선할 부분과 원하는 동작)$/.test(first.textContent.trim()))
      first.remove();
  }
  return { body, reason };
}

function commandFields(task) {
  const entry = task.request;
  if (task.run) return [
    ["요청", "저장된 실험 결과를 조회해 주세요."],
    ["실험 ID", task.run],
    ["대상 전략", task.strategy || "전체 전략"],
  ];
  if (!entry.content.startsWith("/arte backtest\n")) return null;
  try {
    const spec = JSON.parse(entry.content.slice("/arte backtest\n".length));
    if (!spec.run || !spec.strategy || !Array.isArray(spec.symbols) || !Array.isArray(spec.dates)) return null;
    return [
      ["요청", "지정한 종목과 날짜에 전략을 재생해 주세요."],
      ["실험 ID", spec.run],
      ["전략", spec.strategy],
      ["종목 코드", spec.symbols.join(", ")],
      ["거래일", spec.dates.map(d => String(d).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1/$2/$3")).join(", ")],
    ];
  } catch {
    return null;
  }
}

function showRequest(detail, task) {
  const { body, reason } = requestParts(task.request);
  const fields = commandFields(task);
  const background = el("section", null, "background");
  const title = el("h3", "요청 배경");
  if (!reason.textContent.trim() || /^_?No response_?$/.test(reason.textContent.trim())) {
    const note = backgrounds[task.id];
    const purpose = fields && !task.run && /^백테스트\s*·\s*(.+)$/.exec(task.issue.title)?.[1]?.trim();
    if (note) title.append(el("small", "기존 기록 요약"));
    else if (purpose) title.append(el("small", "요청 제목"));
    reason.textContent = note || purpose || "요청자가 별도로 작성한 배경이 없습니다.";
  }
  background.append(title, reason);
  detail.append(background, el("h3", "요청 내용"));
  if (fields) {
    const list = el("dl", null, "request-fields");
    for (const [label, value] of fields) list.append(el("dt", label), el("dd", value));
    const raw = el("details");
    raw.append(el("summary", "접수 명령 원문"), el("pre", task.request.content));
    detail.append(list, raw);
  } else {
    if (!body.textContent.trim() && !body.querySelector("a")) body.append("요청 내용이 비어 있습니다.");
    detail.append(body);
  }
}

function journalSections(entry) {
  const body = readableBody(entry);
  const headings = [...body.querySelectorAll(":scope > h4")];
  if (headings.length !== journalHeadings.length ||
      !headings.every((h, i) => h.textContent.trim() === (i + 1) + ". " + journalHeadings[i]))
    return null;
  return headings.map(h => {
    const section = el("div", null, "body");
    while (h.nextSibling && h.nextSibling.nodeName !== "H4")
      section.append(h.nextSibling);
    return section;
  });
}

const labelNames = new Map([
  ["arte-inbox", "작업 요청"],
  ["arte-journal", "작업 일지"],
  ["arte-backtest", "백테스트"],
  ["enhancement", "기능 개선"],
]);

function requestState(issue) {
  if (!issue.closedAt) return "진행 가능";
  if (issue.reason === "completed") return "처리 완료";
  if (issue.reason === "not_planned") return "진행하지 않음";
  if (issue.reason === "duplicate") return "중복 요청";
  return "처리 종료";
}

async function copyJournal(task, button) {
  try {
    const response = await fetch("journal-template.md", {
      credentials: "omit",
      redirect: "error",
    });
    if (!response.ok) throw Error();
    const values = {
      date: new Date().toISOString().slice(0, 10),
      task: task.name,
      origin: task.request.url,
      tags:
        task.issue.labels.nodes.map((label) => label.name).join(", ") ||
        "미기록",
      actors: task.author + " / [담당자]",
      summary: "[한 줄 요약]",
      category: "[분류 / 항목]",
      progress: "[작업 순서와 실제 수행 내용]",
      output: "[결과물과 확인 결과]",
      references: "- [관련 PR·커밋·문서·결과물의 GitHub 링크]",
      symptom: "[관찰한 현상]",
      cause: "[확인한 원인 또는 원인 미확인]",
      action: "[조치와 확인 결과]",
      followup: "[남은 확인 사항]",
      tools: "[실제 사용한 도구]",
      skills: "[사용한 Skill]",
      agents: "[담당 Agent와 역할 분담]",
      prompt: "[공유 가능한 작업 프롬프트 또는 링크]",
      decision: "[선택한 변경 범위와 그 근거를 한 문장으로]",
      mcp: "[사용한 MCP]",
      libraries: "[사용 라이브러리]",
      gap: "[보완할 부분]",
      improvement: "[개선할 부분]",
      trace: "[이전 결정 → 확인한 결과 → 남은 일. 관련 커밋·PR 등 근거 링크]",
    };
    const template = await response.text();
    const body = template.replace(/\$(\w+)/g, (_, key) => values[key]);
    const draft =
      "### 작업 일지\n<!-- arte-request:" + task.id + " -->\n\n" + body;
    try {
      await navigator.clipboard.writeText(draft);
      button.textContent = "복사됨 · GitHub 댓글에 붙여넣기";
    } catch {
      const input = $("journal-draft") || document.createElement("textarea");
      input.id = "journal-draft";
      input.setAttribute("aria-label", "복사할 작업 일지 양식");
      input.readOnly = true;
      input.value = draft;
      button.after(input);
      input.select();
      button.textContent = "선택된 양식을 복사하세요";
    }
  } catch {
    button.textContent = "복사 실패 · 다시 시도";
  }
}

function journalActions(detail, task) {
  const compose = el("button", "이 요청의 일지 양식 복사");
  compose.onclick = () => copyJournal(task, compose);
  const write = el("details");
  write.append(
    el("summary", "일지 작성"),
    compose,
    " ",
    sourceLink("GitHub에 일지 작성 ↗", task.issue.url + "#new_comment_field"),
  );
  detail.append(write);
}

function showJournal(detail, task) {
  const entry = task.latestJournal;
  detail.append(el("h3", "최근 작업 일지"));
  const sections = journalSections(entry);
  if (!sections) {
    detail.append(readableBody(entry), sourceLink("일지 원문 ↗", entry.url));
    return;
  }
  for (const [i, content] of sections.entries()) {
    const section = el("details");
    section.open = i === 4;
    section.append(
      el("summary", i + 1 + ". " + journalHeadings[i]),
      content,
    );
    detail.append(section);
  }
  detail.append(sourceLink("일지 원문 ↗", entry.url));
}

function indexIssues() {
  roots = new Map(tasks.filter((t) => t.id === t.issue.id).map((t) => [t.id, t]));
  for (const root of roots.values()) {
    root.children = [];
    root.prior = priorNumbers(root.issue);
  }
  for (const root of roots.values())
    roots.get(root.issue.parent?.id)?.children.push(root);

  for (const task of tasks) {
    if (!task.latestJournal) continue;
    let root = roots.get(task.issue.id);
    while (root) {
      if (root.children.length && (!root.groupJournal || root.groupJournal.time < task.latestJournal.time))
        root.groupJournal = task.latestJournal;
      root = roots.get(root.issue.parent?.id);
    }
  }
}

function lastJournal(task) {
  return task.groupJournal || task.latestJournal;
}

function relatedLink(issue, view) {
  const root = roots.get(issue.id);
  const title = "#" + issue.number + " " + issue.title;
  if (!root) return sourceLink(title + " ↗", issue.url);
  return taskLink(root, view === "journal" && !lastJournal(root) ? "inbox" : view, title);
}

function showRelations(detail, task, view) {
  const { issue } = task;
  const children = roots.get(issue.id)?.children || [];
  const box = el("section", null, "relations");
  const ancestors = [];
  let parent = issue.parent;
  while (parent) {
    ancestors.unshift(relatedLink(parent, view));
    parent = roots.get(parent.id)?.issue.parent;
  }
  if (ancestors.length) {
    const path = el("p", "상위 요청");
    for (const link of ancestors) path.append(" › ", link);
    box.append(path);
  }
  if (issue.subIssuesSummary.total) {
    const group = el("div");
    const { completed, total } = issue.subIssuesSummary;
    const progress = el("progress");
    progress.max = total;
    progress.value = completed;
    progress.setAttribute("aria-label", "종료된 하위 작업");
    group.append(el("strong", "하위 작업 " + total + "개 중 " + completed + "개 종료"), progress);
    const list = el("ul");
    for (const child of children) {
      const item = el("li");
      item.append(relatedLink(child.issue, view));
      list.append(item);
    }
    group.append(list);
    if (children.length < issue.subIssuesSummary.total)
      group.append(sourceLink("GitHub에서 전체 하위 작업 보기 ↗", issue.url));
    box.append(group);
  }
  if (box.childElementCount) detail.append(box);
}

function groupTimeline(task) {
  const events = [...task.thread];
  const pending = [...task.children];
  while (pending.length) {
    const child = pending.pop();
    events.push(...child.thread.filter((event) => event.isJournal));
    pending.push(...child.children);
  }
  return events.sort((a, b) => a.time.localeCompare(b.time) || a.issueNumber - b.issueNumber);
}

// Match the same explicit predecessor field as workspace/journal.py.
// A mention in a comment or in a list of references is not a dependency.
function priorNumbers(issue) {
  const text = (issue.body || "").replace(/\r\n/g, "\n");
  const sections = [
    ...text.matchAll(/^### 선행 Issue[ \t]*\n([\s\S]*?)(?=^#{1,6} |(?![\s\S]))/gm),
    ...text.matchAll(/^선행 Issue[ \t]*[:：][ \t]*(.*)$/gm),
  ];
  const numbers = new Set();
  for (const [, section] of sections) {
    const ref = /(?<![\w/#-])(?:https:\/\/github\.com\/apple4ree\/ARTE\/issues\/|(?:apple4ree\/ARTE)?#)([1-9]\d{0,8})\b/gi;
    for (const [, n] of section.matchAll(ref)) {
      if (+n !== issue.number) numbers.add(+n);
    }
  }
  return numbers;
}

function taskLink(task, view, label) {
  const link = el("a", label);
  link.href = "#" + view + "/" + task.issue.number + "/" + task.ordinal;
  return link;
}

function traceRelations(detail, task) {
  const box = el("div", null, "trace-links");
  const group = (label, links) => {
    if (!links.length) return;
    const line = el("div");
    line.append(el("strong", label), ...links);
    box.append(line);
  };
  const root = roots.get(task.issue.id) || task;
  root.prior ??= priorNumbers(task.issue);
  const prior = root.prior;
  const previous = el("div");
  function predecessors() {
    previous.replaceChildren();
    if (!prior.size) return;
    previous.append(el("strong", "이전 작업"));
    for (const number of prior) {
      const root = [...roots.values()].find(t => t.issue.number === number);
      previous.append(root ? taskLink(root,"trace","#" + number + " " + root.name)
        : sourceLink("#" + number + " ↗", "https://github.com/apple4ree/ARTE/issues/" + number));
    }
  }
  predecessors();
  box.append(previous);
  if (task.issue.blockedBy && !root.dependenciesLoaded) {
    root.dependencies ??= publicRows("issues/" + task.issue.number + "/dependencies/blocked_by", controller.signal);
    root.dependencies.then(rows => {
        for (const row of rows)
          if (row.repository_url === "https://api.github.com/repos/apple4ree/ARTE") prior.add(row.number);
        root.dependenciesLoaded = true;
        predecessors();
      }).catch(() => {
        root.dependencies = null;
        previous.append(sourceLink("GitHub에서 선행 요청 확인 ↗", task.issue.url));
      });
  }
  group("이어진 작업", [...roots.values()].filter(t => t.prior.has(task.issue.number))
    .map(t => taskLink(t, "trace", "#" + t.issue.number + " " + t.name)));
  group("같은 글의 다른 요청", tasks.filter(t => t.issue.id === task.issue.id && t.id !== task.id)
    .map(t => taskLink(t, "trace", "요청 " + t.ordinal + " · " + t.name)));
  detail.append(box);
}

function traceEvents(task) {
  const events = [...task.messages];
  const pending = [...(task.children || [])];
  const addClose = issue => {
    if (!issue.closedAt) return;
    events.push({
      time: issue.closedAt, issueNumber: issue.number, url: issue.url,
      stage: "요청 종료", summary: "#" + issue.number + " · " + requestState(issue), closed: true,
    });
  };
  addClose(task.issue);
  while (pending.length) {
    const child = pending.pop();
    events.push(...child.thread);
    addClose(child.issue);
    pending.push(...child.children);
  }
  return events.sort((a, b) => a.time.localeCompare(b.time) || a.issueNumber - b.issueNumber);
}

function artifactLinks(body) {
  const links = new Map();
  for (const a of body.querySelectorAll("a[href]")) {
    const match = /^https:\/\/github\.com\/apple4ree\/(ARTE(?:-workspace)?)\/(pull|commit)\/(\d+|[a-f\d]{7,40})(?=[/?#]|$)/i.exec(a.href);
    if (!match) continue;
    const [, repo, type, id] = match;
    const name = (repo.endsWith("-workspace") ? "Pages " : "") +
      (type === "pull" ? "PR #" + id : "커밋 " + id.slice(0,7));
    links.set(name, sourceLink(name + " ↗", match[0]));
  }
  return [...links.values()];
}

function showTrace(detail, task) {
  traceRelations(detail, task);
  const entries = task.trace;
  const heading = el("div", null, "section-heading");
  heading.append(el("h3", "작업 경로 · " + entries.length + "건"));
  const jump = el("button", "최근 기록으로 ↓");
  jump.onclick = () => list.lastElementChild.focus();
  heading.append(jump);
  detail.append(heading);
  if (task.children?.length) detail.append(el("p", "하위 작업의 기록도 시간순으로 표시해요.", "sub"));
  const strip = el("nav", null, "trace-steps");
  strip.setAttribute("aria-label", "작업 단계로 이동");
  const list = el("ol", null, "trace");
  let lastStage, step, repetitions;
  for (const event of entries) {
    const item = el("li");
    item.tabIndex = -1;
    if (lastStage !== event.stage) {
      lastStage = event.stage;
      repetitions = 1;
      step = el("button", event.stage);
      step.onclick = () => {
        item.focus({preventScroll: true});
        item.scrollIntoView({block:"start"});
      };
      if (strip.childElementCount) strip.append(el("span", "→"));
      strip.append(step);
    } else {
      step.textContent = event.stage + " " + (++repetitions) + "건";
    }
    const child = event.issueNumber !== task.issue.number;
    const meta = el("div", null, "trace-meta");
    const time = el("time", displayTime(event.time));
    time.dateTime = event.time;
    meta.append(el("strong", event.stage), time);
    if (event.author) meta.append(el("span", event.author));
    item.append(meta);
    if (child) {
      const target = tasks.find(t => t.issue.number === event.issueNumber && t.ordinal === (event.ordinal || 1));
      if (target) item.append(taskLink(target, "trace", "#" + event.issueNumber + " " + target.name));
    }
    if (event.title && event.title !== task.name) item.append(el("h4", event.title));
    if (event.summary) item.append(el("p", event.summary));
    const actions = el("div", null, "trace-actions");
    if (!event.closed) {
      const body = readableBody(event);
      if (!event.summary) {
        const text = body.querySelector("p")?.textContent?.trim();
        if (text && !text.startsWith("/arte ")) {
          item.append(el("p", text.length > 140 ? text.slice(0,140) + "…" : text));
        }
      }
      const expanded = el("details");
      expanded.append(el("summary", "본문 보기"), body);
      item.append(expanded);
      actions.append(...artifactLinks(body));
    }
    actions.append(sourceLink("GitHub 원문 ↗", event.url));
    item.append(actions);
    list.append(item);
  }
  detail.append(strip, list);
}

function matchesRun(task, inbox) {
  if (!run || task.run === run) return true;
  if (!/^[a-zA-Z0-9_-]+$/.test(run)) return false;
  const name = new RegExp("(^|[^a-zA-Z0-9_-])" + run + "($|[^a-zA-Z0-9_-])");
  return inbox ? name.test(task.request.content) : task.messages.some(m => name.test(m.content));
}

function requestedTask() {
  const match = /^#(?:inbox|journal|trace)\/(\d+)(?:\/(\d+))?$/.exec(location.hash);
  if (!match) return null;
  const number = Number(match[1]);
  const ordinal = Number(match[2] || 1);
  return { number, ordinal, target: tasks.find(t => t.issue.number === number && t.ordinal === ordinal) };
}

function openRoute() {
  const match = requestedTask();
  if (match && connected) {
    const target = match.target;
    if (target) {
      $("search").value = "";
      if ($("issue-state").value !== (target.issue.closedAt ? "closed" : "open"))
        $("issue-state").value = "";
      if (!matchesRun(target, location.hash.startsWith("#inbox"))) clearRun();
    }
  }
  draw();
  if (match && connected) {
    focusMobileDetail();
    if (innerWidth > 720 && $("detail").getBoundingClientRect().top < 0)
      $("detail").scrollIntoView({block:"start"});
  }
}

function focusMobileDetail() {
  if (!mobileLayout.matches || !$("back-list").getClientRects().length) return;
  $("back-list").focus({ preventScroll: true });
  document.querySelector(".toolbar").scrollIntoView({ block: "nearest" });
}

function draw() {
  const views = { inbox: "작업 요청함", journal: "작업 일지", trace: "작업 경로" };
  const key = location.hash.slice(1).split("/")[0];
  const view = Object.hasOwn(views, key) ? key : "inbox";
  const inbox = view === "inbox";
  const journal = view === "journal";
  $("search").placeholder = inbox ? "제목, #번호, 요청 내용 검색" : "제목, #번호, 기록 검색";
  const trace = view === "trace";
  for (const name of Object.keys(views)) {
    const link = $(name + "-tab");
    if (name === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = views[view] + " · 협업 게시판 · ARTE";
  $("list-heading").textContent = journal ? "작업별 일지" : trace ? "요청별 작업 경로" : "요청 목록";
  $("clear-run").hidden = !run;
  $("clear-run").textContent = run + " 필터 해제 ×";
  const search = $("search").value.trim().toLowerCase();
  const issueNumber = /^#(\d+)$/.exec(search)?.[1];
  const state = $("issue-state").value;
  const visible = tasks.filter(
    (t) =>
      (!journal || lastJournal(t)) &&
      (!state || state === (t.issue.closedAt ? "closed" : "open")) &&
      matchesRun(t, inbox) &&
      (!issueNumber || String(t.issue.number) === issueNumber) &&
      [
        t.issue.title,
        inbox ? requestName(t) : t.name,
        "#" + t.issue.number,
        t.author,
        t.run,
        t.strategy,
        ...(inbox ? [t.request.content, backgrounds[t.id]] :
          [t.status, ...t.messages.flatMap(e => [e.title, e.summary, e.stage])]),
        requestState(t.issue),
        ...t.issue.labels.nodes.filter(l => !inbox || l.name !== "arte-journal").flatMap(l => [l.name, labelNames.get(l.name)]),
      ]
        .join(" ")
        .toLowerCase()
        .includes(search),
  );
  if (trace) {
    for (const task of visible) task.trace = traceEvents(task);
    visible.sort((a, b) => b.trace.at(-1).time.localeCompare(a.trace.at(-1).time));
  }
  if (journal)
    visible.sort((a, b) => lastJournal(b).time.localeCompare(lastJournal(a).time));
  const route = requestedTask();
  selected = route ? route.target : visible.find(t => t.id === selected?.id) || visible[0];
  for (const name of Object.keys(views)) {
    $(name + "-tab").href = "#" + name + (selected && name !== view &&
      (!mobileLayout.matches || location.hash.includes("/"))
      ? "/" + selected.issue.number + "/" + selected.ordinal : "");
  }
  document.querySelector(".panes").dataset.view = connected && route ? "detail" : "list";
  $("list").replaceChildren();
  $("detail").hidden = !connected;
  $("search").disabled = $("issue-state").disabled = !connected;
  if (connected) $("list-heading").textContent += " · " + visible.length;
  $("detail").replaceChildren();
  if (!visible.length && !(connected && route)) {
    const name = journal ? "일지" : "요청";
    const message = connected
      ? (journal ? "표시할 작업 일지가 없습니다." : "표시할 요청이 없습니다.")
      : loadError || "작업 불러오는 중…";
    $("list").append(el("p", message, "empty"));
    if (loadError) {
      const retry = el("button", "다시 시도");
      retry.onclick = refresh;
      $("list").append(retry);
    }
    if (connected)
      $("detail").append(el("p", name + " 목록이 비어 있습니다.", "empty"));
    return;
  }
  for (const t of visible) {
    const row = el("button", null, "row");
    if (t === selected) row.setAttribute("aria-current", "true");
    const entry = lastJournal(t);
    const meta = el("span", null, "meta");
    const updated = journal ? entry.time : trace ? t.trace.at(-1).time : t.request.time;
    const timestamp = el("time", displayTime(updated).slice(0, 16));
    timestamp.dateTime = updated;
    timestamp.title = displayTime(updated);
    meta.append(el("span", requestState(t.issue), t.issue.closedAt ? "state closed" : "state"), timestamp);
    row.append(
      meta,
      el("strong", inbox ? requestName(t) : t.name),
      el(
        "small",
        "#" +
          t.issue.number +
          (inbox ? (t.ordinal > 1 ? " · 후속 요청 " + t.ordinal : "") : " · 요청 " + t.ordinal) +
          " · " +
          (journal ? entry.author : t.author) +
          (t.run
            ? " · " + [t.run, t.strategy].filter(Boolean).join(" / ")
            : ""),
      ),
    );
    if (trace) {
      row.append(el("small", "기록 " + t.trace.length + "건 · 최근 " + t.trace.at(-1).stage));
    }
    if (journal && entry.summary) row.append(el("small", entry.summary));
    row.onclick = () => {
      selected = t;
      const route = "#" + view + "/" + t.issue.number + "/" + t.ordinal;
      const mobile = mobileLayout.matches;
      if (mobile) history.pushState(null, "", route);
      else history.replaceState(null, "", route);
      draw();
      if (mobile)
        focusMobileDetail();
      else {
        if ($("detail").getBoundingClientRect().top < 0) $("detail").scrollIntoView({block:"start"});
        $("list")
          .querySelector("[aria-current]")
          ?.focus({ preventScroll: true });
      }
    };
    $("list").append(row);
  }
  const t = selected;
  const detail = $("detail");
  if (!t) {
    detail.append(el("p", "#" + route.number + "의 요청 " + route.ordinal + "번을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.", "empty"),
      sourceLink("GitHub에서 확인 ↗", "https://github.com/apple4ree/ARTE/issues/" + route.number));
    return;
  }
  detail.append(el("h2", inbox ? requestName(t) : t.name));
  const byline = el(
    "p",
    "#" +
      t.issue.number +
      (inbox ? " · " + displayTime(t.request.time) : " · 요청 " + t.ordinal) +
      " · " +
      t.author +
      " · " +
      requestState(t.issue),
    "sub",
  );
  byline.append(sourceLink("GitHub 원문 ↗", t.request.url));
  detail.append(byline);
  if (inbox) {
    showRequest(detail, t);
    showRelations(detail, t, view);
    return;
  }
  showRelations(detail, t, view);
  if (trace) {
    showTrace(detail, t);
    return;
  }
  if (!lastJournal(t)) {
    detail.append(el("p", "아직 이 요청에 연결된 작업 일지가 없습니다.", "empty"));
    journalActions(detail, t);
    return;
  }
  const grouped = Boolean(t.children?.length);
  if (t.latestJournal) showJournal(detail, t);
  const events = el("ol", null, "events journal");
  const historyEvents = grouped ? groupTimeline(t) : t.thread;
  for (const event of historyEvents) {
    const item = el("li");
    const stamp = el("time", displayTime(event.time));
    stamp.dateTime = event.time;
    item.append(
      el(
        "strong",
        (grouped ? "#" + event.issueNumber + " · " : "") +
        (event.ordinal ? "요청 " + event.ordinal + " · " : "") +
          event.stage,
      ),
      stamp,
    );
    const body = readableBody(event);
    if (grouped && event.issueNumber !== t.issue.number) {
      const link = el("a", "하위 작업 일지 열기");
      link.href = "#journal/" + event.issueNumber + "/" + event.ordinal;
      item.append(" · ", link);
    }
    if (event.summary)
      item.append(el("p", event.summary));
    const expandable = el("details");
    expandable.append(el("summary", event.author + " · 본문 보기"), body);
    item.append(expandable, sourceLink("GitHub 기록 ↗", event.url));
    events.append(item);
  }
  if (t.latestJournal) {
    const history = el("details");
    history.append(el("summary", grouped ? "전체 작업 순서 · 하위 작업 포함" : "전체 작업 순서"), events);
    detail.append(history);
  } else detail.append(events);
  journalActions(detail, t);
}

async function refresh() {
  loadError = "";
  $("list").setAttribute("aria-busy", "true");
  draw();
  try {
    const [result, notes] = await Promise.all([
      readTasks(controller.signal),
      fetch("request-backgrounds.json?v=20261218g")
        .then(r => r.ok ? r.json() : {}).catch(() => ({})),
    ]);
    tasks = result.tasks;
    backgrounds = notes;
    indexIssues();
    connected = true;
  } catch (error) {
    loadError = error instanceof TypeError ? "GitHub 연결을 확인해 주세요." : error.message;
  }
  $("list").setAttribute("aria-busy", "false");
  openRoute();
}

$("back-list").onclick = () => {
  changeFilter();
  $("list").querySelector("[aria-current]")?.focus();
};
function changeFilter() {
  if (location.hash.includes("/")) history.replaceState(null, "", location.hash.split("/")[0]);
  draw();
}
$("search").oninput = changeFilter;
$("issue-state").onchange = changeFilter;
function clearRun() {
  run = "";
  const url = new URL(location.href);
  url.searchParams.delete("run");
  history.replaceState(null, "", url);
}
$("clear-run").onclick = () => {
  clearRun();
  draw();
};

mobileLayout.addEventListener("change", draw);
window.addEventListener("hashchange", openRoute);
refresh();
