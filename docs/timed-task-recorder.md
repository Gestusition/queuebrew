# Timed task recorder

In the admin workspace, expand **Timed task recorder**, press **Start** just before beginning a usability task, then press **Finish** when the task ends. The recorder stays active when switching between views in the workspace. It uses the browser's monotonic clock, independently of cafeteria time and simulation.

The current attempt ends if the page is reloaded or closed. Completed attempts remain available across refreshes in the same browser tab while session storage is available. When a browser blocks storage, completed timings are still available until the page closes.

**Export CSV** downloads only the completed attempt numbers and elapsed milliseconds from the current tab. Timing records stay in the browser.
