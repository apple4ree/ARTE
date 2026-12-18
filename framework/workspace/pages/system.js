"use strict";

const teams = {
  desk: {
    title: "업무지원팀", link: "mail.html#trace", action: "작업 경로",
    steps: [
      ["접수", "GitHub Issue와 댓글을 읽고 요청 번호로 기존 작업 일지를 찾습니다.", "workspace/worker.py"],
      ["배정", "30분마다 개선 요청을 확인합니다. Codex가 권한과 선행 작업을 확인하고 한 번에 한 건을 맡습니다.", "workspace/improvements.py"],
      ["회신", "코드 변경은 PR로 제출하고, 작업 과정과 검사 결과를 원래 요청에 연결합니다.", "workspace/journal.py"],
    ],
  },
  lab: {
    title: "전략연구팀", link: "research.html", action: "연구 계보",
    steps: [
      ["시장 관측", "관측 옵션을 켜면 Agent가 발굴 구간의 호가와 체결 흐름에서 반복되는 패턴을 찾습니다.", "market_discovery.py"],
      ["가설 설계", "관측한 사건과 환경, 기대 방향을 하나의 가설로 묶어 전략 설계에 넘깁니다.", "alpha_schema.py"],
      ["전략 정제", "Knowledge Agent가 진입식을 만들고, 정제 Agent가 발굴 구간의 거래 장부를 읽어 다음 후보를 만듭니다.", "workflows/free_research.py"],
    ],
  },
  sim: {
    title: "모의거래팀", link: "./", action: "성과 분석",
    steps: [
      ["전략 재생", "연구 중에는 고정한 전략을 지정한 날짜에 재생합니다. 별도 작업자도 30분마다 GitHub의 재생 요청을 확인합니다.", "workspace/backtests.py"],
      ["주문과 체결", "과거 틱을 시간순으로 읽으며 주문이 언제, 얼마나 체결됐는지 계산합니다.", "execution/canonical.py"],
      ["거래 장부", "청산과 비용을 반영한 손익을 남깁니다. 연구에서는 전략을 고정하고 검증·최종 구간을 평가합니다.", "execution/ledger.py"],
    ],
  },
  archive: {
    title: "기록관리팀", link: "dashboard.html", action: "대시보드",
    steps: [
      ["계보 연결", "시장 패턴, 가설, 부모·자식 전략과 구간별 평가를 연결합니다.", "research_graph.py"],
      ["결과 수집", "저장한 실험에서 화면에 필요한 손익과 연구 기록을 추출합니다. Pages가 이 자료를 읽습니다.", "showroom/collect.py"],
      ["백업", "연구 기억과 서비스 설정을 NAS에 백업하고 마지막 성공 시각을 남깁니다.", "workspace/recovery.py"],
    ],
  },
};

let catalog, snapshot, requests;
let selected = "lab";
const stamp = value => Number.isFinite(Date.parse(value)) ? timeLabel(value) : "기록 없음";

function showTeam() {
  const team = teams[selected];
  const run = catalog?.runs.find(r => r.available && r.research);
  let link = team.link + (run && ["lab", "sim"].includes(selected) ? "?run=" + encodeURIComponent(run.id) : "");
  for (const button of document.querySelectorAll("[data-team]"))
    button.setAttribute("aria-pressed", button.dataset.team === selected);
  let note = run
    ? "최근 연구 계보 · " + runLabel(run) + " · " + savedState(run)
    : "계보가 있는 저장 실험을 확인할 수 없습니다.";
  if (selected === "desk") note = "요청함 조회 기준 · " + stamp(catalog?.health?.workerCursor);
  let facts = [];
  if (selected === "desk" && requests) {
    facts = [
      "조회한 요청 " + number(requests.length) + "건",
      "진행 가능 " + number(requests.filter(t => !t.issue.closedAt).length) + "건",
      "일지 연결 " + number(requests.filter(t => t.latestJournal).length) + "건",
    ];
  }
  if (selected === "lab" && run) {
    facts = [
      "패턴 " + number(run.research.patterns) + "개",
      "가설 " + number(run.research.schemas) + "개",
      "전략 " + number(run.strategies) + "개 · 정제 " + number(run.roundsCompleted) + "회",
    ];
  }
  if (selected === "sim" && run && snapshot?.runId === run.id) {
    const node = snapshot.nodes.find(n => n.stages.Final?.count != null);
    if (node) {
      const result = node.stages.Final;
      link += "&strategy=" + encodeURIComponent(node.id) + "&stage=Final";
      note = "저장 실험 예시 · " + runLabel(run) + " · " + node.id + " · Final";
      facts = [
        "평가일 " + number(result.dates?.length) + "일",
        "주문 " + number(result.orders) + "건 · 체결 " + number(result.filled) + "건",
        "청산 " + number(result.count) + "건 · " + money(result.net) + "원",
      ];
    }
  }
  if (selected === "archive" && catalog) {
    const runs = catalog.runs.filter(r => r.available);
    note = "저장 실험 전체 · " + number(catalog.runs.length) + "개";
    facts = [
      "계보 공개 " + number(runs.filter(r => r.research).length) + "개",
      "최근 수집 " + stamp(catalog.collectedAt),
      "최근 성공 " + stamp(catalog.health?.backupAt),
    ];
  }
  $("#work").innerHTML = `
    <div class="team-title"><h2>${team.title}의 업무 순서</h2><a href="${link}">${team.action} →</a></div>
    <p>${esc(note)}</p>
    <div class="modules card-grid">${team.steps.map(([name, description, file], i) => `
      <article class="card">
        <h3><span>0${i+1}</span> ${name}</h3>
        <p>${description}</p>
        ${facts[i] ? `<strong>${esc(facts[i])}</strong>` : ""}
        <code>${file}</code>
      </article>`).join("")}</div>`;
}

function showActivity() {
  const health = catalog?.health;
  const age = Date.now() - Date.parse(health?.checkedAt);
  const recent = age >= -60000 && age < 15 * 60000 && Array.isArray(health?.active);
  $("#activity").textContent = recent
    ? (health.active.length ? "연구 실험 실행 중 · " + health.active.map(runLabel).join(", ") : "실행 중인 연구 실험 없음")
    : "연구 실험 실행 여부 확인 불가";
  $("#as-of").textContent = health?.checkedAt ? "실험 확인 기준 · " + stamp(health.checkedAt) : "확인 시각 없음";
}

async function loadCatalog() {
  try {
    catalog = await (await atlasFetch("data/catalog.json")).json();
    const runs = catalog.runs.filter(r => r.available);
    const run = runs.find(r => r.research);
    $("#available").textContent = "분석 가능 · 저장 실험 " + number(runs.length) + "개";
    $("#patterns").textContent = run ? "저장 실험 · 가설 " + number(run.research.schemas) + "개" : "가설 기록 없음";
    $("#evaluations").textContent = run ? "저장 실험 · 평가 " + number(run.completedStages) + "건" : "연구 평가 기록 없음";
  } catch {
    catalog = null;
    for (const id of ["#patterns", "#evaluations", "#available"]) $(id).textContent = "기록 확인 불가";
  }
  showActivity();
  showTeam();
  const run = catalog?.runs.find(r => r.available && r.research);
  if (!run || snapshot?.sourcePath === run.snapshot) return;
  try {
    const data = await (await atlasFetch(run.snapshot)).json();
    if (data.runId !== run.id) return;
    snapshot = { ...data, sourcePath: run.snapshot };
    if (selected === "sim") showTeam();
  } catch {
    // The module descriptions and catalog totals are independent of this example.
  }
}

for (const button of document.querySelectorAll("[data-team]")) {
  button.onclick = () => {
    selected = button.dataset.team;
    showTeam();
    if (innerWidth <= 760) document.querySelector(".teams").scrollIntoView({block: "start"});
  };
}
showTeam();
loadCatalog();
setInterval(() => {
  showActivity();
  if (!document.hidden) loadCatalog();
}, 300000);
readTasks().then(({tasks}) => {
  requests = tasks;
  if (selected === "desk") showTeam();
  $("#inbox-count").textContent = "진행 가능한 요청 " + number(tasks.filter(t => !t.issue.closedAt).length) + "건";
}).catch(() => { $("#inbox-count").textContent = "GitHub 조회 불가"; });
