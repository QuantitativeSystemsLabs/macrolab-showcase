// Decision 172(6): the meanings and units of the symbols in MacroLab's formulas, for the "Where:" lists. One table per
// context: a context is the id (or data-where value) of an element around the formula; the nearest context that defines
// a symbol wins, then "default". Keys are TeX; a key matches its symbol exactly or, for an index subscript (t, k, i, j),
// the whole indexed family (r_t covers r_{t-1}). An entry is [meaning, unit] or {m, u, tex}: `tex` is how the symbol is
// shown when it differs from the key (R shown as R^2). `always` entries are added to every Where-list of that context.
// Units: "dimensionless", "a count", "a date" where a quantity has no unit (build spec Section 5).

const R = String.raw;

export const SYMBOLS = {
  default: {
    [R`r_t`]: ["the return in period t", "decimal per period"],
    [R`\bar{r}`]: ["the mean of the returns over the window", "decimal per period"],
    [R`s`]: ["the sample standard deviation of the returns (divisor N − 1)", "decimal per period"],
    [R`P`]: ["the number of periods per year (252 daily, 12 monthly)", "a count"],
    [R`N`]: ["the number of returns in the window", "a count"],
    [R`k`]: ["a lag, from 1 to the number of lags shown", "a count"],
    [R`\hat{\rho}_k`]: ["the sample autocorrelation of the returns at lag k", "dimensionless"],
    [R`x_t`]: ["the excess return in period t, the return minus the risk-free rate", "decimal per period"],
    [R`\bar{x}`]: ["the mean excess return over the window", "decimal per period"],
    [R`s_x`]: ["the sample standard deviation of the excess returns", "decimal per period"],
    [R`r_{f,t}`]: ["the risk-free rate for period t (the 3-month Treasury bill, DTB3, per period; Section 5)", "decimal per period"],
    [R`t_{0.975,\,N-1}`]: ["the 97.5th percentile of Student's t with N − 1 degrees of freedom", "dimensionless"],
    [R`e`]: ["Euler's number, 2.71828…", "dimensionless"],
    [R`\pi`]: ["the circle constant, 3.14159…", "dimensionless"],
    [R`\Delta`]: ["the change from the previous period, before a series' name (a yield's change in basis points)", "operator"],
    [R`R`]: { m: "the coefficient of determination, SSR / SST", u: "dimensionless", tex: R`R^2` },
  },

  // /fund, the metric popups (popup.js sets data-where to the metric's id)
  max_drawdown: {
    [R`W_t`]: ["the wealth index after period t, starting at 100", "index points"],
    [R`r_k`]: ["the return in period k", "decimal per period"],
    [R`W_{\text{trough}}`]: ["the wealth index at the deepest point of the maximum drawdown", "index points"],
  },
  sortino: {
    [R`x_t`]: ["the excess return in period t, the return minus the risk-free rate", "decimal per period"],
  },
  sp500_corr: {
    [R`r_{xy}`]: ["the Pearson correlation of the fund's and the S&P 500's returns", "dimensionless"],
    [R`x_t`]: ["the fund's return on date t", "decimal per period"],
    [R`\bar{x}`]: ["the mean of the fund's returns, the sum of the x_t divided by N", "decimal per period"],
    [R`y_t`]: ["the S&P 500's (SPY's) total return on the same date", "decimal per period"],
    [R`\bar{y}`]: ["the mean of the S&P 500's returns, the sum of the y_t divided by N", "decimal per period"],
    [R`\sum_t`]: { m: "the sum over the N dates of the window", u: "operator", always: true },
  },
  skew_kurt: {
    [R`G_1`]: ["the sample skewness, bias-adjusted (Fisher–Pearson)", "dimensionless"],
    [R`G_2`]: ["the sample excess kurtosis, bias-adjusted", "dimensionless"],
    [R`m_k`]: ["the k-th central moment of the returns, the mean of (r_t − r̄)^k", "decimal per period to the power k"],
  },
  value_at_risk: {
    [R`h`]: ["the position of the 5% quantile among the sorted returns, counted from 0", "dimensionless"],
    [R`r_{(\lfloor h\rfloor+1)}`]: ["the (⌊h⌋ + 1)-th smallest return of the window", "decimal per period"],
    [R`r_{(\lfloor h\rfloor+2)}`]: ["the (⌊h⌋ + 2)-th smallest return of the window", "decimal per period"],
  },
  cvar: {
    [R`k`]: ["the number of returns at or below the VaR", "a count"],
  },

  // /fund, the study modules and the regression lab
  "mod-variance": {
    [R`g`]: ["a group of periods (a day, week, month, quarter or year: the squares' grouping)", "—"],
  },
  "mod-dist": {
    [R`k`]: ["the histogram bin's number", "a count"],
    [R`w`]: ["the histogram's bin width", "decimal per period"],
    [R`x`]: ["a return on the histogram's axis", "decimal per period"],
  },
  "mod-reg": {
    [R`y_t`]: ["the fund's excess return in period t", "decimal per period (the tables show it in %)"],
    [R`\bar{y}`]: ["the mean of y_t over the rows used", "decimal per period (the tables show it in %)"],
    [R`\hat{y}_t`]: ["the fitted value of y_t", "decimal per period (the tables show it in %)"],
    [R`y`]: ["the column of the y_t", "decimal per period (the tables show it in %)"],
    [R`\alpha`]: ["the intercept", "decimal per period (the tables show it in %)"],
    [R`\beta_j`]: ["the exposure to regressor j", "decimal per unit of the regressor (the tables show % per unit)"],
    [R`\hat{\beta}`]: ["the column of estimated coefficients", "as each coefficient"],
    [R`x_{j,t}`]: ["regressor j in period t (an excess return, or a change in basis points)", "decimal per period (the tables show it in %), or basis points"],
    [R`x_t`]: ["the row of regressors in period t, with the constant", "as each regressor"],
    [R`X`]: ["the design matrix, one row x_t per period", "as each regressor"],
    [R`e_t`]: ["the residual in period t, y_t − ŷ_t", "decimal per period (the tables show it in %)"],
    [R`R_{p,t}`]: ["the fund's return in period t", "decimal per period (the tables show it in %)"],
    [R`R_{f,t}`]: ["the risk-free rate for period t (DTB3 per period, Section 5)", "decimal per period (the tables show it in %)"],
    [R`\widehat{V}_{NW}`]: ["the Newey–West covariance matrix of the coefficients", "as the coefficients squared"],
    [R`T`]: ["the number of rows used", "a count"],
    [R`k`]: ["the number of regressors, the constant excluded", "a count"],
    [R`L`]: ["the number of Newey–West lags, ⌊4 (T/100)^{2/9}⌋", "a count"],
    [R`l`]: ["a lag, from 1 to L", "a count"],
    [R`R_j`]: ["the R² of regressor j on the other regressors", "dimensionless"],
    [R`b_0`]: ["the same-day coefficient of a factor (Dimson)", "decimal per unit of the factor (the tables show % per unit)"],
    [R`b_1`]: ["the lagged (previous day) coefficient of the same factor (Dimson)", "decimal per unit of the factor (the tables show % per unit)"],
    [R`t`]: ["the t-statistic", "dimensionless"],
    [R`t_{0.975,\,T-k-1}`]: ["the 97.5th percentile of Student's t with T − k − 1 degrees of freedom", "dimensionless"],
    [R`\hat{\alpha}`]: ["the estimated intercept", "decimal per period (the tables show it in %)"],
    [R`K`]: ["the number of regressor columns", "a count"],
    [R`\hat{\beta}_k`]: ["the estimated coefficient of column k", "decimal per unit of the column (the tables show % per unit)"],
    [R`\bar{x}_k`]: ["the mean of column k over the rows used", "the column's unit"],
    [R`\bar{e}`]: ["the mean residual, zero for least squares with an intercept", "decimal per period (the tables show it in %)"],
  },

  // /factors
  risk: {
    [R`\sigma_{\$}`]: ["the book's volatility", "US dollars a year"],
    [R`n`]: ["the column of signed notionals of the held futures families", "US dollars"],
    [R`n_i`]: ["the signed notional of family i", "US dollars"],
    [R`\Sigma`]: ["the covariance matrix of the families' returns over the window", "decimal squared per period"],
    [R`P`]: ["the number of periods per year (252 daily, 52 weekly)", "a count"],
  },
  exposures: {
    [R`r_t`]: ["the instrument's return on date t (excess: futures need no funding)", "percent per period"],
    [R`\hat{r}_t`]: ["the fitted return, the intercept plus each beta times its factor", "percent per period"],
    [R`\bar{r}`]: ["the mean return over the rows used", "percent per period"],
    [R`\alpha`]: ["the intercept", "percent per period"],
    [R`\beta_k`]: ["the exposure to factor k", "percent per percent, or percent per basis point"],
    [R`F_{k,t}`]: ["factor k on date t (a return, or a change in basis points)", "percent, or basis points"],
    [R`\varepsilon_t`]: ["the error on date t", "percent per period"],
    [R`e_t`]: ["the residual on date t, r_t − r̂_t", "percent per period"],
    [R`s`]: ["the standard deviation over the window, s(F_k) that of factor k", "the factor's unit"],
    [R`R`]: { m: "the coefficient of determination, SSR / SST", u: "dimensionless", tex: R`R^2` },
  },
  "book-exposure": {
    [R`b_k`]: ["the book's exposure to factor k: its gain for a +1% (or +1 bp) move", "US dollars per percent, or per basis point"],
    [R`b`]: ["the column of the b_k", "US dollars per unit of each factor"],
    [R`n_i`]: ["the signed notional of instrument i", "US dollars"],
    [R`\beta_{ik}`]: ["instrument i's exposure to factor k", "percent per percent, or per basis point"],
    [R`\sigma`]: ["the book's volatility per period (σ² its variance)", "US dollars per period"],
    [R`\Sigma_F`]: ["the covariance matrix of the factors over the window", "factor units squared"],
    [R`\varepsilon_i`]: ["instrument i's regression residual; σ(ε_i) its standard deviation", "percent per period"],
    [R`s_k`]: ["the standard deviation of factor k over the window", "percent, or basis points"],
    [R`A`]: ["the account value used for percentages", "US dollars"],
  },
  episodes: {                                          // decision 198(5)
    [R`b_k`]: ["the book's exposure to factor k today: its gain for a +1% (or +1 bp) move", "US dollars per percent, or per basis point"],
    [R`f_{k,t}`]: ["factor k's realised move on day t of the episode", "percent, or basis points"],
    [R`n_i`]: ["today's signed notional of holding i", "US dollars"],
    [R`r_{i,t}`]: ["holding i's return on day t of the episode", "decimal per day"],
  },
  stress: {
    [R`n_i`]: ["the signed notional of instrument i", "US dollars"],
    [R`S`]: ["the set of shocked factors", "—"],
    [R`\beta_{ik}`]: ["instrument i's exposure to factor k", "percent per percent, or per basis point"],
    [R`s_k`]: ["the shock to factor k", "percent, or basis points"],
    [R`s`]: ["the column of the shocks s_k", "percent, or basis points"],
    [R`E`]: ["the expected value (the conditional mean under the factors' covariance)", "operator"],
    [R`F_o`]: ["the factors not shocked", "percent, or basis points"],
    [R`F_S`]: ["the shocked factors", "percent, or basis points"],
    [R`\Sigma_{oS}`]: ["the covariances of the other factors with the shocked ones, over the window", "factor units squared"],
    [R`\Sigma_{SS}`]: ["the covariance matrix of the shocked factors over the window", "factor units squared"],
    [R`\Sigma`]: ["the instruments' covariance matrix (Σ′ the stressed one)", "decimal squared per period"],
    [R`D`]: ["the diagonal matrix of the instruments' standard deviations (D′ stressed)", "decimal per period"],
    [R`C`]: ["the instruments' correlation matrix (C′ stressed)", "dimensionless"],
    [R`m`]: ["the volatility multiplier", "dimensionless"],
    [R`\lambda`]: ["the correlation pull, from 0 to 1", "dimensionless"],
    [R`R`]: { m: "the target correlation matrix, 1 on the diagonal and ρ* elsewhere", u: "dimensionless", tex: R`R^{*}` },
    [R`d`]: ["the shock's size in joint standard deviations of the window's factor moves", "dimensionless"],
    [R`h`]: ["the horizon over which a 2-standard-deviation joint move covers the shock", "trading days (weeks on weekly rows)"],
  },
  trend: {
    [R`r_t`]: ["the family's (or the factor's) return on date t", "decimal per day"],
    [R`\bar{r}_t`]: ["the exponentially weighted mean return up to date t", "decimal per day"],
    [R`r_{i,t}`]: ["family i's return on date t", "decimal per day"],
    [R`\hat{\sigma}_t`]: ["the exponentially weighted volatility, annualised (centre of mass 60 days)", "decimal a year"],
    [R`\delta`]: ["the weight on the previous value, 60/61", "dimensionless"],
    [R`k`]: ["the horizon: 21, 63 or 252 trading days", "trading days"],
    [R`R_t`]: ["the compounded return over the last k days (R^{(252)} over 252)", "decimal"],
    [R`R`]: ["the compounded return over the horizon", "decimal"],
    [R`z_t`]: ["the horizon return divided by the volatility expected over it", "dimensionless"],
    [R`z`]: ["the horizon return divided by the volatility expected over it", "dimensionless"],
    [R`s`]: ["the horizon's signal, z clipped at ±2 and halved", "dimensionless"],
    [R`s_t`]: ["the horizon's signal on date t, z clipped at ±2 and halved", "dimensionless"],
    [R`\hat{\sigma}`]: ["the family's exponentially weighted volatility, annualised (centre of mass 60 days)", "decimal a year"],
    [R`r`]: { m: "the flip threshold: tomorrow's return that brings the horizon return to zero", u: "decimal", tex: R`r^{*(k)}` },
    [R`r_{t-k+1}`]: ["the return on the oldest day of the horizon window", "decimal per day"],
    [R`S_t`]: ["the number of families with a signal on date t", "a count"],
    [R`A_t`]: ["the families with a return on date t and a signal and volatility the day before", "—"],
    [R`\hat{\sigma}_{i,t-1}`]: ["family i's volatility the day before", "decimal a year"],
  },
  geometry: {
    [R`y`]: ["the instrument's returns over the window as one vector (demeaned; the other factors partialled out when the model has more than two)", "percent per period, one entry per date"],
    [R`\hat{y}`]: ["the projection of y onto the plane of the two factors: the fitted part", "percent per period, one entry per date"],
    [R`\varepsilon`]: ["the residual vector, perpendicular to the plane", "percent per period, one entry per date"],
    [R`\theta`]: ["the angle between y and the plane", "degrees"],
    [R`c`]: ["the surface's Mahalanobis radius: the points x with x′Σ⁻¹x = c²", "dimensionless"],
    [R`x`]: ["a point of annualised returns of the three instruments", "percent a year"],
    [R`\Sigma`]: ["the three instruments' covariance matrix, annualised", "percent squared a year"],
    [R`w`]: ["the weights of the two instruments, as fractions of the account value", "dimensionless"],
  },
  pair: {
    [R`\sigma_{ij}`]: ["the covariance of series i and j", "percent squared a year"],
  },
  // /factors, the Rolling betas section (decision 183)
  rolling_betas: {
    [String.raw`y_s`]: ["the instrument's return on row s of the window, an excess return", "percent per period"],
    [String.raw`\alpha`]: ["the window's intercept", "percent per period"],
    [String.raw`\beta_k`]: ["the window's beta to factor k", "% per % or % per bp"],
    [String.raw`x_{k,s}`]: ["factor k's move on row s (a return in %, or a change in bp)", "percent or basis points"],
    [String.raw`\varepsilon_s`]: ["the residual on row s", "percent per period"],
    [String.raw`s`]: ["a row (trading day or week) of the window ending at t", "a date"],
    [String.raw`t`]: ["the window's last date", "a date"],
  },
  // /fund, the Rolling 12-month returns section (decision 181)
  rolling12: {
    [String.raw`R_t`]: { m: "the rolling 12-month total return ending at month-end t, compounded", u: "decimal, shown in percent", tex: String.raw`R^{(12)}_t` },
    [String.raw`r_i`]: ["the fund's total return in month i (a daily fund's compounded from its daily returns)", "decimal per month"],
    [String.raw`t`]: ["a complete month-end, from the fund's 12th complete month on", "a month"],
  },
  // /research/portfolio, the results' method (decision 203)
  // /research/paths, the method (decision 205)
  "pa-results": {
    [R`W_t`]: ["the account after period t", "the starting account's units"],
    [R`W_{t-1}`]: ["the account after the period before", "the starting account's units"],
    [R`r_f`]: ["today's 3-month Treasury bill rate per period, added back to every period (DTB3, Section 5)", "decimal per period"],
    [R`L`]: ["the leverage", "dimensionless"],
    [R`x_t`]: ["the excess return drawn for period t: a resampled row of the series' excess returns, or a draw from the stated distribution", "decimal per period"],
    [R`\mu`]: ["the stated annual excess mean", "decimal a year"],
    [R`P`]: ["the periods per year: 252 daily, 12 monthly", "a count"],
    [R`\sigma`]: ["the stated annual volatility", "decimal a year"],
    [R`\nu`]: ["the Student-t degrees of freedom (above 2); for Normal tails the square-root factor is 1", "dimensionless"],
    [R`z_t`]: ["a standard Normal draw, or a Student-t draw with ν degrees of freedom", "dimensionless"],
    [R`s`]: ["the Monte Carlo standard error of an estimated probability", "dimensionless"],
    [R`p`]: ["the estimated probability: the share of paths with the event", "dimensionless"],
    [R`N`]: ["the number of simulated paths", "a count"],
  },
  "pf-results": {
    [R`R_t`]: ["the portfolio's return in period t, before trading costs", "decimal per period"],
    [R`w_i`]: ["the weight of funded input i at the start of the period (after drift)", "a fraction of the portfolio"],
    [R`w_j`]: ["the weight of excess-return input j (futures, long-short factors) at the start of the period", "a fraction of the portfolio"],
    [R`r_{i,t}`]: ["input i's return in period t (for r_{j,t}, input j's)", "decimal per period"],
    [R`F`]: ["the funded inputs (stocks, funds, exchange-traded funds, indexes): they need cash", "a set"],
    [R`X`]: ["the excess-return inputs (futures and series marked excess return): they need no cash", "a set"],
    [R`r_{f,t}`]: ["the 3-month Treasury bill's return in period t (DTB3, build spec Section 5)", "decimal per period"],
    [R`\hat{S}`]: ["the per-period Sharpe ratio of the excess returns: their mean over their sample standard deviation", "dimensionless"],
    [R`S_0`]: ["the Sharpe ratio the best of N configurations would reach by chance", "dimensionless"],
    [R`T`]: ["the number of periods in the lookback", "a count"],
    [R`\gamma_3`]: ["the skewness of the excess returns", "dimensionless"],
    [R`\gamma_4`]: ["the kurtosis of the excess returns (3 for a normal distribution; not excess kurtosis)", "dimensionless"],
    [R`V`]: ["the sample variance of the per-period Sharpe ratios of the study's trials", "dimensionless"],
    [R`\gamma`]: ["the Euler–Mascheroni constant, 0.5772", "dimensionless"],
    [R`N`]: ["the number of configurations tried in the study (its trials)", "a count"],
    [R`e`]: ["Euler's number, 2.71828", "dimensionless"],
    [R`\Phi`]: ["the standard normal cumulative distribution function (Φ⁻¹ its inverse)", "operator"],
  },
  // /curves, the Liquidity and credit section (decision 180): the net-liquidity proxy of decision 179(2)
  liquidity: {
    [R`L_t`]: ["the net-liquidity proxy on Wednesday t, computed at read time, never stored", "billions of dollars (published in millions)"],
    [R`A_t`]: ["the Federal Reserve's total assets on Wednesday t (H.4.1, RESPPA_N.WW)", "billions of dollars"],
    [R`G_t`]: ["the Treasury General Account on Wednesday t (H.4.1, RESPPLLDT_N.WW)", "billions of dollars"],
    [R`R_t`]: ["reverse repurchase agreements, Others, on Wednesday t (H.4.1, RESPPLLRD_N.WW), the overnight reverse repo line", "billions of dollars"],
  },
};

const cache = new Map();

/** The entry for symbol `sym` (TeX as extracted) in the first of `contexts` that defines it, else "default". Matching
 *  uses the canonical form, then the family (r_t covers r_{t-1}); `canon` and `family` come from where.js. */
export function lookup(sym, contexts, canon, family) {
  for (const ctx of [...contexts, "default"]) {
    const table = SYMBOLS[ctx];
    if (!table) continue;
    let idx = cache.get(ctx);
    if (!idx) {
      idx = { exact: new Map(), fam: new Map(), always: [] };
      for (const [key, v] of Object.entries(table)) {
        const e = Array.isArray(v) ? { m: v[0], u: v[1] } : v;
        const entry = { sym: key, tex: e.tex || key, meaning: e.m, unit: e.u };
        idx.exact.set(canon(key), entry);
        if (!idx.fam.has(family(key))) idx.fam.set(family(key), entry);
        if (e.always) idx.always.push(entry);
      }
      cache.set(ctx, idx);
    }
    const hit = idx.exact.get(canon(sym)) || idx.fam.get(family(sym));
    if (hit) return hit;
  }
  // A factor's beta named by its symbol (\beta_{\mathrm{EQ}}, \hat{\beta}_{\Delta\mathrm{RY}}): the factor set is the
  // page's choice, so the factor is named by the subscript, whose meaning the symbol key beside the formula gives.
  const m = /^(\\hat)?\\beta_\{?(.*?)\}?$/.exec(canon(sym));
  if (m && !/^[ijktl0-9+\-,]+$/.test(m[2])) {
    return { sym, tex: sym, meaning: `${m[1] ? "the estimated " : "the "}exposure (beta) to the factor whose symbol is the subscript (the symbol key names each factor)`,
             unit: "percent per percent, or percent per basis point" };
  }
  return null;
}

/** Entries every Where-list of these contexts carries (the sums of the S&P 500 correlation box, 172(6)(6)). */
export function alwaysFor(contexts, canon, family) {
  const out = [];
  for (const ctx of contexts) if (SYMBOLS[ctx]) { lookup("\u0000", [ctx], canon, family); out.push(...cache.get(ctx).always); }
  return out;
}
