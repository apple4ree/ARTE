"use strict";

// Roles describe calls in the workflow, not persistent workers.
const teams = {
  desk: {
    name: "업무지원팀", start: "analysis",
    note: "요청 분석 Agent가 왜 바꿔야 하는지 정리해요. 개선 Codex는 그 목적을 기준으로 파일을 고르고 수정안을 만들어요.",
  },
  lab: {
    name: "전략연구팀", start: "knowledge",
    note: "기본 순서는 Knowledge Agent → 백테스트예요. 관측 옵션을 켜면 먼저 패턴과 가설을 만들고, 정제를 켜면 장부 진단과 조건 재설계를 이어가요.",
  },
  sim: {
    name: "모의거래팀", start: "engine",
    note: "이 팀은 Python으로 동작해요. 연구 Agent가 제안한 전략과 GitHub에서 재생을 요청한 전략에 같은 체결 규칙을 적용해요.",
  },
  archive: {
    name: "기록관리팀", start: "memory",
    note: "다음 연구에 쓰는 기억과 사람이 보는 전체 기록을 구분해요. Codex는 선택적으로 실험 상태를 요약할 때만 호출해요.",
  },
};

const researchEnv = "연구 서버 · Codex CLI의 임시 읽기 전용 세션";
const roles = {
  intake: {
    team: "desk", name: "요청 접수", kind: "Python",
    purpose: "Issue를 읽고 개선 업무에 필요한 기록을 모읍니다.",
    context: "GitHub Issue 본문과 댓글, 작성자 권한, 이전에 처리한 요청 ID.",
    lookup: "선행 Issue가 연결돼 있으면 해당 작업의 일지와 근거 링크도 가져옵니다.",
    instruction: "30분마다 확인합니다. 같은 요청의 중복 처리를 막고, 인수할 수 있는 개선 업무를 오래된 순서로 한 건 선택합니다.",
    env: "연구 서버 · 예약 작업, GitHub CLI, SQLite", source: "workspace/worker.py#L242",
  },
  analysis: {
    team: "desk", name: "요청 분석 Agent", kind: "Agent",
    purpose: "누가 어떤 불편을 겪었고, 무엇이 달라져야 해결되는지 정리합니다.",
    context: "GitHub 요청 제목과 본문, 선행 Issue와 관련 작업 일지의 요약 및 근거 링크.",
    lookup: "Python이 모은 자료만 읽습니다. 파일 선택과 코드 수정은 개선 Codex에 맡깁니다.",
    instruction: "요청 요지와 배경을 정리하고 원문에서 근거를 인용하세요. 사용자가 확인할 수 있는 완료 조건과 아직 확인할 점을 구분하세요.",
    quote: "사용자가 직접 밝힌 이유와 추정을 구분한다. 이유가 없으면 '원문에 이유 미기재'로 표시하고 지어내지 않는다.",
    env: "연구 서버 · 독립된 Codex CLI 읽기 전용 세션. 셸과 웹 검색을 끄고 개선 요청마다 먼저 호출합니다.",
    source: "workspace/improvements.py#L51", wiring: "workspace/improvements.py#L335",
  },
  improve: {
    team: "desk", name: "개선 Codex", kind: "Agent",
    purpose: "요청을 읽고 수정할 파일과 코드 변경안을 제안합니다.",
    context: "요청 원문과 분석 결과, 저장소 작업 규칙, 수정 가능한 파일 목록, 관련 작업 일지.",
    lookup: "첫 호출에서 파일을 고르면 Python이 Git에서 코드를 읽어 두 번째 호출에 넣습니다. 두 호출 모두 같은 요청 분석을 받습니다.",
    instruction: "요청 배경과 완료 조건에 맞는 파일과 테스트를 고르세요. 해석에 따라 수정 범위가 달라지면 확인할 질문을 남기세요.",
    quote: "요청 분석 Agent의 해석은 참고 자료다. 원문을 우선하고 추정을 요구사항으로 추가하지 않는다.",
    env: "Codex CLI · 읽기 전용 임시 폴더. 셸, 웹 검색, 개인 도구 연결을 끕니다.",
    source: "workspace/improvements.py#L88",
  },
  publish: {
    team: "desk", name: "검사와 제출", kind: "Python",
    purpose: "변경안을 검사하고 원래 요청에 결과를 남깁니다.",
    context: "요청 분석 결과, Codex가 고른 원본, 변경 전후 코드, 판단 근거와 테스트 경로.",
    lookup: "별도 Git 인덱스에서 편집을 적용하고 임시 사본에서 관련 테스트를 실행합니다.",
    instruction: "변경안과 검사 결과를 PR과 작업 일지에 연결합니다. 검사에 실패하면 초안 PR에 실패 내용을 남깁니다.",
    env: "연구 서버 · Git, pytest, Node.js, GitHub Issues", source: "workspace/improvements.py#L157",
  },
  observe: {
    team: "lab", name: "관측 설계", kind: "선택 Agent",
    purpose: "시장에서 어떤 변화 두 가지를 몇 틱 간격으로 살필지 정합니다.",
    context: "원시 호가·체결 필드와 지표·연산자 목록, 관측 범위 식별값, 앞선 라운드의 관측식과 집계.",
    lookup: "추가 도구를 쓰지 않습니다. Python이 발굴 구간의 틱을 읽고 패턴 횟수와 관측 범위를 다음 호출에 돌려줍니다.",
    instruction: "그 시점까지 알 수 있는 정보로 신호와 환경을 측정할 식 두 개를 만드세요. 이전 집계를 보고 식이나 틱 간격을 바꾼 이유를 설명하세요.",
    quote: "On later rounds use measured counts and coverage to change the expressions or spacing and explain why.",
    env: researchEnv + " · 관측 라운드를 지정할 때 호출", source: "market_discovery.py#L197",
  },
  schema: {
    team: "lab", name: "AlphaSchema", kind: "선택 Agent",
    purpose: "관측한 패턴을 검증 가능한 매수 가설로 정리합니다.",
    context: "발굴 구간 관측 보고서, 패턴 ID, 변화 방향과 틱 간격, 필요한 가설 수.",
    lookup: "관측 보고서만 읽습니다. 다른 실험이나 장부를 조회하지 않습니다.",
    instruction: "패턴 ID를 인용하고 사건·환경·성질·예상 방향·진입 신호를 적으세요. 관측한 변화와 예상한 가격 반응을 구분하세요.",
    quote: "Distinguish observations from predictions. Counts are neither fills nor profit evidence.",
    env: researchEnv + " · 관측 라운드가 끝난 뒤 호출", source: "alpha_schema.py#L40",
  },
  knowledge: {
    team: "lab", name: "Knowledge Agent", kind: "초기 전략 설계",
    purpose: "시장 가설을 백테스트가 실행할 수 있는 매수 조건으로 만듭니다.",
    context: "지표·연산자 요약, 주문 지연과 탐색 범위, 허용된 과거 실험 수. 관측 옵션에 따라 패턴과 가설도 받습니다.",
    lookup: "연구 검색 도구로 지표의 정의와 단위, 관련 과거 실험을 찾습니다. 현재 실험과 날짜가 겹치는 기억은 제외합니다.",
    instruction: "서로 다른 매수 조건을 설계하세요. 관측 가능한 근거, 진입식, 바꿔 볼 파라미터와 진입 후 예상 경로를 함께 제출하세요.",
    quote: "Create {int(strategy_count)} materially different LONG tick-trading entry conditions from your own market knowledge.",
    env: researchEnv + " · 허용된 연구 자료만 읽는 MCP 검색 도구", source: "agents/strategy.py#L28",
    wiring: "workflows/free_research.py#L1171",
  },
  feedback: {
    team: "lab", name: "Feedback Agent", kind: "장부 진단",
    purpose: "발굴 장부에서 관찰한 사실을 바탕으로 손실 원인과 다른 가능성을 구분합니다.",
    context: "장부 요약, 부모 전략의 조건과 예상 경로, 실제 경로와의 차이, 지표 목록. 패턴 일치 기록이 있으면 그룹별 집계도 받습니다.",
    lookup: "필요하면 발굴 구간의 개별 판단, 손익 그룹, 비슷한 거래와 판단 직전의 호가 흐름을 조회합니다.",
    instruction: "관찰 사실과 가능한 원인을 나누고, 두 설명을 구별할 예측을 적으세요. 아직 수식은 만들지 마세요. 근거가 부족하면 NO_CHANGE로 멈추세요.",
    quote: "Read a Discovery loss ledger and write natural-language feedback for entry refinement. Do not write or select an entry formula in this step.",
    env: researchEnv + " · LangGraph가 정제 순서를 관리하고 SQLite에 진행 단계를 저장합니다.",
    source: "agents/refinement.py#L272", wiring: "agents/refinement.py#L719",
  },
  refine: {
    team: "lab", name: "Refinement Agent", kind: "조건 재설계",
    purpose: "Feedback Agent의 진단을 새 전략 후보로 바꿉니다.",
    context: "확정한 피드백, 부모 전략의 조건과 장부 요약, 청산 규칙, 지표·연산자 목록. 허용된 과거 실험이 있으면 자동 검색한 사례도 받습니다.",
    lookup: "발굴 장부와 관련 연구를 추가로 검색합니다. 직전 전략의 장부가 있으면 유지·제외·신규 체결을 비교할 수 있습니다.",
    instruction: "완전한 새 매수 조건과 탐색할 값들을 제시하세요. 손익·체결 변화도 예측하세요. 수식으로 옮길 근거가 없으면 NO_CHANGE를 반환하세요.",
    quote: "Turn the frozen natural-language feedback into complete executable LONG entry hypotheses. Each proposal replaces the complete current entry expression.",
    env: researchEnv + " · 피드백이 검사를 통과하고 변경 방향이 있을 때 호출",
    source: "agents/refinement.py#L388", wiring: "agents/refinement.py#L770",
  },
  replay: {
    team: "sim", name: "재생 요청", kind: "Python",
    purpose: "GitHub에 지정한 전략을 특정 종목과 날짜에 다시 실행합니다.",
    context: "백테스트 Issue에 적힌 실행 ID, 전략 ID, 종목과 날짜.",
    lookup: "동결한 전략 파일과 지정한 날짜의 틱 파일을 확인합니다. 비교군 요청은 고정된 기준 전략을 사용합니다.",
    instruction: "별도 작업자가 30분마다 요청을 확인합니다. 기존 전략을 그대로 재생하고 결과를 해당 Issue에 회신합니다.",
    env: "연구 서버 · GitHub CLI, Python, 로컬 틱 데이터", source: "workspace/backtests.py#L44",
  },
  engine: {
    team: "sim", name: "체결 엔진", kind: "Python",
    purpose: "진입 신호가 실제로 어떤 모의 주문과 체결로 이어지는지 계산합니다.",
    context: "진입·청산 조건, 주문 지연, 수수료, 자금 설정과 종목별 틱 데이터.",
    lookup: "시간순으로 호가와 체결을 읽고 주문 앞의 대기 물량, 부분 체결과 남은 자금을 반영합니다.",
    instruction: "발굴 구간에서 후보 조건을 시험합니다. 검증과 최종 평가에서는 고정한 전략을 같은 체결 규칙으로 재생합니다.",
    env: "연구 서버 · Python 백테스트 엔진과 종목별 시세 파일", source: "execution/canonical.py#L523",
  },
  ledger: {
    team: "sim", name: "거래 장부", kind: "Python",
    purpose: "주문과 거래 결과를 남기고 정제에 필요한 자료를 준비합니다.",
    context: "부모 전략의 발굴 구간 장부, 진입 시점의 관측값, 체결·청산 결과와 계좌 상태.",
    lookup: "장부를 요약하고, 허용된 판단과 호가 구간을 연구 도구로 열어 둡니다. 직전 장부가 있으면 비교 대상으로 연결합니다.",
    instruction: "정제에는 발굴 구간의 기록을 전달합니다. 정제를 마친 후보는 별도 판정 구간의 점수로 다음 부모를 고릅니다.",
    env: "연구 서버 · Parquet 장부, Python 집계, 읽기 전용 장부 조회",
    source: "workflows/free_research.py#L1898", wiring: "agents/ledger_tools.py#L34",
  },
  graph: {
    team: "archive", name: "Research Graph", kind: "Python",
    purpose: "어떤 관측과 가설에서 전략이 나왔는지 추적합니다.",
    context: "관측과 가설 ID, Agent 호출과 도구 사용 기록, 부모·자식 전략과 평가 결과.",
    lookup: "실행별 작업 기록에서 관련 전략, 사용한 자료와 결과 파일을 연결합니다.",
    instruction: "사건이 발생할 때 관계를 기록하고 실행이 끝나면 계보를 내보냅니다. 공개 화면은 이 기록에서 추출한 자료를 읽습니다.",
    env: "연구 서버 · 로컬 관계 저장소와 실행별 research_graph.json", source: "research_graph.py",
    wiring: "agents/journal.py#L31",
  },
  memory: {
    team: "archive", name: "연구 기억", kind: "Python",
    purpose: "새 세션의 Agent가 관련된 과거 실험을 찾아볼 수 있게 합니다.",
    context: "과거에 동결한 전략과 발굴·검증 결과, 현재 실행의 날짜와 접근 범위.",
    lookup: "연구 검색 도구가 허용된 지표 정의, 실험과 작업 기록을 찾습니다. 검색 결과는 요청한 Agent의 입력으로 돌아갑니다.",
    instruction: "현재 실험과 겹치는 날짜를 제외합니다. 최종 구간과 OOS2 성과는 다음 전략을 만드는 연구 기억에 넣지 않습니다.",
    env: "연구 서버 · agent_memory.json과 호출별 읽기 전용 MCP 검색 도구",
    source: "memory.py", wiring: "workflows/free_research.py#L1125",
  },
  export: {
    team: "archive", name: "결과 수집", kind: "Python",
    purpose: "사람이 볼 성과표와 연구 계보를 준비합니다.",
    context: "실험 폴더의 전략 목록, 단계별 계좌 요약과 장부, 연구 계보 파일.",
    lookup: "필요한 구간의 자료가 갖춰졌는지 확인하고, 변경된 실험의 결과를 다시 추출합니다.",
    instruction: "성과와 계보를 공개용 파일로 만듭니다. 이 자료는 대시보드와 성과 분석, Research Graph 화면에 쓰입니다.",
    env: "연구 서버 · Python 수집기, 공개 Atlas 자료와 GitHub Pages",
    source: "showroom/collect.py#L223", wiring: "showroom/export_run.py#L86",
  },
  summary: {
    team: "archive", name: "요약 Codex", kind: "선택 Agent",
    purpose: "실험의 처리 상태를 짧은 문장으로 정리합니다.",
    context: "실험 ID와 상태, 전략 수, 평가가 끝난 구간 수, 수집 상태와 미완료 계좌 수.",
    lookup: "주어진 집계만 읽습니다. 셸과 웹 검색을 끄고, 같은 집계에 저장한 요약이 있으면 재사용합니다.",
    instruction: "실험 상태와 표시할 수 있는 구간, 집계가 끝나지 않은 계좌 수를 한국어 두 문장으로 적으세요. 수익성 판단은 제외하세요.",
    quote: "도구 사용 없이 다음 JSON에 있는 사실만 한국어 두 문장으로 요약.",
    env: "Codex Python SDK · 임시 읽기 전용 세션. 수집 설정에서 생략할 수 있습니다.",
    source: "showroom/collect.py#L130",
  },
  backup: {
    team: "archive", name: "백업", kind: "Python",
    purpose: "서버를 옮겨도 연구와 협업을 이어갈 자료를 보관합니다.",
    context: "연구 기록, 작업 요청 처리 이력, 운영 설정과 복원에 필요한 파일.",
    lookup: "실험 폴더에서 JSON·JSONL·SQLite·Markdown 기록을 모으고 작업 데이터베이스를 복사합니다.",
    instruction: "준비한 자료를 전용 백업 저장소에 보관합니다. 원본 틱 데이터는 별도로 관리합니다.",
    env: "연구 서버 · Python, Restic, NAS", source: "workspace/recovery.py#L42",
  },
};

// One edge supplies both roles' views of the same transfer.
const links = [
  ["intake", "analysis", "요청 원문과 관련 작업 일지"],
  ["analysis", "improve", "요청 요지·배경·원문 근거·완료 조건·확인할 점"],
  ["analysis", "publish", "작업 일지에 남길 분석 결과"],
  ["improve", "publish", "코드 변경안과 테스트 목록"],
  ["publish", "intake", "다음 요청이 참조할 작업 일지"],
  ["observe", "schema", "Python이 집계한 패턴과 관측 횟수"],
  ["schema", "knowledge", "패턴에 연결된 경제적 가설"],
  ["memory", "knowledge", "검색한 지표 정의와 과거 사례"],
  ["knowledge", "engine", "최초 진입식과 파라미터 후보"],
  ["knowledge", "graph", "가설과 전략의 연결 기록"],
  ["replay", "engine", "지정한 종목과 동결 전략"],
  ["engine", "replay", "Issue에 회신할 재생 결과"],
  ["engine", "ledger", "주문·체결·청산 내역"],
  ["ledger", "feedback", "발굴 장부 요약과 경로 비교"],
  ["feedback", "refine", "변경 근거가 있을 때만 전달하는 진단"],
  ["memory", "refine", "부모 전략과 관련된 과거 사례"],
  ["refine", "engine", "다시 시험할 자식 전략"],
  ["refine", "graph", "부모·자식 관계와 제안 근거"],
  ["engine", "memory", "동결 전략의 발굴·검증 결과"],
  ["engine", "graph", "구간별 평가 기록"],
  ["graph", "export", "전략 계보와 평가 연결 정보"],
  ["export", "summary", "실험별 집계"],
  ["summary", "export", "저장할 두 문장 요약"],
  ["graph", "backup", "실험별 연구 기록"],
  ["intake", "backup", "요청 처리 이력"],
];

// Pin source links to the version described here so line numbers stay meaningful.
const sourceRoot = "https://github.com/apple4ree/ARTE/blob/de1118561439c176e56b8ef2d8fd84ab7284c3c7/framework/";
const work = document.querySelector("#work");
const roleNav = document.querySelector("#roles");

function connections(id, outgoing) {
  const rows = links.filter(([from, to]) => (outgoing ? from : to) === id);
  const heading = outgoing ? "보내는 자료" : "받는 자료";
  const fallback = outgoing ? "NAS 백업 저장소에 보관" : "연구 실행 설정과 호가·체결 필드 목록";
  return `<section class="card exchange"><h3>${heading}</h3>${!rows.length ? `<p>${fallback}</p>` : rows.map(([from, to, data]) => {
    const target = outgoing ? to : from;
    const role = roles[target];
    return `<a href="#${target}">
      <span>${teams[role.team].name} · ${role.name}</span>
      <strong>${data}</strong></a>`;
  }).join("")}</section>`;
}

function render() {
  const hash = location.hash.slice(1);
  const id = Object.hasOwn(roles, hash) ? hash : teams.lab.start;
  const role = roles[id];
  const team = teams[role.team];
  const changedTeam = roleNav.dataset.currentTeam !== role.team;
  if (changedTeam) {
    document.querySelectorAll("[data-team]").forEach(button => {
      button.setAttribute("aria-pressed", button.dataset.team === role.team);
    });
    document.querySelector("#team-title").textContent = team.name + " · 역할 배치";
    document.querySelector("#team-note").textContent = team.note;
    roleNav.dataset.currentTeam = role.team;
    roleNav.innerHTML = Object.entries(roles)
      .filter(([, item]) => item.team === role.team)
      .map(([key, item]) => `<a href="#${key}">${item.name}</a>`).join("");
  }
  for (const anchor of roleNav.children) {
    if (anchor.hash === "#" + id) anchor.setAttribute("aria-current", "true");
    else anchor.removeAttribute("aria-current");
  }

  const profile = document.querySelector("#profile");
  const follow = profile.contains(document.activeElement);
  profile.innerHTML = `
    <div class="card brief">
      <div class="role-title"><h3 tabindex="-1">${role.name}</h3><span>${role.kind}</span></div>
      <p>${role.purpose}</p>
      <div class="card-grid modules">
        <section>
          <h4>${role.quote ? "처음 받는 자료 · Context" : "입력 자료"}</h4>
          <p>${role.context}</p>
          <h4>${role.quote ? "추가 조회" : "자료 처리"}</h4>
          <p>${role.lookup}</p>
        </section>
        <section class="pale">
          <h4>${role.quote ? "프롬프트 요약" : "처리 규칙"}</h4>
          <p>${role.instruction}</p>
          ${role.quote ? `<details><summary>프롬프트 원문 발췌</summary>
            <blockquote>${role.quote}</blockquote></details>` : ""}
        </section>
        <section>
          <h4>작업 환경</h4><p>${role.env}</p>
          <h4>${role.quote ? "프롬프트와 코드" : "관련 코드"}</h4>
          <a href="${sourceRoot}${role.source}">${role.quote ? "지시문" : "구현"} · ${role.source.split("#")[0]} ↗</a>
          ${role.wiring ? `<a href="${sourceRoot}${role.wiring}">자료 연결 · ${role.wiring.split("#")[0]} ↗</a>` : ""}
        </section>
      </div>
    </div>
    <div class="handoffs">
      ${connections(id, false)}
      <span class="hub">${role.name}</span>
      ${connections(id, true)}
    </div>
    <p class="caption">화살표는 프레임워크가 전달하는 자료를 나타냅니다. 연결된 역할을 눌러 앞뒤 단계를 볼 수 있어요.</p>`;
  if (follow) profile.querySelector("h3").focus({preventScroll: true});
}

function revealWork() {
  if (work.getBoundingClientRect().top < 0 || innerWidth <= 760)
    work.scrollIntoView({block: "start"});
}

document.querySelector("#back-teams").onclick = () => {
  document.querySelector('.teams [aria-pressed="true"]').focus({preventScroll: true});
  document.querySelector(".org").scrollIntoView({block: "start"});
};
for (const button of document.querySelectorAll("[data-team]")) {
  button.onclick = () => {
    const start = teams[button.dataset.team].start;
    if (location.hash === "#" + start) revealWork();
    else location.hash = start;
  };
}
window.addEventListener("hashchange", () => {
  render();
  revealWork();
});
render();
if (location.hash) work.scrollIntoView({block: "start"});
