# Transport probe report

Synthetic op: 1× tools/list + 5× get_server_stats per transport.
Bytes are JSON-encoded payload size (proxy for wire bytes — both transports use JSON-RPC).

| Transport | Tools | tools/list ms | tools/list bytes | call p50 ms | call p95 ms | mean resp bytes | wall ms | Error |
|-----------|-------|--------------:|-----------------:|------------:|------------:|----------------:|--------:|-------|
| stdio | 140 | 21.4 | 54.7 KiB | 6.7 | 8.3 | 217 B | 6328 | |
| streamable-http | 140 | 41.4 | 54.7 KiB | 15.9 | 21.2 | 217 B | 2385 | |

## stdio → streamable-http delta

- tools/list latency: +20.0 ms
- get_server_stats p50: +9.3 ms
- get_server_stats p95: +12.9 ms
