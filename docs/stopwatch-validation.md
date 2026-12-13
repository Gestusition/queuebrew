# Stopwatch validation

In Admin → Model → Stopwatch validation, enter the door entry and payment completion times from a physical stopwatch session. Include a UTC offset in each timestamp. A person can finish paying after the service closes. Keep these observations separate from the register presses and the virtual circuit.

The table groups pairs by the cafeteria-local entry half-hour. The measured duration includes service and walking. For comparison with the queue model, QueueBrew subtracts the profile's total mean service time and door-to-line walk, with a floor of zero. Error uses the mean absolute difference on comparable pairs, and bias uses the signed mean of the estimate minus the adjusted queue time. The estimates use the existing staffing resolver without creating plans for past days.

A sample uses the nearest previously unassigned door entry within five seconds when available. Otherwise, the model evaluates an independent probe at the stopwatch entry time using the preceding door history. The probe is never written as a door event. A sample with insufficient history or no supported prediction still contributes measured timing, with model comparison unavailable. The register check retains its separate FIFO payment-based calculation. The software tests use synthetic observations. On-site validation needs physical pairs.
