(() => {
  "use strict";

  const el = id => document.getElementById(id);

  const put = (id, value) => {
    const node = el(id);
    if (node) node.textContent = value ?? "—";
  };

  const number = (value, digits = 2) =>
    typeof value === "number" && Number.isFinite(value)
      ? value.toFixed(digits)
      : "—";

  const label = value =>
    String(value ?? "Unavailable")
      .replaceAll("_", " ")
      .replace(/\b\w/g, c => c.toUpperCase());

  const factors = [
    "funding_conditions",
    "system_liquidity",
    "repo_market_pressure",
    "treasury_intermediation",
    "treasury_market_activity",
    "commercial_paper",
    "bank_funding",
    "global_dollar_funding"
  ];

  const dimensions = [
    "current_market_functioning",
    "underlying_vulnerability",
    "stress_transmission",
    "resilience_and_recovery"
  ];

  function append(parent, tag, value) {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.appendChild(node);
    return node;
  }

  async function load() {
    try {
      const response = await fetch(
        "/api/pressure/integrated",
        { cache: "no-store" }
      );

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const data = await response.json();

      if (!data.available) {
        put("integrated-badge", "Unavailable");
        put("integrated-date",
            "No completed integrated assessment available.");
        return;
      }

      const ai = data.interpretation || {};
      const scores = data.factors || {};

      put("integrated-score", number(data.score));

      put("integrated-coverage",
          number(data.coverage * 100, 0) + "%");

      const buffer =
        scores.system_liquidity?.buffer?.current_billions;

      put("integrated-buffer",
          typeof buffer === "number"
            ? "$" + number(buffer / 1000) + "T"
            : "—");

      put("integrated-badge",
          label(ai.current_market_functioning?.status));

      let status = "Assessment: " + data.assessment_date;

      if (data.newer_assessment_pending) {
        status += " · Newer assessment pending";
      }

      if (data.assessment_is_reconstructed) {
        status += " · Publication-aligned reconstruction";
      }

      put("integrated-date", status);
      put("integrated-headline", ai.headline);

      const comments = el("integrated-comment");
      comments.replaceChildren();

      for (const paragraph of ai.overall_comment || []) {
        append(comments, "p", paragraph);
      }

      const table = el("integrated-factors");
      table.replaceChildren();

      for (const key of factors) {
        const f = scores[key] || {};
        const row = document.createElement("tr");

        const values = [
          label(key),
          typeof f.weight === "number"
            ? number(f.weight * 100, 0) + "%"
            : "—",
          number(f.score),
          number(f.contribution),
          f.observation_date || "—"
        ];

        for (const value of values) {
          append(row, "td", value);
        }

        table.appendChild(row);
      }

      const analysis = el("integrated-dimensions");
      analysis.replaceChildren();

      for (const key of dimensions) {
        const item = ai[key] || {};

        const heading = document.createElement("p");
        append(heading, "strong",
          label(key) + ": " + label(item.status)
        );

        analysis.appendChild(heading);
        append(analysis, "p", item.comment || "Unavailable");
      }

      const watch = el("integrated-watch");
      watch.replaceChildren();

      for (const item of ai.what_to_watch || []) {
        append(watch, "li", item.comment);
      }

      put("integrated-history",
          ai.historical_interpretation?.comment);

      put("integrated-quality",
          ai.data_quality_comment?.comment);

    } catch (error) {
      put("integrated-badge", "Unavailable");
      put("integrated-date",
          "Unable to retrieve the stored assessment.");
      console.error("Integrated Liquidity Monitor", error);
    }
  }

  if (el("pressure-integrated-shadow")) {
    load();
  }
})();
