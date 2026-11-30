(() => {
  const catalogUrl = "evaluation-agent-prompts.json?v=20260729-exit29-v10";
  const roleNames = {
    evidence_integrity: "증거 무결성·인과성",
    pnl_ledger: "손익 장부",
    robustness: "강건성·민감도",
    tick_alpha_mechanism: "틱 알파 메커니즘",
    fill_selection_queue: "체결 선택·queue",
    lifecycle_attribution: "진입·청산 attribution",
    applicability_scope: "적용 범위",
    synthesis: "종합",
  };
  const lanes = [
    {
      title: "Integrity and ledger",
      description: "해석 전에 증거와 손익 장부가 성립하는지 확인",
      roles: ["evidence_integrity", "pnl_ledger"],
    },
    {
      title: "Robustness and mechanism",
      description: "수익의 강건성과 틱 신호 뒤 경제적 반응을 분리해 평가",
      roles: ["robustness", "tick_alpha_mechanism"],
    },
    {
      title: "Fill selection and lifecycle",
      description: "queue 체결 선택과 진입·청산 생애주기 책임을 평가",
      roles: ["fill_selection_queue", "lifecycle_attribution"],
    },
    {
      title: "Applicability",
      description: "실제 증거가 허용하는 시장·데이터 범위를 제한",
      roles: ["applicability_scope"],
    },
    {
      title: "Synthesis",
      description: "전문 보고서의 충돌과 누락 증거를 보존",
      roles: ["synthesis"],
    },
  ];

  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const detailSection = (title, text) => {
    const section = document.createElement("section");
    section.append(element("h4", "", title), element("p", "", text));
    return section;
  };

  const roleCard = (agent, index, catalog) => {
    const article = element(
      "article",
      `agent-card ${agent.kind === "synthesis" ? "is-synthesis" : "is-live"}`,
    );
    article.id = `${agent.id}-agent`;

    const header = document.createElement("header");
    const identity = document.createElement("div");
    identity.append(
      element("i", "", String(index).padStart(2, "0")),
      (() => {
        const wrap = document.createElement("div");
        wrap.append(
          element("span", "", agent.id),
          element("h3", "", roleNames[agent.id] || agent.purpose),
        );
        return wrap;
      })(),
    );
    header.append(
      identity,
      element(
        "em",
        "",
        agent.kind === "synthesis" ? "Synthesis Agent" : "Specialist Agent",
      ),
    );

    const body = element("div", "agent-card-body");
    const quote = document.createElement("blockquote");
    quote.append(
      element("b", "", "Role-specific directive"),
      document.createTextNode(agent.instruction),
    );

    const prompt = element("details", "canonical-prompt");
    const promptSummary = document.createElement("summary");
    promptSummary.append(
      document.createTextNode("실제 system prompt 전문"),
      element("span", "", `${catalog.skill.name} + assigned role`),
    );
    prompt.append(promptSummary, element("pre", "", agent.system_prompt));

    const evidence = element("details", "input-formulas");
    evidence.open = true;
    const evidenceSummary = document.createElement("summary");
    const toolCount = agent.tools ? agent.tools.length : 0;
    evidenceSummary.append(
      document.createTextNode("Agent가 받는 입력 데이터"),
      element(
        "span",
        "",
        `${agent.input_items.length}개 데이터 묶음${toolCount ? ` + ${toolCount}개 도구` : ""}`,
      ),
    );
    const evidenceBody = element("div", "", "");
    evidenceBody.dataset.inputBody = "";
    const inputGrid = element("div", "input-value-grid");
    agent.input_items.forEach((item) => {
      const card = document.createElement("article");
      card.append(
        element("h5", "", item.label),
        element("p", "", item.description),
      );
      inputGrid.append(card);
    });
    evidenceBody.append(
      element(
        "p",
        "input-formula-intro",
        "아래 데이터만 해당 역할에 전달됩니다. 세부 항목은 artifact에 실제로 존재하는 범위에서 제공됩니다.",
      ),
      inputGrid,
    );
    if (toolCount) {
      const toolGrid = element("div", "input-value-grid");
      agent.tools.forEach((tool) => {
        const card = document.createElement("article");
        card.append(
          element("h5", "", `${tool.source.label} · 역할 전용 도구`),
          element(
            "p",
            "",
            `${tool.source.description} Agent가 필요할 때 허용된 진단 묶음을 한 번에 하나씩 조회합니다.`,
          ),
        );
        toolGrid.append(card);
      });
      evidenceBody.append(
        element(
          "p",
          "input-formula-intro",
          "아래 중립 통계는 본문에 통째로 넣지 않고 역할 전용 read-only 도구로 제공합니다.",
        ),
        toolGrid,
      );
    }
    evidence.append(evidenceSummary, evidenceBody);

    const grid = element("div", "agent-detail-grid");
    grid.append(
      detailSection("목적", agent.purpose),
      detailSection(
        "유저 입력",
        agent.kind === "synthesis"
          ? "schema · role_id · subject · agent_reports"
          : "schema · role_id · evidence",
      ),
      detailSection(
        "구조화 출력",
        "연구 status, 영문 진단 한 단락, 전체 한국어 번역과 근거 findings를 작성하며 Python은 schema만 검증합니다.",
      ),
      detailSection(
        "권한",
        "연구 증거 분석만 수행하며 승격·배포·게이트 변경 권한은 없습니다.",
      ),
    );

    body.append(quote, prompt, evidence, grid);
    article.append(header, body);
    return article;
  };

  const render = (catalog) => {
    document.querySelector("[data-runtime-summary]").textContent =
      `${catalog.runtime.model} · ${catalog.runtime.reasoning_effort}`;
    document.querySelector("[data-skill-path]").textContent = catalog.skill.path;
    document.querySelector("[data-skill-outline]").textContent =
      `${catalog.skill.outline.join(" → ")} · SHA-256 ${catalog.skill.sha256.slice(0, 12)}…`;
    document.querySelector("[data-persistence-root]").textContent =
      catalog.persistence.root;

    const implementation = catalog.implementation;
    const featureUniverse = implementation.feature_universe;
    const setText = (selector, value) => {
      document.querySelector(selector).textContent = String(value);
    };
    const renderFeatureList = (selector, features) => {
      const container = document.querySelector(selector);
      container.replaceChildren(
        ...features.map((feature) => element("code", "", feature)),
      );
    };
    setText("[data-entry-candidate-count]", featureUniverse.entry_candidates.length);
    setText("[data-exit-candidate-count]", featureUniverse.exit_candidates.length);
    setText(
      "[data-entry-registered-count]",
      featureUniverse.entry_registered_compatibility.length,
    );
    setText(
      "[data-exit-registered-count]",
      featureUniverse.exit_registered_compatibility.length,
    );
    setText(
      "[data-entry-list-count]",
      `${featureUniverse.entry_candidates.length}개`,
    );
    setText(
      "[data-exit-list-count]",
      `${featureUniverse.exit_candidates.length}개`,
    );
    setText("[data-adapter-version]", implementation.adapter_version);
    setText(
      "[data-diagnostics-version]",
      implementation.evaluator.tick_alpha_diagnostics_schema,
    );
    renderFeatureList("[data-entry-features]", featureUniverse.entry_candidates);
    renderFeatureList("[data-exit-features]", featureUniverse.exit_candidates);

    const byId = new Map(catalog.agents.map((agent) => [agent.id, agent]));
    const container = document.querySelector("#agent-catalog");
    container.className = "";
    container.replaceChildren();
    let index = 1;
    lanes.forEach((lane) => {
      const heading = element("div", "agent-lane-title");
      heading.append(
        element("span", "", lane.title),
        element("b", "", lane.description),
      );
      const list = element("div", "agent-card-list");
      lane.roles.forEach((roleId) => {
        const agent = byId.get(roleId);
        if (!agent) throw new Error(`catalog role missing: ${roleId}`);
        list.append(roleCard(agent, index, catalog));
        index += 1;
      });
      container.append(heading, list);
    });
  };

  fetch(catalogUrl)
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then(render)
    .catch((error) => {
      const container = document.querySelector("#agent-catalog");
      container.className = "framework-note bad";
      container.textContent = `역할 catalog를 불러오지 못했습니다: ${error.message}`;
    });
})();
