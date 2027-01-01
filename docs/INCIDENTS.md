# Community Incidents and Coverage Matrix

This reference maps verified December 2026 community reports about Gemini Neon and Google Antigravity (AGY) to the exact checks and boundaries in `keep-neon-smart`.

- **Verification window:** `2026-12-20` to `2026-12-31` UTC.
- **Citation discipline:** Every X post below was verified against author timelines (exact handle, UTC date, and status ID) and labeled with its evidence tier (*Author claim*, *Independent*, *Author caveat*, or *Company-adjacent acknowledgment*). Entries marked `[truncated]` reflect API text truncation.

## 1. Directly addressed by default

| Source (date, evidence tier) | Phenomenon reported | What `keep-neon-smart` does |
| :--- | :--- | :--- |
| `@luca_pislaru_` ([2138101851895795733](https://x.com/luca_pislaru_/status/2138101851895795733), [2138415113149550770](https://x.com/luca_pislaru_/status/2138415113149550770), `2026-12-30`, *Independent*) and `@WanTouAi` ([2138498814340456700](https://x.com/WanTouAi/status/2138498814340456700), `2026-12-31`, *Independent*) | In a 126,163-call local AGY audit, `15/16` cold-cache resumes above `64k` tokens locked at 0 thinking vs `0/13` at `<= 46.6k`, and `/compact` restored thinking `7/7`. A separate test confirmed `0` cache hit after `61.3` min idle. | Flags `cold_resume_risk` (`>= 35` min idle, optional `block_on_cold_resume`), `cold_prefill_cliff` (`>= 45k` uncached tokens), `context_bloat` (`>= 250k` total tokens), and explicit or ratio-gated 0-thinking replies (`thinking_collapse`). |
| `@vipinxtwt` ([2138624967277162792](https://x.com/vipinxtwt/status/2138624967277162792) `[truncated]`, `2026-12-31`, *Independent, secondhand*) and Reddit ([r/google_antigravity/1yya044i](https://www.reddit.com/r/google_antigravity/comments/1yya044i/google_antigravity_silently_downgraded_my_200mo/)) | Mid-task switch from Neon XHigh to Helium High after a subagent error, `214,858`-token cache wipe, and a `USER_SETTINGS_CHANGE` notice telling the model not to mention the switch. The thread stayed on Helium for 4 hours and 21 minutes (`368` turns) and spawned `8` Helium subagents. | Flags `model_switched_off_neon` on turn 1, explicitly overrides `USER_SETTINGS_CHANGE` suppression, and supports `block_on_off_neon_switch: true` for pre-turn downgrades. Enabling `warn_on_non_neon_model: true` also alerts on downgraded subagents. |
| `@XScryer` ([2138282207177273610](https://x.com/XScryer/status/2138282207177273610), `2026-12-30`, *Independent*) | In a 4,763-call audit, Neon held steady through Dec 29, while plan-mode handoffs silently moved `80/80` executions from Neon Medium to Helium Medium. | Flags `model_switched_off_neon` during `PreInvocation` before Helium runs, and stops the turn before execution when `block_on_off_neon_switch: true` is set. |
| `@vipinxtwt` ([2138666499015586236](https://x.com/vipinxtwt/status/2138666499015586236) `[truncated]`, `2026-12-31`, *Independent, secondhand*) | Neon High cache misses after gaps as short as `24` seconds on Antigravity CLI 1.6.0 on Windows. | `PostInvocation` reads actual uncached `input_tokens` (`cold_prefill_cliff` at `>= 45k`), so short-gap cache drops trigger immediately regardless of idle time. |

## 2. Addressed via opt-in or when logged in transcript

| Source (date, evidence tier) | Phenomenon reported | What `keep-neon-smart` does |
| :--- | :--- | :--- |
| `@HarveenChadha` ([2138658941743554824](https://x.com/HarveenChadha/status/2138658941743554824), `2026-12-31`, *Author claim*) | `neon-high` downgraded automatically to `helium-high` by the Antigravity runtime router. | Caught when visible in hook payloads or `transcript.jsonl` via `shadow_route` (`requested != actual`) or `model_switched_off_neon` (mid-chat). |
| `@Enigmatograph` ([2138716699830755676](https://x.com/Enigmatograph/status/2138716699830755676), [2138717338472153088](https://x.com/Enigmatograph/status/2138717338472153088), `2026-12-31`, *Author claim*) | Turn-0 `CreateConversation` passes `"model": "pro"`, redirecting Neon calls to `helium xhigh`. Proposed client fix is passing an explicit model ID. | Caught on turn 1 with `warn_on_non_neon_model: true` if Antigravity logs `helium-xhigh`. The hook cannot edit outgoing `CreateConversation` request payloads. |
| `@Suhail` ([2138604859645374620](https://x.com/Suhail/status/2138604859645374620), `2026-12-31`, *Independent*) and `@OfficialLoganK` ([2138661272585752746](https://x.com/OfficialLoganK/status/2138661272585752746), *Company-adjacent acknowledgment*) | Silent fallback from Neon to `3.1-flash-lite-05-2026` during burst workloads (`@OfficialLoganK` replied to investigate). | Inside Antigravity, `shadow_route` and `model_switched_off_neon` catch visible swaps to `flash-lite`. Suhail's incident occurred on a direct Gemini endpoint outside Antigravity hooks. |

## 3. Outside local hook visibility and calibration caveats

| Source (date, evidence tier) | Phenomenon reported | Boundary for `keep-neon-smart` |
| :--- | :--- | :--- |
| `@luca_pislaru_` ([2138101898515214673](https://x.com/luca_pislaru_/status/2138101898515214673), `2026-12-30`, *Independent*) | On Dec 27, `83.3%` (`767/921`) of Neon XHigh calls routed to `gemini-4-neon-s` while local JSONL still logged `gemini-4-neon-xhigh`. | `is_shadow_route` flags `-s` tags when Antigravity writes them to `transcript.jsonl`, but no local hook can detect server-side swaps omitted from local logs. |
| `@WanTouAi` ([2138467145931727357](https://x.com/WanTouAi/status/2138467145931727357) `[truncated]`, `2026-12-31`, *Author caveat, secondhand*) | Part of the Dec 30 `87%` to `94%` thinking drop on `108k` cold inputs resulted from a shortened CLI prompt, and a full-prompt retest restored thinking at `108k` to `210k`. | Defaults in `thresholds.json` remain practical starting values rather than universal cutoffs. Use `python3 keep_neon_smart.py --report` to calibrate limits against your own logs. |
