"use strict";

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
async function publicRows(path, signal) {
  const rows = [];
  for (let page = 1; ; page++) {
    const response = await fetch(
      "https://api.github.com/repos/apple4ree/ARTE/" + path +
        (path.includes("?") ? "&" : "?") + "per_page=100&page=" + page,
      {
        signal, credentials: "omit", referrerPolicy: "no-referrer",
        // Keep the original body for ARTE commands and GitHub's rendered version for reading.
        headers: { Accept: "application/vnd.github.full+json" },
      },
    );
    if (response.status === 403 || response.status === 429)
      throw Error("GitHub 조회가 제한됐어요. 잠시 후 다시 조회하거나 원문을 열어 주세요.");
    if (!response.ok) throw Error("GitHub 조회 오류 (" + response.status + ")");
    const items = await response.json();
    rows.push(...items);
    if (items.length < 100) return rows;
  }
}

async function readTasks(signal, force = false) {
  const key = "arte-public-issues-v2";
  let data;
  try { data = JSON.parse(sessionStorage.getItem(key)); } catch {}
  if (force || !data || Date.now() - data.time > 90000) {
    const [issues, comments] = await Promise.all([
      publicRows("issues?state=all", signal),
      publicRows("issues/comments?sort=created&direction=asc", signal),
    ]);
    data = { issues: issues.filter(i => !i.pull_request), comments, time: Date.now() };
    try { sessionStorage.setItem(key, JSON.stringify(data)); } catch {}
  }
  const record = row => ({
    id: row.node_id, body: row.body, html: row.body_html, text: row.body_text,
    author: row.user, url: row.html_url,
    createdAt: row.created_at, lastEditedAt: row.updated_at !== row.created_at ? row.updated_at : null,
  });
  const issues = new Map(data.issues.map(row => [row.url, {
    ...record(row), number: row.number, title: row.title, closedAt: row.closed_at,
    reason: row.state_reason,
    labels: { nodes: row.labels }, subIssuesSummary: row.sub_issues_summary || { total: 0 },
    blockedBy: row.issue_dependencies_summary?.blocked_by || 0,
    messages: [],
  }]));
  for (const row of data.issues) issues.get(row.url).parent = issues.get(row.parent_issue_url);
  for (const row of data.comments) issues.get(row.issue_url)?.messages.push(record(row));
  const tasks = [...issues.values()].flatMap(issue => threadTasks(issue, issue.messages));
  tasks.sort((a, b) => b.updated.localeCompare(a.updated));
  return { tasks, time: data.time };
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
      (labeled || issue.parent || issue.subIssuesSummary.total))) {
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
        status: match && record.lastEditedAt ? "요청 수정" : "요청 등록",
        messages: [],
        thread,
        updated: record.createdAt,
      };
      requests.set(record.id, target);
      latest = target;
      if (target.run)
        summary = [target.run, target.strategy || "실험 전체"].join(" · ");
    } else if (body.startsWith("### 작업 일지\n") || /^<!-- arte-request:[^>]+ -->\s*#### 1\. 기본정보/m.test(body)) {
      stage = "작업 일지";
      summary = /^(?:\*\*작업 요약\*\*|- 요약) · (.+)$/m.exec(body)?.[1] || "";
      const link = /^<!-- arte-request:([^\s>]+) -->$/m.exec(body);
      target = link ? requests.get(link[1]) : requests.get(issue.id) || latest;
    } else {
      stage = record === issue ? "요청 등록" : "댓글";
      target = latest;
    }
    if (summary && record.text)
      summary = /^(?:작업 요약|요약) · (.+)$/m.exec(record.text)?.[1] || summary;
    const event = {
      html: record.html,
      title: /^할당된 업무 · (.+)$/m.exec(record.text || "")?.[1] || "",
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
    if (issueTask.updated < issue.closedAt) issueTask.updated = issue.closedAt;
  }
  return Array.from(requests.values());
}
