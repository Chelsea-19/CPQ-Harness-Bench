(async function () {
  const provSel = document.getElementById("providerSelect");
  const splitSel = document.getElementById("splitSelect");
  const lbBody = document.querySelector("#leaderboardTable tbody");
  const casesBody = document.querySelector("#casesTable tbody");

  let data = null;
  try {
    const resp = await fetch("data/phase9.json");
    if (resp.ok) data = await resp.json();
  } catch (e) {
    console.warn("phase9.json not yet published:", e);
  }

  function fmtPct(v) {
    return v === null || v === undefined ? "NA" : (v * 100).toFixed(1) + "%";
  }

  function render() {
    if (!data || !data.report) {
      lbBody.innerHTML = '<tr><td colspan="7" class="muted">Phase 9 results are being finalized. Run <code>python -m scripts.publish_phase9</code> after export.</td></tr>';
      return;
    }
    const p = provSel.value;
    const s = splitSel.value;
    const arms = data.report.splits[s][p];
    lbBody.innerHTML = ["m_full", "frozen_v22", "verified_v22", "candidate_v3"].map(arm => {
      const d = arms[arm];
      const m = d.metrics;
      const ci = `[${(d.wilson_ci_95[0]*100).toFixed(1)}%, ${(d.wilson_ci_95[1]*100).toFixed(1)}%]`;
      const pv = d.mcnemar_vs_baseline && d.mcnemar_vs_baseline.p_value !== undefined ? d.mcnemar_vs_baseline.p_value.toFixed(4) : "NA";
      return `<tr><td><strong>${arm}</strong></td><td>${fmtPct(m.tsr)}</td><td>${ci}</td><td>${fmtPct(m.recovery_rate)}</td><td>${fmtPct(m.regression_rate)}</td><td>${fmtPct(m.net_recovery_gain)}</td><td>${pv}</td></tr>`;
    }).join("");

    const eps = (data.public_40_episodes || []).filter(r => r.provider === p);
    casesBody.innerHTML = eps.map(r => {
      const cell = arm => {
        const a = r.arms[arm];
        return `<span class="${a.success ? 'badge-ok' : 'badge-bad'}">${a.declared_outcome}</span>`;
      };
      return `<tr><td>${r.task_id}</td><td>${r.category}</td><td>${r.expected_outcome}</td><td>${cell('m_full')}</td><td>${cell('frozen_v22')}</td><td>${cell('verified_v22')}</td><td>${cell('candidate_v3')}</td></tr>`;
    }).join("");
  }

  provSel.addEventListener("change", render);
  splitSel.addEventListener("change", render);
  render();
})();
