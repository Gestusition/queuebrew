# IE staffing reference and observed utilization

In **Admin → Shifts**, select the service date. The published S4 baseline is shown beside the saved planned and recorded actual headcount. The S4 benchmark maps the soup/side and main roles to the serving counter, plus the register. Monday through Wednesday show the earlier main-dish helper from the supplied high-demand variant. Unobserved actual intervals are labeled separately.

Record busy server-minutes and staffed server-minutes for a completed local service interval. Counts represent observed person-minutes, and busy time cannot be higher than staffed time. An exact interval can be corrected. Overlapping intervals for the same date, mode and station are rejected. Utilization is total busy divided by total staffed for those same observed intervals. A zero denominator is unavailable. Separately, the underlying headcount records retain their own confirmation workflow.

Migration `014_station_work_samples.sql` adds observations without changing existing plans, actual staffing, or payments. Live and simulation observations stay separate.
