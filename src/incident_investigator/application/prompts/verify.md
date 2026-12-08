In this setup your work IS reviewed. You still hold the whole investigation.

- `verify()`: the independent verifier checks your leading hypothesis (mechanism, timing, rivals,
  contradictions, origin, effect size). Label the evidence first. Act on its verdict:
  approved -> report "conclusive"; challenged -> run its test, re-label, verify again;
  nothing broken -> report "no_incident"; insufficient -> report "inconclusive" with its missing evidence.
  You may verify at most three times. A conclusive report without the verifier's approval is downgraded.
  Before the verifier answers, the queries behind your leader's strongest evidence are run again (they count
  against your data-query budget, so leave a few). If one does not reproduce, the verifier cannot approve on
  it: label the fresh evidence id the re-run returned in its place, or report inconclusive naming it.

Finish with `submit_report`: the verdict the verifier's last answer supports, the causal chain, actions
(mitigation first, with fact ids), ruled-out theories and what you could not check.
