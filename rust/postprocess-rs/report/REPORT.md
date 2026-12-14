## `postprocess-rs` in Rust

![postprocess-rs report card](card.svg)

| | |
| --- | --- |
| Unit | `server/app/postprocess/` (Python) |
| Comparison | exact |
| Recorded cases matched | 1064 / 1064 |
| Speedup, call included | 1.3x (geometric mean) |
| Fallback to the original | 0.0% (0 of 1064 recorded cases) |
| Switched on | off |
| End state | scaffold: delete the bindings at cut-over |

Note: error messages not compared: 23 recorded errors checked by class only ('record --messages' compares the text too)

| Function | Cases | Original per call | Rust per call | Speedup |
| --- | ---: | ---: | ---: | ---: |
| `apply_deterministic_cleanup` | 237 | 29.1 µs | 297.6 µs | 10x slower |
| `parse_glossary` | 202 | 1.7 µs | 1.4 µs | 1.2x |
| `phonetic_key` | 393 | 4.7 µs | 1.4 µs | 3.3x |
| `apply_phonetic_glossary` | 232 | 40.0 µs | 4.9 µs | 8.2x |

### Kept in Python

| Export | Where | Reason |
| --- | --- | --- |
| `LLMResult` | `server/app/postprocess/llm.py:21` | class: decorated with '@dataclass', public class attribute 'llm_fallback', public class attribute 'text' |
| `LLMPostProcessor` | `server/app/postprocess/llm.py:26` | class: '@property' method 'is_configured', async or generator method 'process', public attribute 'api_key' set by '__init__', public attribute 'base_url' set by '__init__', public attribute 'model' set by '__init__', public attribute 'timeout_sec' set by '__init__' |

Measured with `rust-anything report` on x86_64, 6 cores, Windows: `diff` replays every recorded case, `bench` times them on both sides as callers call them. Reproduce: `rust-anything diff` and `rust-anything bench` in the crate folder.
