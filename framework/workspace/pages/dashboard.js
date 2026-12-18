"use strict";

function stat(label, value, detail, warn = false) {
  return `<div class="stat ${warn ? "warn" : ""}"><p>${esc(label)}</p><b>${esc(value)}</b><small>${esc(detail)}</small></div>`;
}
async function showServer() {
  const c = await (await atlasFetch("data/catalog.json")).json();
  const h = c.health;
  const fresh = h && Date.now() - Date.parse(h.checkedAt) < 15 * 60000;
  const ready = c.runs.filter((r) => r.available);
  const active = fresh ? h.active : [];
  const stale = ready.filter((r) => r.stale).length;
  const due = Date.parse(c.nextCollectionAt) < Date.now();
  $("#health").innerHTML = `<div class="stats">${
    stat(
      "서버 상태 수집",
      fresh ? "최근 응답" : "확인 필요",
      timeLabel(h?.checkedAt),
      !fresh,
    ) +
    stat(
      "실행 확인된 실험",
      fresh ? active.length + "개" : "확인 불가",
      "5분마다 프로세스 확인",
      !fresh,
    ) +
    stat(
      "성과 분석 가능",
      ready.length + " / " + c.runs.length,
      "상세 없음 " +
        (c.runs.length - ready.length) +
        "개 · 이전 추출본 " +
        stale +
        "개",
    ) +
    stat(
      "실험 결과 수집",
      due ? "예정 시각 경과" : c.intervalHours + "시간 주기",
      timeLabel(c.collectedAt),
      due,
    )
  }</div><p>요청함 조회 기준 ${timeLabel(h?.workerCursor)}　·　마지막 백업 성공 ${timeLabel(h?.backupAt)}</p>
  ${active.map((r) => `<p>실행 중 · ${esc(runLabel(r))} · ${esc(r.state)}</p>`).join("")}`;
  $("#experiments").innerHTML =
    `<section><div class="row"><h2>최근 연구</h2><a href="research.html">Research Graph ↗</a></div>
  ${
    ready
      .slice(0, 5)
      .map(
        (
          r,
        ) => `<a class="entry" href="${r.research ? "research.html" : "./"}?run=${encodeURIComponent(r.id)}">
  <b>${esc(runLabel(r))}</b>
  <small><span>${r.stale ? "이전 추출본" : esc(runStates[r.state] || r.state)}</span>${r.research ? `패턴 ${r.research.patterns} · 가설 ${r.research.schemas} · ` : ""}전략 ${r.strategies} · 평가 ${number(r.completedStages)}건</small></a>`,
      )
      .join("") || "수집된 결과 없음"
  }
  </section>`;
}
async function showIssues(force) {
  const { tasks, time } = await readTasks(undefined, force);
  const logs = tasks
    .filter((t) => t.latestJournal)
    .sort((a, b) => b.latestJournal.time.localeCompare(a.latestJournal.time));
  const open = tasks.filter((t) => !t.issue.closedAt);
  const entry = (
    t,
    log,
  ) => `<a class="entry" href="mail.html#${log ? "journal" : "inbox"}/${t.issue.number}/${t.ordinal}">
    <b><span>#${t.issue.number}</span>${esc(log ? t.latestJournal.summary || t.name : t.name)}</b>
    <small>${timeLabel(log ? t.latestJournal.time : t.updated)}</small></a>`;
  $("#issues").innerHTML =
    `<p>열린 Issue의 요청 ${open.length}건 · 일지 있는 요청 ${logs.length}건</p>
  <h3>최근 작업 일지</h3>${
    logs
      .slice(0, 3)
      .map((t) => entry(t, true))
      .join("") || "기록 없음"
  }
  <h3>열린 Issue의 요청</h3>${
    open
      .slice(0, 2)
      .map((t) => entry(t, false))
      .join("") || "열린 요청 없음"
  }
  <small>GitHub 조회 ${timeLabel(time)}</small>`;
}
async function refresh(force) {
  $("#refresh").disabled = true;
  await Promise.all([
    showServer().catch((e) => {
      $("#health").textContent = e.message;
      $("#experiments").textContent = "실험 결과 연결 대기";
    }),
    showIssues(force).catch((e) => {
      $("#issues").textContent = e.message;
    }),
  ]);
  $("#refresh").disabled = false;
}
$("#refresh").onclick = () => refresh(true);
refresh(false);
setInterval(() => {
  if (!document.hidden && !$("#refresh").disabled)
    showServer().catch((e) => ($("#health").textContent = e.message));
}, 300000);
