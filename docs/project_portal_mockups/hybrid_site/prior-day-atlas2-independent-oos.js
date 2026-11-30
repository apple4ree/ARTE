"use strict";

const DATA_URL = document.body.dataset.reportUrl || "prior-day-atlas2-independent-oos-preflight.json";
const integer = new Intl.NumberFormat("ko-KR");

function esc(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

function render(data) {
  const coverage = data.coverage;
  const performance = data.performance;
  document.querySelector("#heroMetrics").innerHTML = [
    ["완전 거래일", `${coverage.complete_dates}/${coverage.required_dates}`, "필수 5거래일"],
    ["완전 패키지", `${coverage.fully_covered_package_observations}/${data.sealed_candidate.package_observations}`, "63개 봉인 관측"],
    ["변환 target 셀", `${coverage.converted_target_symbol_date_cells}/${coverage.required_unique_symbol_date_cells}`, "실행 동등 입력"],
    ["성능 상태", "N/A", performance.status],
  ].map(([label, value, note]) => `<article class="hero-metric"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></article>`).join("");

  document.querySelector("#headlineAnswer").textContent = `독립 OOS 성능은 ${performance.status}입니다. 완전한 날짜 ${coverage.complete_dates}/${coverage.required_dates}, 완전한 패키지 ${coverage.fully_covered_package_observations}/${data.sealed_candidate.package_observations}이므로 수익·시도·체결 지표는 모두 null로 보존했습니다. 이는 성능 0이 아니라 미계산입니다.`;

  document.querySelector("#coverageGrid").innerHTML = [
    ["완전 날짜", `${coverage.complete_dates}/${coverage.required_dates}`, "5일 모두 175개 target이 필요"],
    ["변환 target 셀", `${coverage.converted_target_symbol_date_cells}/${coverage.required_unique_symbol_date_cells}`, "canonical replay에 바로 쓸 수 있는 셀"],
    ["원시 양쪽 피드 셀", `${coverage.raw_dual_feed_target_symbol_date_cells}/${coverage.required_unique_symbol_date_cells}`, "체결과 10단계 호가가 동시에 존재"],
    ["완전 패키지 관측", `${coverage.fully_covered_package_observations}/${data.sealed_candidate.package_observations}`, "부분 overlap 패키지도 점수화하지 않음"],
  ].map(([label, value, note]) => `<article class="coverage-card"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></article>`).join("");

  document.querySelector("#dateRows").innerHTML = coverage.date_rows.map((row) => `<tr><td class="hash">${esc(row.date)}</td><td>${integer.format(row.required_target_symbols)}</td><td>${integer.format(row.converted_parquet_symbols)}</td><td>${integer.format(row.converted_target_symbols)}</td><td>${integer.format(row.raw_trade_symbols)}</td><td>${integer.format(row.raw_book_symbols)}</td><td>${integer.format(row.raw_dual_target_symbols)}</td><td class="${row.exact_complete ? "positive" : "negative"}">${row.exact_complete ? "COMPLETE" : "MISSING"}</td></tr>`).join("");

  document.querySelector("#performanceBanner").innerHTML = `<strong>성능 지표: N/A / NOT COMPUTED</strong><br>양수 패키지, 시도, 체결, 합산 queue net bps, 시도당 평균은 모두 값이 없습니다. 누락 커버리지를 0으로 채우거나 2026-04-27의 일부 원시 종목만 실행하면 선택된 63개 코호트와 실행 계약이 달라집니다.`;

  const failures = data.collector_failure_evidence.map((row) => `<article class="failure-card"><span>${esc(row.date)}</span><strong>${row.subscription_limit_failure ? "구독 상한으로 수집 중단" : "필수 로그 증거 없음"}</strong><p>${row.exists ? `양쪽 피드 80 registrations 요청, 로그 기재 한도 약 40. 수집 전에 종료되었습니다.` : "collector 로그 파일도 존재하지 않습니다."}</p></article>`);
  failures.push(`<article class="failure-card"><span>${esc(data.other_later_input.date)}</span><strong>호가만 ${integer.format(data.other_later_input.raw_book_symbols)}종목</strong><p>체결 피드는 ${integer.format(data.other_later_input.raw_trade_symbols)}종목입니다. quote-only 입력은 snapshot-queue 실행과 동등하지 않습니다.</p></article>`);
  document.querySelector("#failureGrid").innerHTML = failures.join("");

  document.querySelector("#requireList").innerHTML = [
    ["날짜·종목", `${data.required_before_open.dates.join(" · ")}의 175종목 전수`],
    ["두 원시 피드", data.required_before_open.feeds.join(" + ")],
    ["동일 실행 계약", `${data.required_before_open.frozen_axes.join(" · ")} 고정`],
  ].map(([title, body]) => `<article><b>${esc(title)}</b><p>${esc(body)}</p></article>`).join("");

  document.querySelector("#sourceList").innerHTML = [
    `status · ${data.status}`,
    `selection end · ${data.selection_end}`,
    `manifest sha256 · ${data.sealed_candidate.manifest_sha256}`,
    `development audit sha256 · ${data.sealed_candidate.development_audit_sha256}`,
    `predicate reselected for OOS · ${data.sealed_candidate.predicates_reselected_for_oos}`,
    `partial one-day may be independent OOS · ${data.claim_boundary.partial_one_day_result_may_be_called_independent_oos}`,
    `quote-only may be execution-equivalent · ${data.claim_boundary.quote_only_result_may_be_called_execution_equivalent}`,
    `decision · ${data.decision}`,
  ].map((value) => `<code>${esc(value)}</code>`).join("");
}

fetch(DATA_URL, {cache: "no-store"}).then((response) => {
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}).then(render).catch((error) => {
  document.querySelector("#headlineAnswer").innerHTML = `<span class="error">OOS 사전 점검을 불러오지 못했습니다: ${esc(error.message)}</span>`;
});
