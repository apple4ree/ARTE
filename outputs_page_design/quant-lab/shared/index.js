(function () {
  "use strict";

  const variants = [
    ["01", "리서치 리포트", "근거와 검증 과정을 논문처럼 차분히 읽어 내려가는 구조", "research-report.html"],
    ["02", "차트 퍼스트", "성과 곡선과 거래 차트가 화면의 중심이 되는 분석 워크스페이스", "chart-first.html"],
    ["03", "퀀트 터미널", "많은 지표와 상태를 빠르게 훑는 고밀도 다크 인터페이스", "quant-terminal.html"],
    ["04", "운용 보고서", "외부 공개와 정기 리포팅에 적합한 절제된 성과 보고서", "fund-report.html"],
    ["05", "전략 스토리", "시장 가설에서 대표 거래까지 하나의 서사로 연결하는 페이지", "strategy-story.html"],
    ["06", "거래 리플레이", "진입 전후의 신호와 체결을 시간 순서대로 탐색하는 경험", "trade-replay.html"],
    ["07", "알고리즘 비교", "여러 전략의 수익과 리스크를 같은 기준에서 비교하는 구조", "algorithm-compare.html"],
    ["08", "퍼블릭 프로필", "핵심 성과와 작동 원리를 간결하게 공개하는 미니멀 프로필", "public-profile.html"],
    ["09", "리스크 감사", "수익보다 낙폭·회복·민감도·실패 거래를 먼저 검토하는 레드팀 화면", "risk-audit.html"],
    ["10", "실험 노트북", "버전 이력·ablation·실행 조건으로 연구 재현성과 변화 근거를 남기는 화면", "experiment-notebook.html"],
    ["11", "시장 국면 지도", "변동성·breadth 상태 공간에서 거래와 실패가 발생한 위치를 탐색하는 화면", "regime-map.html"],
    ["12", "거래 캘린더", "월·일별 거래 밀도에서 특정 하루와 개별 체결 맥락으로 내려가는 장부 화면", "trade-calendar.html"]
  ];

  const grid = document.getElementById("variant-grid");
  const ready = new Set([
    "research-report.html",
    "chart-first.html",
    "quant-terminal.html",
    "fund-report.html",
    "strategy-story.html",
    "trade-replay.html",
    "algorithm-compare.html",
    "public-profile.html",
    "risk-audit.html",
    "experiment-notebook.html",
    "regime-map.html",
    "trade-calendar.html"
  ]);

  variants.forEach(([number, title, description, file]) => {
    const card = document.createElement(ready.has(file) ? "a" : "article");
    card.className = `variant-card${ready.has(file) ? " ready" : ""}`;
    if (ready.has(file)) card.href = `./variants/${file}`;
    else card.setAttribute("aria-disabled", "true");
    card.innerHTML = `
      <div class="variant-top">
        <span class="variant-number">${number}</span>
        <span class="variant-status">${ready.has(file) ? "Open study ↗" : "In progress"}</span>
      </div>
      <div class="variant-preview" aria-hidden="true"><div class="preview-main"></div><div class="preview-side"></div></div>
      <h3>${title}</h3>
      <p>${description}</p>`;
    grid.appendChild(card);
  });

  document.getElementById("ready-count").textContent = ready.size;
})();
