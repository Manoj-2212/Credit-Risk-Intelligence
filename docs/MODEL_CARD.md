# Model card: Credit Risk Intelligence default models (UCI reference dataset)

Every figure here comes from the saved results of model run `eca7fc61-bc20-4113-9c38-f96076bddc49`
(bundle SHA-256 `5833e26e…fe9e`, split SHA-256 `08c9d9ea…6544`). Rerunning `python -m cri phase3`
on the official file reproduces them; the bundle hash can differ between operating systems.

## 1. What the models do

| | |
|---|---|
| Task | Estimate the probability that a credit-card holder defaults on the next month's payment |
| Output | A calibrated probability of default (PD), a risk band, a review flag at the risk limit, and the main reasons |
| Models | Logistic Regression, a Weight-of-Evidence points scorecard, LightGBM. All three are trained on the same data; LightGBM is the primary model because it had the best cross-validated AUC on Train |
| Intended use | Analysis and teaching: ranking existing cardholders for review, comparing model types, demonstrating validation |
| Not for | Approving or declining real applicants, pricing, provisioning, or any automated decision about a person. No regulatory compliance is claimed |
| Users | Credit analysts and managers (Business Mode); model reviewers (Analyst Mode) |

## 2. Data

* UCI *Default of Credit Card Clients* (Yeh, 2009; CC BY 4.0): 30,000 cardholders of one Taiwanese
  bank, April to September 2005, outcome in October 2005. Default rate 22.1%.
* Split (seed 42, stratified on the outcome): Train 18,000 (60%), Calibration 3,000, Limit check
  3,000, Test 6,000 (20%). Train has 5 cross-validation folds.
* Test was read once, by the final evaluation, after models, calibrators and the risk limit were
  frozen. The access log proves it (D22, D38).

## 3. Inputs

29 account features built in PostgreSQL from the six months before the outcome: credit limit,
education and marital status groups, repayment-status history (delays, months since a serious
delay), credit used, repayment ratios and activity counts. Sex and age are never inputs; they are
kept in a separate audit view used only for the fairness audit (D24).

The scorecard keeps 11 of the 29 features (information value and sign checks). Logistic Regression
uses C = 0.1; LightGBM uses 88 boosting rounds (from the mean cross-validation curve) with 15 leaves
and at least 100 accounts per leaf.

## 4. Performance

Cross-validation on Train (5 folds):

| Model | ROC-AUC (sd) | Brier |
|---|---|---|
| LightGBM | 0.789 (0.004) | 0.1330 |
| Logistic Regression | 0.780 (0.006) | 0.1348 |
| Scorecard | 0.776 (0.007) | 0.1357 |

Test (6,000 accounts, 1,327 defaults; 95% ranges from 2,000 bootstrap samples):

| Model | ROC-AUC | Brier | Calibration slope | Mean PD vs actual |
|---|---|---|---|---|
| LightGBM | 0.779 (0.764–0.794) | 0.1343 (0.1281–0.1402) | 0.98 | 22.1% vs 22.1% |
| Logistic Regression | 0.763 (0.748–0.779) | 0.1377 (0.1316–0.1437) | 0.94 | 22.1% vs 22.1% |
| Scorecard | 0.759 (0.744–0.775) | 0.1392 (0.1329–0.1452) | 0.93 | 22.1% vs 22.1% |

LightGBM ranks better than both others (paired AUC difference +0.016 vs Logistic Regression, range
0.009 to 0.023). At the risk limit its expected cost is the same as Logistic Regression's (difference
+0.2 per 1,000 accounts, range −20.5 to +20.5), so the practical gain is in ranking, not in cost at
this limit.

Predicted and actual default rates by band on Test (LightGBM):

| Band | Accounts | Predicted | Actual (95% range) |
|---|---|---|---|
| Low (under 10%) | 1,835 | 6.7% | 6.9% (5.8–8.2%) |
| Moderate (10–20%) | 2,116 | 14.5% | 14.9% (13.4–16.5%) |
| High (20–40%) | 1,118 | 28.0% | 27.0% (24.5–29.7%) |
| Very high (40% and over) | 931 | 62.7% | 62.6% (59.5–65.7%) |

## 5. Decision rule

The risk limit is t* = margin / (margin + loss) = 1 / 6 = 16.7%, from the illustrative assumption that
a missed default costs five times the margin lost by reviewing a good customer (D29). It was checked
on the Limit-check partition, where the cost-minimising limit for LightGBM was 15%. On Test, LightGBM
flags 42.8% of accounts and catches 72.4% of defaults; 10.7% of the accounts it does not flag
default. The simulator lets users change both costs.

## 6. Calibration

Identity, Platt and isotonic calibrators were compared by cross-validated Brier inside the
Calibration partition; identity won for all three models (D30).

## 7. Explanations

Scorecard reasons are the points lost against the best group of each characteristic. LightGBM
reasons are TreeSHAP contributions computed by LightGBM itself. The largest average contributions:
months since a serious delay (17%), credit limit (12%), worst delay in six months (10%), lowest
share of bill repaid (8%), months late in the latest month (8%). They describe associations, not
causes.

## 8. Fairness and robustness (Phase 5, no Test data)

* Fairness on 6,000 Calibration and Limit-check accounts: every group with 100 or more accounts is
  within the guidelines (D39). Women: 41.0% flagged, 74.2% of defaults caught; men: 44.9% flagged,
  73.5% caught; not-flagged ratio 0.93. Age 21–59 bands are within the guidelines. The 60+ group
  (68 accounts) is too small to judge and is under-predicted (26.5% vs 38.2% actual).
* Repayment history drives the models: best CV AUC 0.789 with all features vs 0.629 with the five
  profile features (D40).
* Payment-alignment assumption A1: the alternative alignment changes CV AUC by at most 0.0007 (D41).

## 9. Stability and stress

Feature and score distributions on Test differ from Train by a PSI of at most 0.003, as expected for
a random split of one period; this is not evidence of stability over time. Multiplying every PD by
1.25, 1.5 and 2 raises the accounts above the limit from 12,857 to 16,941, 19,521 and 22,731.

## 10. Known limitations

See [LIMITATIONS.md](LIMITATIONS.md). The most important: one bank, one period, no out-of-time test,
illustrative costs, and existing cardholders only (no rejected applicants).
