# Pipeline run 20261115T213155Z — FAILED

Pipeline: rich_gang_os_main  
Finished: 2026-11-15T21:33:52.556667+00:00

| Stage | Status | Duration | Exit |
|---|---|---|---|
| contracts_tests | PASSED | 3.11s | 0 |

*artifact `contracts/out/AgentEscrow.sol/AgentEscrow.json` sha256 `78548c044bcb92305cb282746cd17310d9c26c8da117a53ac6a536c9417dbead`*

*artifact `contracts/out/ArbitrageExecutor.sol/ArbitrageExecutor.json` sha256 `598eee080df2ea2a1c514835738e6df78936039762d96bdc57ae8b51a934b092`*
| vault_tests | PASSED | 0.7s | 0 |

*artifact `vault/out/DannyAISweepVault.sol/DannyAISweepVault.json` sha256 `60b61a90a284ae6c2026731b832bba45b1bfe2859f823c71ff5c9db179136d3c`*
| room_tests | PASSED | 29.88s | 0 |
| room_demo | FAILED | 6.0s | 101 |

**room_demo output tail:**
```
[28232] 2026/11/15 21:32:29.290696 [INF] 
[28232] 2026/11/15 21:32:29.290915 [INF]          https://docs.nats.io/jetstream
[28232] 2026/11/15 21:32:29.291065 [INF] 
[28232] 2026/11/15 21:32:29.291208 [INF] ---------------- JETSTREAM ----------------
[28232] 2026/11/15 21:32:29.291354 [INF]   Max Memory:      5.81 GB
[28232] 2026/11/15 21:32:29.291591 [INF]   Max Storage:     379.53 MB
[28232] 2026/11/15 21:32:29.291846 [INF]   Store Directory: "/tmp/room-demo-js.EiPKZe/jetstream"
[28232] 2026/11/15 21:32:29.292011 [INF] -------------------------------------------
[28232] 2026/11/15 21:32:29.292764 [INF] Listening for client connections on 127.0.0.1:4223
[28232] 2026/11/15 21:32:29.293087 [INF] Server is ready
DEMO: connecting to nats://127.0.0.1:4223
DEMO: Room server up (12 tasks)
DEMO OK: rogue registration refused: "NOT_REGISTERED"
DEMO OK: greedy registration issued exactly the operator-granted set (render_ui NOT issued)
DEMO OK: aquarius registered
DEMO OK: heartbeats accepted, danny online
state update on room.state.vault rejected: agent aquarius lacks capability spend_usdc (CAPABILITY_NOT_HELD)

thread 'main' (28246) panicked at examples/demo.rs:151:16:
no entry found for key
note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace
[28232] 2026/11/15 21:32:34.989453 [INF] Initiating Shutdown...
[28232] 2026/11/15 21:32:34.989529 [INF] Initiating JetStream Shutdown...
[28232] 2026/11/15 21:32:34.990545 [INF] JetStream Shutdown
[28232] 2026/11/15 21:32:34.990979 [INF] Server Exiting..
```
| voice_tests | PASSED | 5.41s | 0 |
| d8_dateparse_tests | PASSED | 2.21s | 0 |
| workflow_approval_tests | PASSED | 48.19s | 0 |
| arbitrage_smoke | PASSED | 21.43s | 0 |

*artifact `arbitrage/observations.jsonl` sha256 `0497c5d8533e67b58a7cae8c0ceefed46e0b8a07f3107abb6e573f509be41680`*

*artifact `arbitrage/smoke_report.md` sha256 `331470f2245e7b0d72fad3afc612889090654027f8c14f705a1a02e54861a2f2`*
