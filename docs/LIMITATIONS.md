# Limitations

What the platform and its results can and cannot support. Each item says why it matters and what
would address it.

## Data

1. **One bank, one six-month window (2005, Taiwan).** Results describe this portfolio in this period.
   No out-of-time or out-of-market validation is possible, so the Test AUC of 0.779 is an
   in-period estimate. *Needs:* later data from the same lender.
2. **Existing cardholders only.** There are no declined applicants, so the models cannot be used for
   application decisions without reject inference.
3. **Undocumented codes.** Education (0, 4, 5, 6), marital status (0, 3) and repayment status (−2, 0)
   are not explained by the publisher. They are grouped as declared in the specification (D18) and
   flagged, not interpreted.
4. **Payment alignment (A1).** The source does not say which bill a payment settles. The main build
   assumes the previous month's; the alternative changes AUC by at most 0.0007 (D41), so this is a
   low-impact assumption.
5. **Identical records (D14, provisional).** 35 groups (70 rows, 0.23%) share every value under
   different IDs and are kept as distinct inactive accounts. 16 groups span partitions; the effect is
   negligible but recorded.
6. **No balance history after the outcome month, no recoveries, no exposure at default.** "Expected
   loss on current balances" is PD × the latest bill, not a regulatory expected-loss figure.

## Models and decisions

7. **Costs are illustrative.** The risk limit of 16.7% comes from an assumed loss-to-margin ratio of
   5:1 (D29). A real lender would estimate both from its own figures; the simulator shows how the
   decision moves.
8. **LightGBM's advantage is in ranking, not cost.** At the chosen limit its expected cost on Test
   equals Logistic Regression's within the bootstrap range. A lender preferring a fully transparent
   model loses little by using Logistic Regression or the scorecard.
9. **Explanations show associations.** TreeSHAP contributions and scorecard points describe how the
   model uses a value, not what would happen if the customer changed it.
10. **Monitoring is a baseline.** All partitions come from the same period, so PSI near zero says the
    split was random, not that the model is stable over time.

## Fairness

11. **Only sex and age can be audited**, and only as recorded. Other protected characteristics are not
    in the data.
12. **Group measures are review triggers, not a legal finding** (D39). Equal error rates and equal
    flag rates cannot both hold when default rates differ between groups; the audit reports both.
13. **Small groups.** Customers aged 60+ (68 held-back accounts) are under-predicted (26.5% predicted
    vs 38.2% actual) but too few to judge. More data is needed before using the model for this group.

## Uploaded datasets

14. **Uploads are checked, not understood.** The platform detects headers, separators, outcome codes
    and near-perfect single-factor leaks (AUC ≥ 0.98 blocks, ≥ 0.90 warns), but it cannot know whether
    a column was recorded after the outcome. The user confirms every role.
15. **Feature-set and payment-alignment checks need a specification.** Uploads have no profile-only
    set or monthly history, so those checks report "not applicable".

## Software

16. **Single-user tool.** One optional shared password (D35); no user accounts, roles or audit of who
    did what. It listens on 127.0.0.1 by default.
17. **Not production-hardened.** Jobs run in a background thread of the web server; there is no queue,
    retry or horizontal scaling. This is in scope for a final-year project, not for a bank.
