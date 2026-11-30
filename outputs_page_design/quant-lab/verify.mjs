import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const failures = [];

function check(condition, label, detail = "") {
  if (!condition) failures.push(`${label}${detail ? ` · ${detail}` : ""}`);
}

function near(actual, expected, tolerance, label) {
  check(Math.abs(actual - expected) <= tolerance, label, `${actual} vs ${expected}`);
}

const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(root, "shared/data.js"), "utf8"), sandbox);
const data = sandbox.window.QUANT_DATA;
const equity = data.equity;
const metrics = data.metrics;

check(Boolean(data.synthetic), "가상 데이터 표시");
check(equity.length === 684, "시계열 관측치 수", String(equity.length));
check(equity[0].date === "2024-01-02", "시작일", equity[0].date);
check(equity.at(-1).date === "2026-08-14", "종료일", equity.at(-1).date);
near(equity[0].net, 100, 0.0001, "Net 시작 지수");
near(equity.at(-1).net, 164.832, 0.0001, "Net 종료 지수");
near(equity.at(-1).gross, 171.354, 0.0001, "Gross 종료 지수");
near(equity.at(-1).benchmark, 128.4, 0.0001, "Benchmark 종료 지수");

check(metrics.grossPnl - metrics.fees - metrics.slippage === metrics.netPnl, "Gross − 비용 = Net");
near(metrics.netPnl, 648320, 0.01, "Net PnL");
near(Math.min(...equity.map((point) => point.drawdown)), -11.86, 0.001, "최대 낙폭");
near(metrics.cagr / Math.abs(metrics.maxDrawdown), metrics.calmar, 0.01, "Calmar 산식");
near((141 / metrics.trades) * 100, metrics.winRate, 0.05, "승률 산식");

const elapsedYears = (new Date(equity.at(-1).date) - new Date(equity[0].date)) / (365.2425 * 864e5);
const calculatedCagr = ((equity.at(-1).net / equity[0].net) ** (1 / elapsedYears) - 1) * 100;
near(calculatedCagr, metrics.cagr, 0.05, "CAGR 산식");

const strategyReturns = equity.slice(1).map((point, index) => point.net / equity[index].net - 1);
const benchmarkReturns = equity.slice(1).map((point, index) => point.benchmark / equity[index].benchmark - 1);
const mean = (values) => values.reduce((sum, value) => sum + value, 0) / values.length;
const sampleSd = (values, average) => Math.sqrt(values.reduce((sum, value) => sum + (value - average) ** 2, 0) / (values.length - 1));
const strategyMean = mean(strategyReturns);
const benchmarkMean = mean(benchmarkReturns);
const strategySd = sampleSd(strategyReturns, strategyMean);
const benchmarkSd = sampleSd(benchmarkReturns, benchmarkMean);
const volatility = strategySd * Math.sqrt(252) * 100;
const sharpe = (strategyMean * 252 - 0.041) / (strategySd * Math.sqrt(252));
const downside = Math.sqrt(strategyReturns.filter((value) => value < 0).reduce((sum, value) => sum + value ** 2, 0) / strategyReturns.length) * Math.sqrt(252);
const sortino = (strategyMean * 252 - 0.041) / downside;
const covariance = strategyReturns.reduce((sum, value, index) => sum + (value - strategyMean) * (benchmarkReturns[index] - benchmarkMean), 0) / (strategyReturns.length - 1);
const correlation = covariance / strategySd / benchmarkSd;
near(volatility, metrics.volatility, 0.05, "연율 변동성");
near(sharpe, metrics.sharpe, 0.01, "Sharpe");
near(sortino, metrics.sortino, 0.01, "Sortino");
near(correlation, metrics.correlation, 0.01, "Benchmark 상관");

const monthEnds = new Map();
for (const point of equity) monthEnds.set(point.date.slice(0, 7), point.net);
let previous = 100;
const monthlyReturns = [...monthEnds.values()].map((value) => {
  const result = value / previous - 1;
  previous = value;
  return result;
});
const monthlyCompound = monthlyReturns.reduce((product, value) => product * (1 + value), 1) - 1;
check(monthlyReturns.length === 32, "월별 관측치 수", String(monthlyReturns.length));
check(monthlyReturns.filter((value) => value > 0).length === 23, "양수 월 수");
near(monthlyCompound * 100, 64.832, 0.001, "월별 복리와 누적 Net 일치");

for (const trade of data.trades) {
  const weekday = new Date(`${trade.date}T00:00:00Z`).getUTCDay();
  check(weekday > 0 && weekday < 6, `거래일 평일 여부 ${trade.id}`, trade.date);
  check(trade.entryIndex < trade.exitIndex, `진입이 청산보다 앞섬 ${trade.id}`);
  if (trade.addIndex !== null) check(trade.entryIndex < trade.addIndex && trade.addIndex < trade.exitIndex, `추가 진입 순서 ${trade.id}`);
  if (trade.partialIndex !== null) check(trade.entryIndex < trade.partialIndex && trade.partialIndex < trade.exitIndex, `부분 청산 순서 ${trade.id}`);
}

const htmlFiles = [
  ...fs.readdirSync(root).filter((file) => file.endsWith(".html")).map((file) => path.join(root, file)),
  ...fs.readdirSync(path.join(root, "variants")).filter((file) => file.endsWith(".html")).map((file) => path.join(root, "variants", file))
];
check(htmlFiles.filter((file) => file.includes(`${path.sep}variants${path.sep}`)).length === 12, "시안 HTML 수");

for (const file of htmlFiles) {
  const source = fs.readFileSync(file, "utf8");
  const ids = [...source.matchAll(/\sid=["']([^"']+)["']/g)].map((match) => match[1]);
  check(new Set(ids).size === ids.length, `중복 ID ${path.basename(file)}`);
  for (const match of source.matchAll(/(?:href|src)="([^"]+)"/g)) {
    const target = match[1];
    if (/^(https?:|data:|mailto:)/.test(target)) continue;
    if (target.startsWith("#")) {
      if (target.length > 1) check(new RegExp(`id=["']${target.slice(1)}["']`).test(source), `내부 hash ${path.basename(file)} ${target}`);
      continue;
    }
    const [relative, hash] = target.split("#");
    const resolved = path.resolve(path.dirname(file), relative);
    check(fs.existsSync(resolved), `로컬 링크 ${path.basename(file)} → ${target}`);
    if (hash && fs.existsSync(resolved) && resolved.endsWith(".html")) {
      check(new RegExp(`id=["']${hash}["']`).test(fs.readFileSync(resolved, "utf8")), `대상 hash ${path.basename(file)} → ${target}`);
    }
  }
}

const runtimeFiles = [
  ...htmlFiles,
  ...fs.readdirSync(path.join(root, "shared")).filter((file) => /\.(css|js)$/.test(file)).map((file) => path.join(root, "shared", file)),
  ...fs.readdirSync(path.join(root, "variants")).filter((file) => /\.(css|js)$/.test(file)).map((file) => path.join(root, "variants", file))
];
for (const file of runtimeFiles) {
  const externalUrls = [...fs.readFileSync(file, "utf8").matchAll(/https?:\/\/[^\s"')]+/g)].map((match) => match[0]).filter((url) => !url.startsWith("http://www.w3.org/2000/svg"));
  check(externalUrls.length === 0, `외부 런타임 URL ${path.basename(file)}`, externalUrls.join(", "));
}

const indexSource = fs.readFileSync(path.join(root, "index.html"), "utf8");
const indexJs = fs.readFileSync(path.join(root, "shared/index.js"), "utf8");
const comparisonSource = fs.readFileSync(path.join(root, "comparison.html"), "utf8");
const coreCss = fs.readFileSync(path.join(root, "shared/core.css"), "utf8");
const interactiveSources = [
  "shared/comparison.js",
  "variants/risk-audit.js",
  "variants/experiment-notebook.js",
  "variants/regime-map.js",
  "variants/trade-calendar.js"
].map((file) => fs.readFileSync(path.join(root, file), "utf8"));
check(indexSource.includes("/12 시안 준비됨"), "인덱스 시안 수 표기");
check((indexJs.match(/\.html"\]/g) || []).length === 12, "인덱스 시안 배열 수");
check((comparisonSource.match(/<tr/g) || []).length >= 13, "비교 matrix 12개 행");
check(fs.existsSync(path.join(root, "UI-STATES.md")), "운영 상태 명세 존재");
check(indexSource.includes("./UI-STATES.md"), "인덱스 운영 상태 명세 링크");
check(coreCss.includes("prefers-reduced-motion: reduce"), "모션 축소 설정");
check(coreCss.includes(":focus-visible"), "키보드 포커스 표시");
check(coreCss.includes("forced-colors: active"), "강제 고대비 모드");
for (const [index, source] of interactiveSources.entries()) {
  check(source.includes("aria-pressed"), `동적 선택 상태 ${index + 1}`);
}

if (failures.length) {
  console.error(`FAIL · ${failures.length} checks`);
  for (const failure of failures) console.error(`- ${failure}`);
  process.exitCode = 1;
} else {
  console.log("PASS · Quant Lab data, dates, links, accessibility states, and 12 variants are consistent.");
}
