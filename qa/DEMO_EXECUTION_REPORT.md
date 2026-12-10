# TachyonPulse — Final Product Demonstration Report (Section 9)

**Generated:** `2026-12-10T11:48:42.315492+00:00`  
**Sample Application:** Controlled FastAPI Orders Service (`qa/fixtures/controlled_app.py`, PID `13536`, Port `18060`)

---

## End-to-End 13-Step Walkthrough & Measured Results

1. **Sample App Launch & TachyonPulse Attachment:** Started FastAPI sample service (`PID 13536`), selected it in Live Monitoring (`qa/evidence/screenshots/demo_01_connected_sample_app.png`), verifying honest external resource metrics (`qa/evidence/screenshots/demo_02_live_monitoring_healthy.png`).
2. **Slow Baseline Bottleneck & Event-Loop Blocker:** Sample `/demo/orders?mode=slow` averaged **`24.75 ms`**; simulating an intentional `260 ms` event-loop stall inside the profiled runtime triggered live blocker alerts (`qa/evidence/screenshots/demo_03_blocker_detected_alerts.png`).
3. **Watchdog Detection & Diagnostic Snapshot:** Watchdog target `orders-loop-watchdog` detected **`event_loop_hang`** (`"Event-loop scheduling lag (258.4 ms) exceeded timeout threshold (40 ms)."`), persisting incident `94673b7babec4535bc79350e31055c14` and snapshot `0909dd1344374dcc9f5c5b86a564181b`.
4. **Stack Trace Inspection & Diagnostic Export:** Inspected thread stack traces and coroutine states inside the Incidents panel (`qa/evidence/screenshots/demo_04_incident_stack_trace_inspection.png`), and exported standalone JSON (`qa/evidence/api/demo_diagnostic_snapshot.json`) and HTML (`qa/evidence/api/demo_diagnostic_snapshot.html`) diagnostic reports.
5. **Code Fix & Recovery:** Switched orders endpoint to $O(N)$ dictionary lookup (`mode=fast`, avg latency dropped **`24.75 ms` -> `1.98 ms`**), recorded `demo-after-fix` profiling session, and verified incident recovery (`status="recovered"`, screenshot `qa/evidence/screenshots/demo_05_recovered_after_fix.png`).
6. **Before vs. After Differential Comparison & Report:** Compared `demo-before-blocker` vs `demo-after-fix` in Chrome (`qa/evidence/screenshots/demo_06_before_after_comparison.png`), downloaded `demo_comparison_report.html`, and opened it in Chrome (`qa/evidence/screenshots/demo_07_differential_report_browser.png`).
7. **Quantified End-to-End Bottleneck Script (`section9_quantified_bottleneck.json`):**
   - Slow workload (`orders-v1-slow`): **`29.06 RPS`**, **`34.41 ms`** avg (`42.71 ms` p95), max lag **`1206.544 ms`**, **`2`** blocker events.
   - Fast workload (`orders-v2-fast`): **`309.25 RPS`**, **`3.232 ms`** avg (`6.06 ms` p95).
   - **Measured Improvement:** **`10.64x` throughput speedup**, **`90.61%` average latency reduction**.
