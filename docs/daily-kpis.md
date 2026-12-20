# Daily KPIs

The admin KPIs show one row per cafeteria date with recorded door entries in the active mode. Wait metrics use plain per-entry queue estimates in the model's trained window. The over-alert share counts estimates strictly greater than the current alert threshold. A day with no supported estimates has unavailable wait metrics.

Register error and signed bias use the existing Register check's with-pace series for the matched cohort. The series uses the plain estimate when a pace fit is unavailable. The view reports matched counts and never combines simulated and live history.

Extra staff-minutes sum the positive difference from usual staff at each station over its effective schedule. Today is clipped to elapsed service. The route reads saved effective schedules and never generates a plan. Historical metrics use the current profile's usual staffing, service inputs, service hours, and threshold. Today is labeled partial during service. Recorded-entry counts cannot prove complete sensor coverage on historical dates.
