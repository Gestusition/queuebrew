# Analytical What-if

Open **Admin → Model → Analytical What-if**. Select a cafeteria interval to prefill its planned hourly rate or enter a custom rate. Enter mean service seconds and the count of identical servers. The result shows expected queue time, offered utilization, service capacity, the probability of waiting and the smallest supported staffing level for the target.

This M/M/c calculation models one steady-state station with Poisson arrivals and exponentially distributed service. The IE v2b multi-stage predictor and operational data stay independent. At or above capacity, queue wait and probability are unavailable. For 30 arrivals per hour and one 60-second server, the capacity is 60 per hour, the offered utilization is 50%, and expected queue wait is 1 minute.
