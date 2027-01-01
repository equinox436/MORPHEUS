# MORPHEUS — Security-Critical Classification

**Status:** classification complete; privacy-to-action chain trace in progress.
**Rule:** these are **never** removed or simplified to reduce file count.
**Governing invariant:** *MORPHEUS must never interact with a screen, application
or process outside the permissions granted to it.*

That invariant — not any individual file — is the asset. A desktop automation bot
acts on whatever is in front of it; a trustworthy personal assistant acts only
inside a granted boundary. Every item below exists to hold that boundary.

Generated from `graphify-out/graph.json` (8,447 nodes / 21,582 edges).

---

## 1 · Classification

### 1a. Rust enforcement tier

| File | Nodes | Role in the invariant |
|---|---:|---|
| `clients/core/src/privacy.rs` | 45 | **Defines the boundary.** `TargetBinding`, `CaptureScope`, `CapturePlan`, `WindowInfo`. Module doc: *"What a client may capture and read."* |
| `clients/core/src/session.rs` | 45 | Privacy-binding logic; where a binding is established and carried. |
| `clients/core/src/safety.rs` | 32 | `InputArbiter`, `ConfirmPolicy`, `Decision`, `Approve`/`Deny`, `KillSwitch`, `check_mode()`, `modes_gate_commands()`. |
| `clients/windows/src/uia.rs` | 64 | `UiaAct` authorization — element queries and the act path. |
| `clients/brain/gate/src/deny.rs` | 96 | Categorical denials (shell commands, escape codes). |
| `clients/brain/gate/src/rules.rs` | 69 | Gate rules; `Deny` at L69. |
| `clients/brain/gate/src/agent.rs` | 18 | Agent-side confirm handling (`CONFIRM` L203). |
| `clients/brain/gate/src/lib.rs` | 1 | Gate entry point. |

### 1b. Python decision tier

| File | Nodes | Role in the invariant |
|---|---:|---|
| `src/morpheus/safety/gate.py` | 141 | `SafetyGate.assess()` — rules (frame-independent) + risk score (frame-dependent). |
| `src/morpheus/safety/acting.py` | 13 | **The acting lock.** `AgentActing` (L39), `acting()` (L82, deg 19), `LockUnavailable` (L47), `lock_path()` (L59). |
| `src/morpheus/safety/killswitch.py` | 8 | `KillSwitch` (L8, deg 31), `.on_escape()` (L15), `.trigger()` (L24), `.stopped()` (L30). |
| `src/morpheus/brain/loop.py` | 167 | Turn loop; `.acting()` at L2457; `_dispatch()` stop check at L1357-1372. |
| `src/morpheus/act/executor.py` | 11 | Execution; honours dry-run and kill switch. |
| `src/morpheus/server/session.py` | 45 | `acting_code()` (L236); where the brain learns what it may touch. |

**Total classified: ~629 graph nodes.**

---

## 2 · The chain's load-bearing symbols

| Symbol | Degree | Location |
|---|---:|---|
| `TargetBinding` | 67 | `clients/core/src/privacy.rs:L18` |
| `SafetyGate` | 139 | `src/morpheus/safety/gate.py:L1857` |
| `KillSwitch` (Python) | 31 | `src/morpheus/safety/killswitch.py:L8` |
| `WindowInfo` | 19 | `clients/core/src/privacy.rs:L52` |
| `CaptureScope` | 17 | `clients/core/src/privacy.rs:L25` |
| `CapturePlan` | 10 | `clients/core/src/privacy.rs:L59` |
| `UiaAct` | 11 | `clients/windows/src/uia.rs:L243` |
| `Decision` | 11 | `clients/core/src/safety.rs:L75` |
| `InputArbiter` | 8 | `clients/core/src/safety.rs:L84` |
| `KillSwitch` (Rust) | 8 | `clients/core/src/safety.rs:L12` |
| `ConfirmPolicy` | 7 | `clients/core/src/safety.rs:L131` |
| `AgentActing` | 18 | `src/morpheus/safety/acting.py:L39` |
| `acting()` | 19 | `src/morpheus/safety/acting.py:L82` |
| `.binding()` | — | `privacy.rs:L37`, `session.rs:L214` |
| `check_mode()` | — | `clients/core/src/safety.rs:L139` |
| `modes_gate_commands()` | — | `clients/core/src/safety.rs:L214` |
| `.acting()` | — | `src/morpheus/brain/loop.py:L2457` |

326 edges in the graph touch these symbols. The highest-betweenness node in the
entire graph is `TargetBinding` — a two-field privacy type — which is the graph
confirming that privacy sits *upstream* of capture, accessibility, input and
confirmation.

**`TargetBinding` is `{ pid, start_time }`:**
> *"A pid alone can be reused; the start time pins it."* — `privacy.rs:L16`

This is a TOCTOU defense against PID reuse. Removing `start_time` to "simplify"
the type would silently reintroduce that hole.

---

## 3 · The regression net — 314 tests across 87 files

These pin the invariants. **They are the tripwire:** if anyone simplifies the
classification above, these are what must fail.

### Directly pinning the boundary

| Test file | Count | What it pins |
|---|---:|---|
| `tests/test_acting_lock.py` | 11 | *"One agent acts on this computer at a time"* — second holder refused, lock let go, dry-run/guide don't take it, unwritable home refuses plainly. |
| `tests/test_stop_before_send.py` | 16 | *"Stop is honoured right before every send"* — kill switch during the prompt still skips. |
| `tests/test_safety_tasks_capture.py` | 21 | *"a defender change never softens the agent deny"*, escape-code commands ask. |
| `tests/test_guide.py` | 15 | *"Guide mode: explain, point and draw, never act"* — every acting command refused, even without the brain. |
| `tests/test_cli_refocus.py` | 30 | Approved lines go to the **target app**, not the terminal. |
| `tests/test_gate_focus_holds.py` | 8 | Refused releases, stale focus reports don't count. |
| `tests/test_private_drive_shortcuts.py` | 6 | Private mode refuses system shortcuts, screenshot chords, Spotlight. |
| `tests/test_gate_bypasses.py` | 5 | Space/Return on focused Delete/OK asks. |
| `tests/test_owner_token.py` | 4 | *"another client cannot turn confirmations off or allow drive"*. |
| `tests/test_gate_fast_path.py` | 4 | **`test_names_it_does_not_understand_fail_closed()`**, `test_a_secure_subrole_is_never_fast()`. |
| `tests/test_gate_never_laxer.py` | 3 | *"The deny check is never laxer than main's reading"* — Rust must not diverge from Python. |
| `tests/test_firstrun.py` | 5 | `test_scripted_model_never_acts_outside_dry_run()`. |
| `tests/test_elements.py` | 4 | **`test_element_command_cannot_bypass_confirmation()`**. |
| `tests/test_data_dir.py` | 3 | *"~/.morpheus … must stay private (0700)"*, refuses a dir others could write. |
| `tests/test_egress_allowlist.py` | 2 | *"a cloud backend the user did not configure is refused"*. |
| `tests/test_privacy.py` | 1 | `test_lit_outside_share_uses_only_pixels_outside_the_box()`. |
| `tests/test_frames_held.py` | 2 | Frame hold while a password field cannot be hidden. |
| `tests/test_routine_replay_asks_again.py` | 1 | **`test_a_search_field_that_became_secure_is_not_typed_into()`**. |
| `tests/test_windows_policy.py` | 5 | `test_lock_and_run_always_confirm()`, permanent delete confirms before the decider. |

Plus the Rust-side pin: **`binding_one_store_app_never_captures_another()`** —
`clients/windows/src/winlist.rs:L443`.

### Fail-closed language already present in test names

The codebase already treats fail-closed as a stated property, not an accident:
`test_names_it_does_not_understand_fail_closed`, `test_a_secure_subrole_is_never_fast`,
`test_a_keyless_local_model_is_not_refused`, `test_a_malformed_hold_is_refused`,
`test_a_config_path_that_is_not_a_regular_file_is_refused`.

---

## 4 · Scope note for future work

Before **any** deletion or simplification in the files of §1:

1. This classification is the input — do not shrink it to reduce file count.
2. The 314 tests in §3 must stay green.
3. The privacy-to-action chain trace (in progress) must show no new fail-open path.
4. `TargetBinding.start_time`, `CaptureScope::Private` fail-closed, and the
   acting lock are load-bearing, not incidental.
