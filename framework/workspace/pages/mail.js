"use strict";

const $ = (id) => document.getElementById(id);
const fields = "id body author{login} lastEditedAt createdAt url";
const pageInfo = "pageInfo{hasNextPage endCursor}";
const comments = `comments(first:50,after:$cursor){${pageInfo} nodes{${fields}}}`;
const repository = 'repository(owner:"apple4ree",name:"ARTE")';
const issueQuery = `query($cursor:String){${repository}{issues(first:50,after:$cursor){
  ${pageInfo} nodes{${fields} number title closedAt labels(first:100){nodes{name}}
  milestone{number title url} parent{id number title url} subIssuesSummary{total completed}
  comments(first:50){${pageInfo} nodes{${fields}}}}}}}`;
const commentQuery = `query($number:Int!,$cursor:String){${repository}{issue(number:$number){${comments}}}}`;
const segment = "[A-Za-z0-9_-][A-Za-z0-9._-]*";
const command = new RegExp(
  "^/arte result (" +
    segment +
    "(?:/" +
    segment +
    ")*)(?: (" +
    segment +
    "))?(?:\\n\\n요청 ID [0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})?$",
);
const localTime = new Intl.DateTimeFormat("sv-SE", {
  year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const displayTime = (value) => localTime.format(new Date(value)).replaceAll("-", "/");
let token = "";
let tasks = [];
let roots = new Map();
let selected;
let run = new URL(location.href).searchParams.get("run") || "";
let controller;
let connected = false;

function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value != null) node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function query(document, variables, signal) {
  const response = await fetch("https://api.github.com/graphql", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ query: document, variables }),
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
    referrerPolicy: "no-referrer",
    signal,
  });
  if (response.status === 401)
    throw Error("토큰이 만료되었거나 유효하지 않습니다.");
  if (!response.ok)
    throw Error(
      "GitHub 조회 오류 (" +
        response.status +
        "). 토큰 권한과 호출 한도를 확인하세요.",
    );
  const result = await response.json();
  if (result.errors || !result.data?.repository)
    throw Error(
      "ARTE Issue를 읽지 못했습니다. 저장소 선택, Issues 읽기 권한과 GitHub 호출 한도를 확인하세요.",
    );
  return result.data.repository;
}

async function readTasks(signal) {
  const result = [];
  let cursor = null;
  do {
    const { issues } = await query(issueQuery, { cursor }, signal);
    for (const issue of issues.nodes) {
      let page = issue.comments;
      const messages = [...page.nodes];
      while (page.pageInfo.hasNextPage) {
        const more = await query(
          commentQuery,
          { number: issue.number, cursor: page.pageInfo.endCursor },
          signal,
        );
        page = more.issue.comments;
        messages.push(...page.nodes);
      }
      result.push(...threadTasks(issue, messages));
    }
    cursor = issues.pageInfo.hasNextPage ? issues.pageInfo.endCursor : null;
  } while (cursor);
  return result.sort((a, b) => b.updated.localeCompare(a.updated));
}

function threadTasks(issue, comments) {
  const records = [issue, ...comments].sort((a, b) =>
    a.createdAt.localeCompare(b.createdAt),
  );
  const labeled = issue.labels.nodes.some((v) =>
    ["arte-inbox", "arte-journal", "arte-backtest"].includes(v.name),
  );
  const thread = [];
  const requests = new Map();
  let latest;
  for (const record of records) {
    const body = (record.body || "").replace(/\r\n/g, "\n").trim();
    const author = record.author?.login || "삭제된 계정";
    const marker =
      author === "apple4ree" &&
      /^<!-- arte-(claim|result):([^\s>]+) -->\n/.exec(body);
    const match = command.exec(body);
    let target = marker && requests.get(marker[2]);
    let stage;
    let content = body;
    let summary = "";
    if (target) {
      content = body.slice(marker[0].length);
      if (marker[1] === "claim") stage = "Agent 인수";
      else if (content.includes("\n\n백테스트 완료\n")) stage = "백테스트 완료";
      else if (content.includes("\n\n백테스트 확인 필요\n")) stage = "확인 필요";
      else if (/\n\n조회 실패(?:\n|$)/.test(content)) stage = "조회 실패";
      else if (/\n\n접수 충돌 ·/.test(content)) stage = "접수 충돌";
      else if (/\n\n이미 회신한 요청입니다\./.test(content))
        stage = "기존 회신 연결";
      else if (/\n\n개선 PR 제출 · 테스트 통과\n/.test(content)) stage = "PR 테스트 통과";
      else if (/\n\n개선 (요청|PR|브랜치)/.test(content)) stage = "확인 필요";
      else stage = "Agent 회신";
      summary =
        /^(?:\*\*작업 요약\*\*|- 요약) · (.+)$/m.exec(content)?.[1] || "";
      target.status = stage;
    } else if (match || (record === issue &&
      (labeled || issue.parent || issue.milestone || issue.subIssuesSummary.total))) {
      stage = requests.size ? "후속 요청" : "요청 등록";
      target = {
        id: record.id,
        issue,
        name:
          record === issue
            ? issue.title
            : match[1] + " / " + (match[2] || "실험 전체") + " 조회",
        author,
        run: match?.[1] || "",
        strategy: match?.[2] || "",
        ordinal: requests.size + 1,
        status: match && record.lastEditedAt ? "편집된 요청" : "등록됨",
        messages: [],
        thread,
        updated: record.createdAt,
      };
      requests.set(record.id, target);
      latest = target;
      if (target.run)
        summary = [target.run, target.strategy || "실험 전체"].join(" · ");
    } else if (body.startsWith("### 작업 일지\n")) {
      stage = "작업 일지";
      summary = /^(?:\*\*작업 요약\*\*|- 요약) · (.+)$/m.exec(body)?.[1] || "";
      const link = /^<!-- arte-request:([^\s>]+) -->$/m.exec(body);
      target = link ? requests.get(link[1]) : requests.get(issue.id) || latest;
    } else {
      stage = record === issue ? "Issue 생성" : "댓글";
      target = latest;
    }
    const event = {
      issueNumber: issue.number,
      stage,
      isJournal: Boolean(
        target && (marker?.[1] === "result" || stage === "작업 일지"),
      ),
      author,
      content,
      summary,
      url: record.url,
      time: record.createdAt,
      ordinal: target?.ordinal,
    };
    thread.push(event);
    if (target) {
      target.messages.push(event);
      if (event.isJournal) target.latestJournal = event;
      target.updated = record.createdAt;
    }
  }
  const issueTask = requests.get(issue.id);
  if (issueTask && !issueTask.run && issue.closedAt) {
    issueTask.status = "Issue 종료";
    if (issueTask.updated < issue.closedAt) issueTask.updated = issue.closedAt;
  }
  return Array.from(requests.values());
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

function journalSections(content) {
  const blocks = content.split(/^#### [1-5]\. (.+)\n/gm);
  if (
    blocks.length !== 11 ||
    !journalHeadings.every((name, i) => blocks[i * 2 + 1] === name)
  )
    return null;
  return journalHeadings.map((_, i) => blocks[i * 2 + 2].trim());
}

function journalText(text) {
  const box = el("div", null, "body");
  // GitHub 본문은 텍스트로 표시하고 HTTP(S) Markdown 링크만 활성화한다.
  for (const part of text.split(/(\[[^\]\n]+\]\(https?:\/\/[^\s)]+\))/g)) {
    const link = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/.exec(part);
    box.append(
      link ? sourceLink(link[1], link[2]) : document.createTextNode(part),
    );
  }
  return box;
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
      origin: task.messages[0].url,
      tags:
        task.issue.labels.nodes.map((label) => label.name).join(", ") ||
        "미기록",
      actors: task.author + " / [담당자]",
      summary: "[한 줄 요약]",
      category: "[분류 / 항목]",
      progress: "[작업 순서와 실제 수행 내용]",
      output: "[결과물과 확인 결과]",
      references: "- [코드·문서·결과 링크]",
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
      button.textContent = "복사됨 · Issue 댓글에 붙여넣기";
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
  detail.append(
    compose,
    document.createTextNode(" "),
    sourceLink("Issue에 작성 ↗", task.issue.url + "#new_comment_field"),
  );
}

function showJournal(detail, task) {
  const entry = task.latestJournal;
  const heading = el("div", null, "section-heading");
  const jump = el("button", "작업 순서 보기 ↓");
  jump.onclick = () => $("timeline-heading").focus();
  heading.append(el("h3", "최근 작업 일지"), jump);
  detail.append(heading);
  const sections = journalSections(entry.content) || [
    `- 기록 시각 · ${displayTime(entry.time)}\n- 할당된 업무 · ${task.name}\n- 업무 태그 (현재) · ${task.issue.labels.nodes.map((l) => l.name).join(", ") || "없음"}\n- 요약 · ${entry.summary || "미기록"}`,
    entry.content,
    "미기록",
    "미기록",
    entry.summary || "미기록",
  ];
  for (const [i, content] of sections.entries()) {
    const section = el("details");
    section.open = i === 4;
    section.append(
      el("summary", i + 1 + ". " + journalHeadings[i]),
      journalText(content),
    );
    detail.append(section);
  }
  detail.append(sourceLink("일지 원문 ↗", entry.url));
}

function indexIssues() {
  roots = new Map(tasks.filter((t) => t.id === t.issue.id).map((t) => [t.id, t]));
  for (const root of roots.values()) root.children = [];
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
  const select = $("milestone");
  const previous = select.value;
  const milestones = new Map();
  for (const { issue } of tasks) {
    if (issue.milestone) milestones.set(issue.milestone.number, issue.milestone.title);
  }
  select.replaceChildren(new Option("전체 마일스톤", ""), new Option("미지정", "none"));
  for (const [number, title] of [...milestones].sort((a, b) => a[1].localeCompare(b[1], "ko")))
    select.add(new Option(title, String(number)));
  if ([...select.options].some((o) => o.value === previous)) select.value = previous;
}

function lastJournal(task) {
  return task.groupJournal || task.latestJournal;
}

function relatedLink(issue, journal) {
  const root = roots.get(issue.id);
  const title = "#" + issue.number + " " + issue.title;
  if (!root) return sourceLink(title + " ↗", issue.url);
  const link = el("a", title);
  link.href = "#" + (journal && lastJournal(root) ? "journal" : "inbox") + "/" + issue.number;
  return link;
}

function showRelations(detail, task, journal) {
  const { issue } = task;
  const children = roots.get(issue.id)?.children || [];
  const box = el("section", null, "relations");
  if (issue.milestone) box.append(sourceLink("마일스톤 · " + issue.milestone.title, issue.milestone.url));
  const ancestors = [];
  let parent = issue.parent;
  while (parent) {
    ancestors.unshift(relatedLink(parent, journal));
    parent = roots.get(parent.id)?.issue.parent;
  }
  if (ancestors.length) {
    const path = el("p", "상위 이슈");
    for (const link of ancestors) path.append(" › ", link);
    box.append(path);
  }
  if (issue.subIssuesSummary.total) {
    const group = el("div");
    const { completed, total } = issue.subIssuesSummary;
    const progress = el("progress");
    progress.max = total;
    progress.value = completed;
    progress.setAttribute("aria-label", "닫힌 하위 이슈");
    group.append(el("strong", "하위 이슈 · " + completed + "/" + total + " 닫힘"), progress);
    const list = el("ul");
    for (const child of children) {
      const item = el("li");
      item.append(relatedLink(child.issue, journal));
      list.append(item);
    }
    group.append(list);
    if (children.length < issue.subIssuesSummary.total)
      group.append(sourceLink("GitHub에서 전체 하위 이슈 보기 ↗", issue.url));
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

function openRoute() {
  const match = /^#(?:inbox|journal)\/(\d+)(?:\/(\d+))?$/.exec(location.hash);
  if (match && connected) {
    const target = tasks.find((t) => t.issue.number === Number(match[1]) && t.ordinal === Number(match[2] || 1));
    if (target) {
      selected = target;
      $("search").value = "";
      if ($("milestone").value !== String(target.issue.milestone?.number || "none"))
        $("milestone").value = "";
      if ($("issue-state").value !== (target.issue.closedAt ? "closed" : "open"))
        $("issue-state").value = "";
      if (run && run !== target.run) clearRun();
    }
  }
  draw();
  if (match && connected) focusMobileDetail();
}

function focusMobileDetail() {
  if (!matchMedia("(max-width:720px)").matches || !$("back-list").getClientRects().length) return;
  $("back-list").focus({ preventScroll: true });
  document.querySelector(".reader").scrollIntoView({ block: "start" });
}

function draw() {
  const journal = location.hash.split("/")[0] === "#journal";
  $("login-context").textContent = journal
    ? "마일스톤과 하위 작업에 쌓인 비공개 일지를 이 탭에서 읽을 수 있어요."
    : "저장소의 비공개 작업 요청을 이 탭에서 읽을 수 있어요.";
  (journal ? $("journal-tab") : $("inbox-tab")).setAttribute(
    "aria-current",
    "page",
  );
  (journal ? $("inbox-tab") : $("journal-tab")).removeAttribute("aria-current");
  document.title = (journal ? "작업 일지" : "작업 요청함") + " · 협업 게시판 · ARTE";
  $("list-heading").textContent = journal ? "작업별 일지" : "요청 목록";
  $("clear-run").hidden = !run;
  $("clear-run").textContent = run + " 필터 해제 ×";
  const search = $("search").value.trim().toLowerCase();
  const issueNumber = /^#(\d+)$/.exec(search)?.[1];
  const milestone = $("milestone").value;
  const state = $("issue-state").value;
  const visible = tasks.filter(
    (t) =>
      (!journal || lastJournal(t)) &&
      (!state || state === (t.issue.closedAt ? "closed" : "open")) &&
      (!milestone || milestone === String(t.issue.milestone?.number || "none")) &&
      (!run || t.run === run) &&
      (!issueNumber || String(t.issue.number) === issueNumber) &&
      [
        t.issue.title,
        t.name,
        "#" + t.issue.number,
        t.author,
        t.run,
        t.strategy,
        t.status,
        ...t.issue.labels.nodes.map((l) => l.name),
      ]
        .join(" ")
        .toLowerCase()
        .includes(search),
  );
  if (journal)
    visible.sort((a, b) => lastJournal(b).time.localeCompare(lastJournal(a).time));
  selected = visible.find((t) => t.id === selected?.id) || visible[0];
  const detailRoute = selected && location.hash ===
    `#${journal ? "journal" : "inbox"}/${selected.issue.number}/${selected.ordinal}`;
  const issueRoute = selected?.ordinal === 1 && location.hash ===
    `#${journal ? "journal" : "inbox"}/${selected.issue.number}`;
  document.querySelector(".panes").dataset.view =
    !connected ? "connect" : detailRoute || issueRoute ? "detail" : "list";
  $("list").replaceChildren();
  $("login").hidden = connected;
  $("detail").hidden = !connected;
  $("search").disabled = $("issue-state").disabled = $("milestone").disabled = !connected;
  if (connected) $("list-heading").textContent += " · " + visible.length;
  $("detail").replaceChildren();
  if (!visible.length) {
    const name = journal ? "일지" : "요청";
    const message = connected
      ? (journal ? "표시할 작업 일지가 없습니다." : "표시할 요청이 없습니다.")
      : (journal ? "GitHub에 연결하면 작업 일지가 표시됩니다." : "GitHub에 연결하면 요청이 표시됩니다.");
    $("list").append(el("p", message, "empty"));
    if (connected)
      $("detail").append(el("p", name + " 목록이 비어 있습니다.", "empty"));
    return;
  }
  for (const t of visible) {
    const row = el("button", null, "row");
    if (t === selected) row.setAttribute("aria-current", "true");
    const entry = lastJournal(t);
    const meta = el("span", null, "meta");
    meta.append(el("span", t.issue.closedAt ? "닫힘" : "열림", t.issue.closedAt ? "state closed" : "state"),
      el("time", displayTime(journal ? entry.time : t.updated)));
    row.append(
      meta,
      el("strong", t.name),
      el(
        "small",
        "#" +
          t.issue.number +
          " · 요청 " +
          t.ordinal +
          " · " +
          (journal ? entry.author : t.author) + " · " +
          t.status +
          (t.run
            ? " · " + [t.run, t.strategy].filter(Boolean).join(" / ")
            : ""),
      ),
    );
    const tags = el("span", null, "tags");
    if (t.issue.milestone) tags.append(el("span", t.issue.milestone.title, "milestone"));
    for (const label of t.issue.labels.nodes) tags.append(el("span", label.name));
    if (tags.childElementCount) row.append(tags);
    if (journal && entry.summary) row.append(el("small", entry.summary));
    row.onclick = () => {
      selected = t;
      const route = "#" + (journal ? "journal" : "inbox") + "/" + t.issue.number + "/" + t.ordinal;
      const mobile = matchMedia("(max-width:720px)").matches;
      if (mobile) history.pushState(null, "", route);
      else history.replaceState(null, "", route);
      draw();
      if (mobile)
        focusMobileDetail();
      else
        $("list")
          .querySelector("[aria-current]")
          ?.focus({ preventScroll: true });
    };
    $("list").append(row);
  }
  const t = selected;
  const detail = $("detail");
  detail.append(el("h2", t.name));
  const byline = el(
    "p",
    "#" +
      t.issue.number +
      " · 요청 " +
      t.ordinal +
      " · " +
      t.author +
      " · " +
      t.status,
    "sub",
  );
  byline.append(sourceLink("GitHub 원문 ↗", t.messages[0].url));
  detail.append(byline);
  showRelations(detail, t, journal);
  journalActions(detail, t);
  const grouped = journal && Boolean(t.children?.length);
  if (journal) {
    if (t.latestJournal) showJournal(detail, t);
    const heading = el("h3", grouped ? "상위 이슈와 하위 작업 일지 · 시간순" : "Issue 전체 작업 순서");
    heading.id = "timeline-heading";
    heading.tabIndex = -1;
    detail.append(heading);
  }
  const events = el("ol", null, journal ? "events journal" : "events");
  const historyEvents = grouped ? groupTimeline(t) : journal ? t.thread : t.messages;
  for (const event of historyEvents) {
    const item = el("li");
    const stamp = el("time", displayTime(event.time));
    stamp.dateTime = event.time;
    item.append(
      el(
        "strong",
        (grouped ? "#" + event.issueNumber + " · " : "") +
        (journal && event.ordinal ? "요청 " + event.ordinal + " · " : "") +
          event.stage,
      ),
      stamp,
    );
    const body = el("div", event.content, "body");
    if (journal) {
      if (grouped && event.issueNumber !== t.issue.number) {
        const link = el("a", "하위 작업 일지 열기");
        link.href = "#journal/" + event.issueNumber + "/" + event.ordinal;
        item.append(" · ", link);
      }
      if (event.summary)
        item.append(el("p", event.summary.replaceAll("`", "")));
      const expandable = el("details");
      expandable.append(el("summary", event.author + " · 본문 보기"), body);
      item.append(expandable, sourceLink("GitHub 기록 ↗", event.url));
    } else item.append(el("div", event.author, "sub"), body);
    events.append(item);
  }
  detail.append(events);
}

function disconnect() {
  controller?.abort();
  token = "";
  tasks = [];
  roots.clear();
  $("milestone").replaceChildren(new Option("전체 마일스톤", ""));
  $("issue-state").value = "";
  selected = null;
  connected = false;
  $("token").value = "";
  $("search").value = "";
  $("refresh").hidden = $("disconnect").hidden = true;
  $("submit").disabled = false;
  $("status").textContent = "";
  draw();
}

async function refresh() {
  const pending = new AbortController();
  controller = pending;
  $("refresh").disabled = $("submit").disabled = true;
  $("status").textContent = "GitHub에서 읽는 중…";
  try {
    const result = await readTasks(pending.signal);
    if (pending.signal.aborted) return;
    tasks = result;
    indexIssues();
    const firstLoad = !connected;
    connected = true;
    $("refresh").hidden = $("disconnect").hidden = false;
    $("status").textContent = "최근 조회 " + displayTime(Date.now());
    if (firstLoad) openRoute();
    else draw();
  } catch (error) {
    if (pending.signal.aborted) return;
    disconnect();
    $("status").textContent =
      error instanceof TypeError
        ? "GitHub 연결을 확인한 뒤 다시 시도하세요."
        : error.message;
  } finally {
    if (controller === pending)
      $("refresh").disabled = $("submit").disabled = false;
  }
}

$("connect").onsubmit = (event) => {
  event.preventDefault();
  const value = $("token").value.trim();
  $("token").value = "";
  if (!/^github_pat_[A-Za-z0-9_]+$/.test(value)) {
    $("status").textContent =
      "github_pat_로 시작하는 저장소 한정 토큰을 입력하세요.";
    return;
  }
  token = value;
  refresh();
};
$("disconnect").onclick = disconnect;
$("back-list").onclick = () => {
  changeFilter();
  $("list").querySelector("[aria-current]")?.focus();
};
$("refresh").onclick = refresh;
function changeFilter() {
  if (location.hash.includes("/")) history.replaceState(null, "", location.hash.split("/")[0]);
  draw();
}
$("search").oninput = changeFilter;
$("issue-state").onchange = $("milestone").onchange = changeFilter;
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
window.addEventListener("pagehide", disconnect);
window.addEventListener("hashchange", openRoute);
draw();
