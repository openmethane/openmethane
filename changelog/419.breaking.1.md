Alerts now cover every grid cell in the domain, not only cells marked as land in the domain's `land_mask`.

- Previously, `obs_enhancement` and `alerts` were always `NaN` over sea and inland water, and the baseline statistics were only computed over land.
- Now, any cell with observations in both its near and far fields gets an enhancement, and any cell whose baseline passes `ALERTS_COUNT_THRESHOLD` can raise an alert. Sea cells near the coast can be covered entirely by observations over land.
- Rebuild alerts baselines with `scripts/alerts/alerts_baseline.py` to get baseline statistics for cells outside the land mask. Existing baselines still work: `obs_enhancement` is filled in outside the land mask straight away, but `alerts` stays `NaN` there until the baseline is rebuilt.
