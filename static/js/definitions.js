// Derivation popups (spec Section 7, 3b rules 5 and 6): for each metric, the formula, the same
// formula with the current numbers, a plain-English explanation, and the conventions used.
// Every number comes from `js`, the computeAll result for the returns on screen (edited or not).

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A number written for TeX: fixed decimals, or scientific notation for very small values. */
export function tx(x, digits = 4) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "\\text{n/a}";
  if (x !== 0 && Math.abs(x) < 1e-3) {
    const [mant, exp] = x.toExponential(digits - 1).split("e");
    return `${mant}\\times 10^{${Number(exp)}}`;
  }
  return x.toFixed(digits);
}

/** A decimal return written as a percent for TeX: 0.1324 -> 13.24\% */
export function tp(x, digits = 2) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "\\text{n/a}";
  return `${(x * 100).toFixed(digits)}\\%`;
}

function plainPct(x, digits = 2) {
  return Number.isFinite(x) ? `${(x * 100).toFixed(digits)}%` : "n/a";
}

function longDate(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}, ${y}`;
}

const RF_CONVENTION =
  "Risk-free rate: the 3-month T-bill (FRED DTB3). Its discount quote d is turned into a bond-equivalent " +
  "yield y = 365d / (360 − 91d), then into a per-period rate (1 + y)^(1/P) − 1 (compounded, not y / P). " +
  "Daily series use the last available quote; monthly series use the quote on the first available date of " +
  "each month.";

const SQRT_P =
  "Scaling by √P assumes returns are uncorrelated from one period to the next; the Std Deviation popup " +
  "shows how much autocorrelation changes that.";

/**
 * Each entry returns { formula, substituted, explanation, conventions, extras? } where formula and
 * substituted are TeX strings, extras is a list of { title, tex?, text? }.
 */
export const DEFINITIONS = {
  annualized_return: ({ js, P, tcrit }) => ({
    formula: String.raw`\text{CAGR} = \Bigl(\prod_{t=1}^{N}(1+r_t)\Bigr)^{P/N} - 1`,
    substituted: String.raw`\bigl(${tx(1 + js.cumulative, 6)}\bigr)^{${P}/${js.n}} - 1 = ${tp(js.cagr)}`,
    explanation:
      `The constant yearly growth rate that turns $100 into the ending wealth of $${(100 * (1 + js.cumulative)).toFixed(2)} ` +
      `over these ${js.n} periods. Each return compounds on the one before, so this is the rate an ` +
      `investor actually earned per year, not the average of the returns.`,
    conventions: [
      "Returns are always compounded, never added: row totals, year-to-date figures and this number multiply (1 + r).",
      `P = ${P} periods per year (252 for daily, 12 for monthly) and N = ${js.n} periods in the sample.`,
      "In the monthly view of a daily fund, months whose daily returns are incomplete are left out.",
    ],
    extras: [
      {
        title: "Volatility drag: why the average return is higher than CAGR",
        tex: String.raw`\bar r P - \tfrac12\bigl(s\sqrt{P}\bigr)^2 = ${tp(js.annMean)} - ${tp(js.halfVariance)} = ${tp(js.approxGeometric)} \;\approx\; \text{CAGR} = ${tp(js.cagr)}`,
        text: `The arithmetic average, annualized, is ${plainPct(js.annMean)}. Swings cost compounding about ` +
          `half the variance, ${plainPct(js.halfVariance)} a year, which predicts ${plainPct(js.approxGeometric)}; ` +
          `the actual gap between the average and CAGR is ${plainPct(js.dragGap)}.`,
      },
      {
        title: "How precisely the average return is known",
        tex: String.raw`\bar r \pm t_{0.975,\,N-1}\frac{s}{\sqrt N} = ${tx(js.mean, 5)} \pm ${tx(tcrit, 3)} \times ${tx(js.se, 5)} = [${tx(js.ciLow, 5)},\ ${tx(js.ciHigh, 5)}]`,
        text: `Per period, with a 95% interval from the t-distribution with N − 1 = ${js.n - 1} degrees of freedom. ` +
          `Annualized (× ${P}), the interval is ${plainPct(js.ciLow * P)} to ${plainPct(js.ciHigh * P)}` +
          (js.ciLow < 0 && js.ciHigh > 0 ? ": it includes zero, so this sample cannot rule out a true average of zero." : "."),
      },
    ],
  }),

  sharpe: ({ js, P }) => ({
    formula: String.raw`\text{Sharpe} = \frac{P\,\bar x}{\sqrt{P}\,s_x}, \qquad x_t = r_t - r_{f,t}`,
    substituted: String.raw`\frac{${P} \times ${tx(js.meanExcess, 6)}}{\sqrt{${P}} \times ${tx(js.sdExcess, 6)}} = \frac{${tp(js.annMeanExcess)}}{${tp(js.annVolExcess)}} = ${tx(js.sharpe, 2)}`,
    explanation:
      "Return earned above cash for each unit of volatility taken. The fund's return minus the T-bill " +
      "return in each period gives the excess return x; its annualized average is divided by its " +
      "annualized standard deviation.",
    conventions: [
      RF_CONVENTION,
      `Numerator: arithmetic mean of excess returns × P. Denominator: sample standard deviation of excess returns (divided by N − 1 = ${js.n - 1}) × √P.`,
      SQRT_P,
    ],
  }),

  std_dev: ({ js, P, q }) => ({
    formula: String.raw`s\sqrt{P}, \qquad s = \sqrt{\frac{\sum_{t=1}^{N}(r_t-\bar r)^2}{N-1}}`,
    substituted: String.raw`\sqrt{\frac{${tx(js.sumSqDev, 6)}}{${js.n - 1}}} \times \sqrt{${P}} = ${tx(js.sd, 6)} \times ${tx(Math.sqrt(P), 4)} = ${tp(js.annVol)}`,
    explanation:
      "How widely returns spread around their average, scaled to a year. Each period's distance from the " +
      "average is squared, the squares are averaged (over N − 1), and the square root brings it back to " +
      "return units.",
    conventions: [
      "Total returns, not excess returns (decided 20 November). The Sharpe ratio's denominator uses excess returns instead.",
      "Divided by N − 1 (the sample estimate), not N.",
      SQRT_P,
    ],
    extras: [
      {
        title: `Autocorrelation check (lags 1 to ${q})`,
        tex: js.autocorrs.map((v, k) => String.raw`\hat\rho_{${k + 1}} = ${tx(v, 3)}`).join(String.raw`,\quad `),
        text: "Each ρ̂ is how much one period's return echoes the return k periods earlier. Positive echoes " +
          "make yearly risk larger than √P implies; negative echoes make it smaller.",
      },
      {
        title: "Autocorrelation-adjusted volatility",
        tex: String.raw`\sqrt{P\,s^2\Bigl[1 + 2\sum_{k=1}^{${q}}\bigl(1-\tfrac{k}{P}\bigr)\hat\rho_k\Bigr]} = ${tp(js.adjVol)} \quad\text{vs}\quad s\sqrt{P} = ${tp(js.annVol)}`,
        text: Number.isFinite(js.adjVol)
          ? `Allowing for the echoes above, yearly volatility is ${plainPct(js.adjVol)} rather than ${plainPct(js.annVol)}.`
          : "Not available for this sample (too few observations, or the adjustment came out negative).",
      },
    ],
  }),

  max_drawdown: ({ js, data, dates, startDate, unit }) => {
    const peakDate = js.peakIndex === 0 ? startDate : dates[js.peakIndex - 1];
    const troughDate = dates[js.mddIndex];
    return {
      formula: String.raw`W_t = 100\prod_{k\le t}(1+r_k),\quad \text{HWM}_t = \max_{j\le t} W_j,\quad \text{DD}_t = \frac{W_t}{\text{HWM}_t} - 1,\quad \text{MDD} = \min_t \text{DD}_t`,
      substituted: String.raw`\frac{W_{\text{trough}}}{\text{HWM}} - 1 = \frac{${tx(js.troughValue, 2)}}{${tx(js.peakValue, 2)}} - 1 = ${tp(js.maxDrawdown)}`,
      explanation:
        js.maxDrawdown < 0
          ? `The deepest fall from a previous high. Wealth peaked at $${js.peakValue.toFixed(2)} on ${longDate(peakDate)} ` +
            `and fell to $${js.troughValue.toFixed(2)} on ${longDate(troughDate)}` +
            (js.mddOngoing ? "; it has not recovered by the last observation (ongoing)." : ".") +
            ` The longest time spent below a previous high was ${js.longestPeriods} ${unit}` +
            (js.longestDays !== null ? ` (${js.longestDays} calendar days)` : "") +
            (js.longestOngoing ? ", still ongoing." : ".")
          : "Wealth never fell below a previous high in this sample, so there is no drawdown.",
      conventions: [
        "Wealth starts at W₀ = 100, and that starting value counts as a high-water mark.",
        "A drawdown not yet recovered by the last observation still counts and is flagged ongoing.",
        "Time underwater is counted in periods, with calendar days shown alongside.",
      ],
    };
  },

  sortino: ({ js, P, unit }) => ({
    formula: String.raw`\text{Sortino} = \frac{P\,\bar x}{\sqrt{P}\,\text{DD}}, \qquad \text{DD} = \sqrt{\frac1N\sum_{t=1}^{N}\min(x_t,0)^2}`,
    substituted: String.raw`\text{DD} = \sqrt{\frac{${tx(js.sumSqDown, 6)}}{${js.n}}} = ${tx(js.downside, 6)}, \qquad \frac{${tp(js.annMeanExcess)}}{${tx(js.downside, 6)}\times\sqrt{${P}}} = ${tx(js.sortino, 2)}`,
    explanation:
      `Like Sharpe, but only shortfalls below the T-bill count as risk. ${js.downPeriods} of the ${js.n} ${unit} ` +
      "were below the T-bill; their squared shortfalls are averaged over all periods." +
      (js.downPeriods < 30 ? " With fewer than 30 down periods this figure rests on a small sample." : ""),
    conventions: [
      "Target = the risk-free rate (same T-bill series as Sharpe).",
      `Downside deviation averages over all N = ${js.n} periods, not only the down ones, and divides by N, not N − 1.`,
      "A warning appears below 30 down periods.",
    ],
  }),

  sp500_corr: ({ js, data }) => ({
    formula: String.raw`r_{xy} = \frac{\sum_t (x_t-\bar x)(y_t-\bar y)}{\sqrt{\sum_t (x_t-\bar x)^2\,\sum_t (y_t-\bar y)^2}}`,
    substituted: String.raw`\frac{${tx(js.corrSxy, 6)}}{\sqrt{${tx(js.corrSxx, 6)} \times ${tx(js.corrSyy, 6)}}} = ${tx(js.corr, 3)}, \qquad N = ${js.corrN}`,
    explanation:
      "How closely the fund moves with the S&P 500, from −1 (always opposite) to +1 (always together). " +
      "x is the fund's return and y SPY's total return over exactly the same periods.",
    conventions: [
      "SPY adjusted close (dividends reinvested) stands in for the S&P 500.",
      data.view === "monthly"
        ? "Monthly: SPY's monthly returns are compounded from its daily returns; incomplete months are left out."
        : "Daily: SPY's return over the same interval as each fund return.",
      "Periods with no SPY value are skipped; N shows how many periods were used.",
    ],
  }),

  adjusted_sortino: ({ js }) => ({
    formula: String.raw`\text{Adjusted Sortino} = \frac{\text{Sortino}}{\sqrt 2}`,
    substituted: String.raw`\frac{${tx(js.sortino, 4)}}{${tx(Math.SQRT2, 4)}} = ${tx(js.adjustedSortino, 2)} \quad\text{vs Sharpe } ${tx(js.sharpe, 2)}`,
    explanation:
      "Dividing by √2 puts Sortino on roughly the same scale as Sharpe (for symmetric returns the downside " +
      "deviation is about the standard deviation divided by √2). Adjusted Sortino above Sharpe suggests " +
      "losses are lighter than gains; it does not prove the returns are positively skewed.",
    conventions: ["A scaling convention, not a separate estimate: it inherits every Sortino convention."],
  }),

  calmar: ({ js }) => ({
    formula: String.raw`\text{Calmar} = \frac{\text{CAGR}}{|\text{MDD}|}`,
    substituted: String.raw`\frac{${tp(js.cagr)}}{${tp(Math.abs(js.maxDrawdown))}} = ${tx(js.calmar, 2)}`,
    explanation:
      "Yearly growth earned per unit of the worst fall. A Calmar of 1 means the fund grew each year by as " +
      "much as its deepest drawdown." + (js.maxDrawdown < 0 ? "" : " Undefined here: there was no drawdown."),
    conventions: ["Computed over the window shown only (no fixed 36-month version for now)."],
  }),

  skew_kurt: ({ js, data }) => ({
    formula: String.raw`G_1 = \frac{m_3}{m_2^{3/2}}\cdot\frac{\sqrt{N(N-1)}}{N-2}, \quad G_2 = \frac{(N+1)\bigl(\tfrac{m_4}{m_2^2}-3\bigr)+6}{(N-2)(N-3)}(N-1), \quad m_k = \frac1N\sum_t (r_t-\bar r)^k`,
    substituted: String.raw`m_2 = ${tx(js.m2, 4)},\; m_3 = ${tx(js.m3, 4)},\; m_4 = ${tx(js.m4, 4)} \;\Rightarrow\; G_1 = ${tx(js.skewness, 3)},\; G_2 = ${tx(js.excessKurtosis, 3)}`,
    explanation:
      "Skewness measures lopsidedness: positive means the big moves tend to be gains. Excess kurtosis " +
      "measures fat tails: positive means extreme moves happen more often than a normal distribution " +
      "would predict. A normal distribution scores 0 on both." +
      (data.metrics.skew_kurt.small_sample_warning ? ` With N = ${js.n}, both estimates are unstable.` : ""),
    conventions: [
      "Sample bias-adjusted versions: adjusted Fisher-Pearson skewness G1 and bias-adjusted excess kurtosis G2.",
      "Computed on total returns.",
    ],
  }),
};

// ---------------------------------------------------------------------------
// Milestone 4: VaR and CVaR popups (rule 9) and the "How this is built" panels
// ---------------------------------------------------------------------------

function orderStats(r, level = 0.05) {
  const a = r.slice().sort((x, y) => x - y);
  const h = (a.length - 1) * level;
  const lo = Math.floor(h);
  return { a, h, lo, frac: h - lo, below: a[lo], above: a[Math.min(lo + 1, a.length - 1)] };
}

DEFINITIONS.value_at_risk = ({ r, mod, unit }) => {
  const o = orderStats(r);
  const d = mod.distribution;
  return {
    formula: String.raw`h = (N-1)\times 0.05,\qquad \text{VaR}_{5\%} = r_{(\lfloor h\rfloor+1)} + \bigl(h-\lfloor h\rfloor\bigr)\bigl(r_{(\lfloor h\rfloor+2)} - r_{(\lfloor h\rfloor+1)}\bigr)`,
    substituted: String.raw`h = ${r.length - 1}\times 0.05 = ${tx(o.h, 2)},\qquad ${tp(o.below)} + ${tx(o.frac, 2)}\times\bigl(${tp(o.above)} - (${tp(o.below)})\bigr) = ${tp(d.var)}`,
    explanation:
      `A loss threshold: in 5% of ${unit} the return was this bad or worse. The returns are sorted from worst ` +
      `to best (r₍₁₎ is the worst) and the 5th percentile is read off, interpolating between the two nearest ` +
      `sorted returns, here the ${o.lo + 1}th and ${o.lo + 2}th worst.`,
    conventions: [
      "Historical method: the actual returns, no assumed distribution.",
      "5th percentile with linear interpolation between order statistics.",
      "Shown as a negative return (a loss), on total returns, per period (not annualized).",
    ],
  };
};

DEFINITIONS.cvar = ({ mod, unit }) => {
  const d = mod.distribution;
  return {
    formula: String.raw`\text{CVaR}_{5\%} = \frac{1}{k}\sum_{r_t \le \text{VaR}} r_t`,
    substituted: String.raw`\frac{${tp(d.cvar * d.cvar_count)}}{${d.cvar_count}} = ${tp(d.cvar)}`,
    explanation:
      `The average return on the bad ${unit}: the mean of the ${d.cvar_count} returns at or below VaR ` +
      `(${(d.var * 100).toFixed(2)}%). VaR says where the tail starts; CVaR says how deep it goes on average.`,
    conventions: [
      "Also called expected shortfall. Historical method, on the same sorted returns as VaR.",
      "Includes returns exactly equal to VaR. Shown as a negative return, per period.",
    ],
  };
};

/** "How this is built" for the variance squares (rule 9). */
export function howVariance({ js, mod, P, unit }) {
  const v = mod.variance;
  return [
    {
      tex: String.raw`\text{Area}_g = \frac{P}{N-1}\sum_{t\in g}(r_t-\bar r)^2,\qquad \sum_g \text{Area}_g = \frac{P}{N-1}\sum_{t=1}^{N}(r_t-\bar r)^2 = P\,s^2`,
      text: `Each period's square has area (P / (N − 1)) × (r − r̄)², so a flat period (r = 0) still has area r̄² × P/(N − 1). ` +
        `Grouping by ${unit} and adding gives each ${unit} square; all of them add up to the annual variance.`,
    },
    {
      tex: String.raw`\frac{${P}}{${js.n - 1}}\times ${tx(js.sumSqDev, 6)} = ${tx(v.annual_var * 1e4, 2)}\,\%^2 = \bigl(${tp(Math.sqrt(v.annual_var))}\bigr)^2,\qquad \text{diagonal} = \sqrt2\times${tp(Math.sqrt(v.annual_var))} = ${tp(Math.SQRT2 * Math.sqrt(v.annual_var))}`,
      text: "Areas are in %² (percent squared); a square's side is a volatility in %. The diagonal is labelled separately because it is longer than the side by √2.",
    },
  ];
}

/** "How this is built" for the distribution (rule 9). */
export function howDistribution({ mod, n }) {
  const d = mod.distribution;
  return [
    {
      tex: String.raw`\text{bin } k = \Bigl\lfloor \frac{r_t}{w} \Bigr\rfloor,\quad w = ${tp(d.width, 2)};\qquad \text{curve}(x) = N\,w\,\frac{1}{s\sqrt{2\pi}}\,e^{-\frac12\left(\frac{x-\bar r}{s}\right)^2}`,
      text: `Bin k holds returns from k·w up to (but not including) (k + 1)·w. The normal curve uses the sample mean ` +
        `(${tp(d.mean, 3).replace("\%", "%")}) and standard deviation s (${tp(d.sd, 3).replace("\%", "%")}, divided by N − 1) and is scaled by N · w = ${n} × ${(d.width * 100).toFixed(2)}% so its area matches the bars.`,
    },
  ];
}
