"use strict";

const $ = (id) => document.getElementById(id);
const fields = "id body author{login} lastEditedAt createdAt url";
const pageInfo = "pageInfo{hasNextPage endCursor}";
const comments = `comments(first:50,after:$cursor){${pageInfo} nodes{${fields}}}`;
const repository = 'repository(owner:"apple4ree",name:"ARTE")';
const issueQuery = `query($cursor:String){${repository}{issues(first:50,after:$cursor){
  ${pageInfo} nodes{${fields} number title closedAt labels(first:100){nodes{name}}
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
const formatter = new Intl.DateTimeFormat("ko-KR", {
  dateStyle: "short",
  timeStyle: "medium",
});
let token = "";
let tasks = [];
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
    ["arte-inbox", "arte-journal"].includes(v.name),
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
      else if (/\n\n조회 실패(?:\n|$)/.test(content)) stage = "조회 실패";
      else if (/\n\n접수 충돌 ·/.test(content)) stage = "접수 충돌";
      else if (/\n\n이미 회신한 요청입니다\./.test(content))
        stage = "기존 회신 연결";
      else stage = "Agent 회신";
      summary = /^\*\*작업 요약\*\* · (.+)$/m.exec(content)?.[1] || "";
      target.status = stage;
    } else if (match || (record === issue && labeled)) {
      stage = requests.size ? "후속 요청" : "요청 등록";
      target = {
        id: record.id,
        issue,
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
      if (target.run) summary = [target.run, target.strategy || "실험 전체"].join(" · ");
    } else if (body.startsWith("### 작업 일지\n")) {
      stage = "작업 일지";
      summary = /^\*\*작업 요약\*\* · (.+)$/m.exec(body)?.[1] || "";
      target = requests.get(issue.id) || latest;
    } else {
      stage = record === issue ? "Issue 생성" : "댓글";
      target = latest;
    }
    const event = {
      stage,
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

function draw() {
  const journal = location.hash === "#journal";
  (journal ? $("journal-tab") : $("inbox-tab")).setAttribute(
    "aria-current",
    "page",
  );
  (journal ? $("inbox-tab") : $("journal-tab")).removeAttribute("aria-current");
  document.title = (journal ? "작업 일지" : "작업 요청함") + " · ARTE";
  $("list-heading").textContent = journal ? "작업별 일지" : "요청 목록";
  $("clear-run").hidden = !run;
  $("clear-run").textContent = run + " 필터 해제 ×";
  const search = $("search").value.trim().toLowerCase();
  const visible = tasks.filter(
    (t) =>
      (!run || t.run === run) &&
      [
        t.issue.title,
        "#" + t.issue.number,
        t.author,
        t.run,
        t.strategy,
        t.status,
      ]
        .join(" ")
        .toLowerCase()
        .includes(search),
  );
  selected = visible.find((t) => t.id === selected?.id) || visible[0];
  $("list").replaceChildren();
  $("login").hidden = connected;
  $("detail").hidden = !connected;
  $("search").disabled = !connected;
  $("detail").replaceChildren();
  if (!visible.length) {
    $("list").append(
      el(
        "p",
        connected
          ? "표시할 요청이 없습니다."
          : "GitHub에 연결하면 요청이 표시됩니다.",
        "empty",
      ),
    );
    if (connected)
      $("detail").append(el("p", "요청 목록이 비어 있습니다.", "empty"));
    return;
  }
  for (const t of visible) {
    const row = el("button", null, "row");
    if (t === selected) row.setAttribute("aria-current", "true");
    const metadata = el("span", null, "meta");
    metadata.append(
      el("span", t.author),
      el("time", formatter.format(new Date(t.updated))),
    );
    row.append(
      metadata,
      el("strong", t.issue.title),
      el(
        "small",
        "#" +
          t.issue.number +
          " · 요청 " +
          t.ordinal +
          " · " +
          t.status +
          (t.run
            ? " · " + [t.run, t.strategy].filter(Boolean).join(" / ")
            : ""),
      ),
    );
    row.onclick = () => {
      selected = t;
      draw();
      if (matchMedia("(max-width:720px)").matches)
        $("detail").scrollIntoView({ block: "start" });
      else
        $("list")
          .querySelector("[aria-current]")
          ?.focus({ preventScroll: true });
    };
    $("list").append(row);
  }
  const t = selected;
  const detail = $("detail");
  detail.append(el("h2", t.issue.title));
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
  if (journal) detail.append(el("h3", "Issue 전체 작업 순서"));
  const events = el("ol", null, journal ? "events journal" : "events");
  for (const event of journal ? t.thread : t.messages) {
    const item = el("li");
    const stamp = el("time", formatter.format(new Date(event.time)));
    stamp.dateTime = event.time;
    item.append(
      el(
        "strong",
        (journal && event.ordinal ? "요청 " + event.ordinal + " · " : "") +
          event.stage,
      ),
      stamp,
    );
    const body = el("div", event.content, "body");
    if (journal) {
      if (event.summary) item.append(el("p", event.summary.replaceAll("`", "")));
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
    connected = true;
    $("refresh").hidden = $("disconnect").hidden = false;
    $("status").textContent = "최근 조회 " + formatter.format(new Date());
    draw();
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
$("refresh").onclick = refresh;
$("search").oninput = draw;
$("clear-run").onclick = () => {
  run = "";
  const url = new URL(location.href);
  url.searchParams.delete("run");
  history.replaceState(null, "", url);
  draw();
};
window.addEventListener("pagehide", disconnect);
window.addEventListener("hashchange", draw);
draw();
