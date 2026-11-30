(() => {
  "use strict";

  const DATA_URL = "representative-stock-feature-profile-meeting.json?v=20260821-v1";
  const $ = (selector) => document.querySelector(selector);
  const number = (value, digits = 0) => Number(value).toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const signed = (value, digits = 0) => `${Number(value) > 0 ? "+" : ""}${number(value, digits)}`;
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));

  let selectedCluster = "MK01";

  function renderHero(data) {
    const items = [
      [data.scope.clusters, "종목군"],
      [data.scope.representatives, "핵심 대표 종목"],
      [data.scope.s30_regions, "대표 종목 S30 구간"],
      [data.profile_store.symbol_days, "현재 Profile 종목-일"],
    ];
    $("#heroFacts").innerHTML = items.map(([value, label]) => `
      <article><b>${number(value)}</b><span>${escapeHtml(label)}</span></article>`).join("");
  }

  function renderTabs(data) {
    $("#clusterTabs").innerHTML = data.groups.map((group) => `
      <button type="button" role="tab" aria-selected="${group.cluster_id === selectedCluster}" data-cluster="${group.cluster_id}">
        <b>${group.cluster_id}</b><span>${escapeHtml(group.label)}</span>
      </button>`).join("");
    document.querySelectorAll("[data-cluster]").forEach((button) => {
      button.addEventListener("click", () => {
        selectedCluster = button.dataset.cluster;
        renderTabs(data);
        renderGroup(data);
      });
    });
  }

  function metric(label, value, note = "") {
    return `<div><span>${escapeHtml(label)}</span><b>${escapeHtml(value)}</b>${note ? `<small>${escapeHtml(note)}</small>` : ""}</div>`;
  }

  function renderGroup(data) {
    const group = data.groups.find((item) => item.cluster_id === selectedCluster);
    const profileMessage = group.profile_symbol_days
      ? `현재 Profile ${number(group.profile_symbol_days)} 종목-일`
      : "현재 Profile 저장 없음";
    $("#clusterSummary").innerHTML = `
      <div><span>${group.cluster_id} · ${escapeHtml(group.label)}</span><h3>대표 8개 vs 종목군 전체 ${number(group.core_symbols)}개</h3><p>대표는 수익구간 수가 아니라 종목군 중심성 순위로 고른 기존 핵심 대표입니다.</p></div>
      <div class="summary-metrics">
        ${metric("S30 중앙 구간 수", `${number(group.s30_region_median)}개`, `범위 ${number(group.s30_region_min)}~${number(group.s30_region_max)}개`)}
        ${metric("현재 Profile", profileMessage, group.profile_note)}
      </div>`;

    const max = Math.max(...group.representatives.map((item) => item.s30_regions), group.s30_region_median, 1);
    $("#representativeGrid").innerHTML = group.representatives.map((item) => {
      const profile = item.profile;
      const difference = item.s30_regions - group.s30_region_median;
      const differenceDigits = Number.isInteger(difference) ? 0 : 1;
      const profileText = profile.symbol_days
        ? `${number(profile.symbol_days)}일 · 수익 ${number(profile.profit)} / 손실 ${number(profile.loss)} / 배경 ${number(profile.background)}`
        : "현재 Profile에 선택된 anchor 없음";
      const horizons = data.horizons.map((horizon) => `
        <span><b>${horizon.label}</b>${number(item.horizon_regions[horizon.key])}</span>`).join("");
      return `
        <article class="representative-card">
          <header><span>CORE #${number(item.core_rank)}</span><small>${item.profile.symbol_days ? "PROFILE STORED" : "PROFILE NOT STORED"}</small></header>
          <h3>${escapeHtml(item.name)}</h3><code>${item.symbol}</code>
          <div class="region-count"><b>${number(item.s30_regions)}</b><span>S30 원본 수익구간</span></div>
          <div class="relative-bar"><i style="width:${(item.s30_regions / max) * 100}%"></i><em style="left:${(group.s30_region_median / max) * 100}%"></em></div>
          <p class="relative-note">종목군 중앙값 ${number(group.s30_region_median, differenceDigits)}개 대비 <b>${signed(difference, differenceDigits)}개</b></p>
          <dl>
            <div><dt>구간 길이</dt><dd>${number(item.median_length_ticks, 1)} ticks</dd></div>
            <div><dt>사후 최고 순수익</dt><dd>${number(item.median_oracle_net_bps, 1)} bps</dd></div>
            <div><dt>최고점-창끝 차이</dt><dd>${number(item.median_peak_end_gap_bps, 1)} bps</dd></div>
          </dl>
          <div class="horizon-counts">${horizons}</div>
          <footer><b>Feature Profile</b><span>${escapeHtml(profileText)}</span></footer>
        </article>`;
    }).join("");
  }

  function renderProfile(data) {
    const profile = data.profile_store;
    const cards = [
      [profile.symbol_days, "저장된 종목-일"],
      [profile.symbols, "저장된 종목"],
      [profile.anchors, "선택된 anchor"],
      [profile.catalog_features, "계산 Feature"],
      [`${profile.horizon_key} · ${profile.horizon_seconds}초`, "현재 수익 창"],
    ];
    $("#profileFacts").innerHTML = cards.map(([value, label]) => `
      <article><b>${escapeHtml(String(value))}</b><span>${escapeHtml(label)}</span></article>`).join("");
  }

  fetch(DATA_URL)
    .then((response) => response.ok ? response.json() : Promise.reject(new Error("data load failed")))
    .then((data) => {
      renderHero(data);
      renderTabs(data);
      renderGroup(data);
      renderProfile(data);
    })
    .catch(() => {
      $("#pageRoot").innerHTML = "<p class=\"load-error\">페이지 데이터를 읽지 못했습니다.</p>";
    });
})();
