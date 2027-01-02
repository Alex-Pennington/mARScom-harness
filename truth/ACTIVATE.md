# Run the offline activation panel

Use a fresh disposable machine with loopback as its only network interface, the two matched assemblies from [the baseline](BASELINE.md) and the separate source directory at the exact revisions in `sources.json`. Run from the review checkout. The station tests use the Apps test module exactly as shipped. The module starts an appliance process per case and forwards each request to it unmodified. A missing program, absent method or incomplete receipt blocks a pass.

```sh
python3 -IB truth/test_activate.py
python3 -IB tools/harness.py panel ../evidence/double/assembly1 ../sources ../panel-a --jobs 3
python3 -IB tools/harness.py panel ../evidence/double/assembly2 ../sources ../panel-b --jobs 3
python3 -IB truth/repeat_panel.py ../panel-a ../panel-b
```

The two commands are independent. Preserve each exit and the private evidence even on failure. The panel binds 557 case IDs to the source pair, build inputs and authority. It includes one workflow, eleven native probes and 545 named unit and Node cases. The applicable service test now asks the running core to reject an invalid name. The previous unsupported input has no representation through this API. The native network sender test is outside this panel. These changes follow the owner’s test retirement decision.

Preload Git, Python with jsonschema, Node with TAP output, CMake, GNU Make, a C++17 compiler and development files for SQLite, OpenSSL, Expat and zlib. Some Audit and Log checks need cgroup v2 counters or xorriso. Missing fixtures, incompatible hosts and unavailable tools are recorded with the affected cases. A private-store operation is never started here. Keep per-case logs and inputs private. This is development evidence only. Reversal consists of discarding the review copies.
