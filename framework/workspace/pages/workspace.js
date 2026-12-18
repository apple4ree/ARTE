"use strict";

const portalOrigin = "https://project.damilab.cc";
const reader = document.createElement("iframe");
reader.hidden = true;
reader.title = "공개 Atlas 자료 연결";
reader.src = portalOrigin + "/arte-workspace-reader.html";
reader.referrerPolicy = "no-referrer";
let readerLoaded = false;
reader.addEventListener("load", () => {
  readerLoaded = true;
});
document.body.append(reader);

function atlasFetch(path) {
  return new Promise((resolve, reject) => {
    const channel = new MessageChannel();
    const timeout = setTimeout(
      () => finish(new Error("Atlas 연결이 지연됐습니다. 다시 시도하세요.")),
      60000,
    );
    function finish(error, buffer) {
      clearTimeout(timeout);
      reader.removeEventListener("load", send);
      channel.port1.close();
      if (error) reject(error);
      else resolve(new Response(buffer));
    }
    function send() {
      reader.contentWindow.postMessage({ atlasPath: path }, portalOrigin, [
        channel.port2,
      ]);
    }
    channel.port1.onmessage = (event) => {
      if (event.data.buffer instanceof ArrayBuffer)
        finish(null, event.data.buffer);
      else
        finish(
          new Error(event.data.error || "Atlas 자료를 불러오지 못했습니다."),
        );
    };
    if (readerLoaded) send();
    else reader.addEventListener("load", send, { once: true });
  });
}

const $ = (s) => document.querySelector(s);
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const number = (n) => (n == null ? "—" : Math.round(n).toLocaleString("ko-KR"));
const netClass = n => n < 0 ? "negative" : n > 0 ? "positive" : "";
const money = (n) =>
  n == null ? "—" : Math.round(Math.abs(n)) === 0 ? "0" : (n > 0 ? "+" : "−") + number(Math.abs(n));

const runStates = {
  OOS2_COMPLETE: "OOS2 완료",
  OOS2_RUNNING: "OOS2 실행 중",
  STOPPED_MEMORY_GUARD: "메모리 보호로 중단",
  FINAL_COMPLETE: "Final 완료",
};
function savedState(r) {
  return (r.stale || r.state?.endsWith("_RUNNING") ? "마지막 기록 · " : "") + (runStates[r.state] || r.state);
}
const seoulTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const timeLabel = (t) => t ? seoulTime.format(new Date(t)).replaceAll("-", "/") + " KST" : "—";
// 저장된 실행의 launch.json에서 확인한 실험 조건. 같은 조건의 재실행은 시작 시각으로 구분한다.
const savedRunNames = new Map([
  ["arte-v02-alignment", "v0.2 · 진입 패턴 일치도 점검"],
  ["arte-v02-refine-replay", "v0.2 · 정제 전략 재생"],
  ["arte-v02-refine", "v0.2 · 거래 장부 기반 정제"],
  ["arte-v02-demo", "v0.2 · 최초 시장 관측"],
  ["augsep_d5_j3_v3_f6_rebound_handwritten_r2_min05", "급락 뒤 반등 · 8~9월"],
  ["augsep_d5_j3_v3_f6_4x3_r2_trail1pct_min05_active40", "1% 추적 청산 · 8~9월 가설 4개"],
  ["augsep_d5_j3_v3_f6_6x3_r2_trail1pct_min05_active40", "1% 추적 청산 · 8~9월 가설 6개"],
  ["augsep_d5_j3_v3_f6_4x3_r2_noexs_lat100_longexit", "장 마감까지 보유 허용 · 8~9월 가설 4개"],
  ["augsep_d5_j3_v3_f6_6x3_r2_noexs_lat100_longexit", "장 마감까지 보유 허용 · 8~9월 가설 6개"],
  ["augsep_d5_j3_v3_f6_4x3_r2_noexs_lat100", "정제 전략의 청산 규칙 선택 · 8~9월"],
  ["allstocks_4x3_fo3_r3b2_d2_v2_o2_nas18_trailing900_noexs_lat100_free", "청산 탐색 끔 · 정제 3회"],
  ["allstocks_4x3_fo3_r3b2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_free", "청산 탐색 · 스프레드 제한 없이 정제 3회"],
  ["allstocks_4x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_free", "청산 탐색 · 스프레드 제한 없이 정제 2회"],
  ["allstocks_4x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_top3", "수익 상위 3건을 빼고 전략 선정"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_ind", "청산 탐색 · 기술 지표 추가"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100", "청산 탐색 · 주문 지연 100ms"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat25", "청산 탐색 · 주문 지연 25ms"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch", "청산 탐색 · 기본 설정"],
]);

function runLabel(r) {
  const stamp = /_(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})\d{2}Z$/.exec(r.id);
  const stem = stamp ? r.id.slice(0, stamp.index) : r.id;
  const name = r.displayName?.trim() || savedRunNames.get(stem.replace(/_s\d+$/, "")) || stem.replaceAll("_", " ");
  return stamp ? `${name} · 실행 ${stamp[1]}/${stamp[2]}/${stamp[3]} ${stamp[4]}:${stamp[5]} UTC` : name;
}

function evaluationFor(graph, id, stage) {
  return graph.evaluations.find(e => e.strategy === id && e.stage === stage);
}
function matchLabel(fills) {
  if (!fills) return "패턴 일치도 기록 없음";
  return fills.total ? "패턴 일치 체결 " + number(fills.matched) + " / " + number(fills.total) + "건" : "체결 없음";
}
function evidence(graph, id, stage) {
  const result = evaluationFor(graph, id, stage);
  const schema = graph.schemas.find(s => s.strategies.includes(id) &&
    (!result?.match || s.pattern_id === result.match.pattern_id));
  const rows = [];
  if (result?.match) {
    for (const [name, counts] of [["진입 판단", result.match.decisions], ["체결", result.match.fills]]) {
      if (counts) rows.push([name, "전체 " + number(counts.total) + "건 중 일치 " + number(counts.matched)
        + " · 불일치 " + number(counts.different) + " · 확인 불가 " + number(counts.unknown)]);
    }
  } else rows.push(["패턴 일치도", "이 구간의 측정 기록 없음"]);
  const o = result?.overlap;
  if (o?.kept != null) rows.push(["부모 대비 체결", "유지 " + number(o.kept) + " · 제외 " + number(o.dropped) + " · 신규 " + number(o.new)]);
  if (schema) rows.push(["시장 사건", schema.pattern_id + " · " + schema.event],
    ["관측 환경", schema.context], ["특성", schema.qualities?.join(" · ")],
    ["예상 방향", schema.direction], ["출력", schema.output]);
  else rows.push(["가설", "연결된 가설 없음"]);
  return '<dl class="facts">' + rows.map(([k,v]) => '<dt>' + k + '</dt><dd>' + esc(v || "—") + '</dd>').join("") + '</dl>';
}
