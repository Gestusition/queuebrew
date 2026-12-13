# Planned and actual staffing

The Shifts editor retains the planned schedule. Saving a manual plan or restoring the automatic plan changes that schedule. **Change staff now** on the dashboard records the serving counter and register staffing for the current cafeteria date and data mode.

A recorded change takes effect at its cafeteria-local minute. The count carries forward to the next recorded change or scheduled closing time. Planned staffing still supplies periods that predate the first recorded change. The Shifts editor shows the recorded intervals separately so that planned hours are identifiable.

After the cafeteria date has ended, an admin can confirm the actual plan in Shifts. The model already uses the recorded changes as they happen. For each covered interval, actual staffing takes priority over the planned schedule. The remaining fallback is the administrator’s saved plan, then the automatic plan, then the profile’s usual staffing.

The migration keeps existing shift plans as planned records. Historical plans contain no reliable way to identify previous on-the-day edits. Live and simulation records remain separate.

The existing shift-plan read still returns the planned rows and adds the recorded actual rows and effective source. Both actual-staffing writes require an admin session and use the existing admin write limit. Recording appends a change and confirmation retains the confirming admin and UTC timestamp. The historical Register check and the simulation circuit consume the effective schedule through the existing resolver.
