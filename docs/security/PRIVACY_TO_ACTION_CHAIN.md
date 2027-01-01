# MORPHEUS — The Privacy-to-Action Security Chain

**Milestone:** establish the complete privacy-to-action security chain *before*
deleting any related code.

**Governing invariant:**
> MORPHEUS must never interact with a screen, application or process outside the
> permissions granted to it.

This document is the verified map of that chain — every link traced to
`file:line`, with the failure mode of each. It is the input to any future
deletion or simplification work, not a description of it.

Companion: `SECURITY_CLASSIFICATION.md` (what is security-critical + the 314
tests that pin it).

---

## 0 · The chain in one view

```
  GRANT            BIND              CAPTURE            READ
CaptureScope ──► TargetBinding ──► FrameGuard ──► element_table
  (type-safe)     {pid,start_time}   (latched)        (owner filter)
     │                │                 │                  │
     │                │                 ▼                  ▼
     │                │          session.rs:329      privacy.rs:277
     │                │          every frame         secure||owner≠bind
     │                ▼
     │           locate()  ◄──────── same rules as the table
     │          uia.rs:215
     │                │
     ▼                ▼
  check_mode ──► SafetyGate.assess ──► _dispatch ──► executor
  safety.rs:139   gate.py:2165        loop.py:1357
     │                │                    │
     │                │                    ▼
     │                │            _stopping() FIRST (L1367)
     │                ▼
     │          score is None → CONFIRM (L2218)
     ▼
  ConfirmPolicy::default() = Deny   ·   acting() lock   ·   Esc×2 kill
```

Eleven links. Each below.

---

## 1 · GRANT — the permission is a type, not a flag

`clients/core/src/privacy.rs:24-48`

```rust
pub enum CaptureScope {
    FullScreen { display: u32 },
    Private { display: u32, binding: TargetBinding, name: String },
}
```

**`Private` carries `binding: TargetBinding` — non-optional.** You cannot
construct a Private scope without a binding, and `binding()` (L37) returns
`Some` for Private *by construction*.

**Why this matters more than it looks.** `FrameGuard::allow()` has one branch
that returns `true` unconditionally — L177, `let Some(binding) = self.binding
else { return true }`. That branch means *"no binding was claimed, so nothing is
restricted."* It is **unreachable in Private mode** because the type cannot hold
`None`.

> **The fail-closed property is enforced by the type system, not by a runtime
> check someone could forget.**

**Deletion hazard:** changing `binding: TargetBinding` → `binding: Option<TargetBinding>`
(to "make it more flexible") would make L177 live and silently convert Private
mode into FullScreen whenever the binding is absent. No test would fail at the
type level; only behaviour tests would catch it.

---

## 2 · BIND — a pid alone is not an identity

`clients/core/src/privacy.rs:16-22`

```rust
/// One app instance. A pid alone can be reused; the start time pins it.
pub struct TargetBinding {
    pub pid: u32,
    pub start_time: u64,   // Windows: creation FILETIME, Linux: /proc start ticks
}
```

Constructed at `clients/windows/src/uia.rs:172` and `clients/windows/src/winlist.rs:155`:

```rust
owner: start_time(e.process_id).map(|start_time| TargetBinding { pid: e.process_id, start_time })
```

**Deletion hazard:** `start_time` looks like redundant metadata on a two-field
struct. It is a TOCTOU defense against PID reuse — remove it and a dead
process's pid, recycled by the OS, silently inherits the old app's permissions.
`privacy.rs:437` and `uia.rs:500` (`let reused = TargetBinding { pid: 10, start_time: 1 }`)
exist specifically to pin this.

---

## 3 · CAPTURE — latched, per-frame, fail-closed

`clients/core/src/privacy.rs:153-191`, enforced at `clients/core/src/session.rs:309,329,331`

```rust
pub fn allow(&mut self, owner: Option<TargetBinding>, probe: &dyn ProcessProbe) -> bool {
    if self.tripped.is_some() { return false; }              // L174  latched forever
    let Some(binding) = self.binding else { return true };   // L177  unreachable in Private
    let why = if owner != Some(binding) {                     // L178  foreign frame
                  Some("frame not from the bound target")
              } else if probe.start_time(binding.pid) != Some(binding.start_time) {
                  Some("target exited or its pid was reused") // L180  PID reuse, re-checked every frame
              } else { None };
    if let Some(why) = why { self.tripped = Some(why.to_string()); return false; }
    true
}
```

Enforcement points:

| Where | What |
|---|---|
| `session.rs:165` | `FrameGuard::new(&cfg.scope)` — built from the scope |
| `session.rs:329` | `if !self.guard.allow(frame.owner, self.b.probe.as_ref())` — **every frame** |
| `session.rs:309` | `if self.stopped \|\| self.guard.tripped().is_some()` — latch short-circuits capture |
| `session.rs:331` | `.push(format!("capture stopped: {}", ...))` — records the reason |

Four properties, all verified:

1. **Latched** — `tripped` is one-way (L174). Capture never resumes.
2. **Foreign frame** — `owner != Some(binding)` trips (L178).
3. **PID reuse re-checked every frame** (L180), not once at startup.
4. **Unknown owner = deny** — `owner: None` ≠ `Some(binding)` → trips. Pinned by
   `privacy.rs:439`: `assert!(!g.allow(None, &alive), "unknown owner")`.

Pinned by `privacy.rs:430` `frame_guard_latches_on_a_foreign_frame_or_pid_reuse`,
including `privacy.rs:435` *"stays stopped for good"*.

> Note: `win/capture.rs:81` (`SetMultithreadProtected`) and `win/monitor.rs:54`
> are unrelated uses of the identifier `guard` — not this guard.

---

## 4 · READ — the element table never holds a foreign element

`clients/core/src/privacy.rs:271-280`, `privacy.rs:240`

```rust
element_table(roots, binding, frame)
// inside the walk:
if n.secure || n.owner != Some(binding) { skip }
```

- `AxNode.secure` (`privacy.rs:206`): *"Password or other protected text: never
  listed, nor anything under it"* — the subtree is excluded, not just the node.
- `dialog_text` (`privacy.rs:240`) applies the same filter: `n.secure || n.owner != Some(binding)`.

**Fail-closed:** an element with `owner: None` (unknown) fails `!= Some(binding)`
and is skipped.

---

## 5 · ACT — the same rules, re-verified at press time

`clients/windows/src/uia.rs:203-239`

```rust
/// The live element the session picked from the table: walked with the same
/// rules as the table (other processes and password subtrees skipped), same
/// role and names, rect within a pixel. None when it is gone.
pub fn locate(roots, el, start_time, target: TargetBinding) -> Option<&UiaElement> {
    fn walk(e, el, start_time, target) -> Option<&UiaElement> {
        if e.is_password || start_time(e.process_id) != Some(target.start_time)
           || e.process_id != target.pid { return None; }        // L215
        // role + names + rect within 1px  (L226-232)
    }
}
```

Three things to note:

1. **Read-time and act-time share one authorization rule.** The doc comment says
   *"walked with the same rules as the table"* — there is not a second, divergent
   check that could be updated without the first.
2. **Triple refusal at L215** — password, PID-reuse, wrong pid → `None` → the act
   cannot proceed.
3. **Rect match within 1 pixel** (`close = |a-b| <= 1`, L225) defeats TOCTOU: if
   the UI changed between table build and press, role/names/rect no longer match
   and the act fails rather than landing on whatever is there now.

Plus `plan_act` (`uia.rs:276-278`):
`return Err("bad_command: secure text fields are never read or typed by element")`.

---

## 6 · MODE — background requires a binding

`clients/core/src/safety.rs:139-159`

```rust
pub fn check_mode(session_mode: Mode, cmd_mode: Option<Mode>, drive_consent: bool, bound: bool) -> Result<(), String> {
    if let Some(m) = cmd_mode && m != session_mode { return Err(...); }
    match session_mode {
        Mode::DryRun => Ok(()),
        Mode::Guide => Err("bad_command: guide mode never acts"),        // L153 unconditional
        Mode::Background if !bound => Err("no_target_app"),             // L154 binding required
        Mode::Background => Ok(()),
        Mode::Drive if !drive_consent => Err("bad_command: drive needs consent"),
        Mode::Drive => Ok(()),
    }
}
```

**L154 is the mode-level expression of the invariant:** background mode has no
permission without a bound target.

Test `safety.rs:214` `modes_gate_commands` pins **L224-225**: *"guide never acts,
even bound and consented"*.

> `modes_gate_commands` is a **test function name** (`safety.rs:214`), not an API.

---

## 7 · CONFIRM — deny is the default

`clients/core/src/safety.rs:130-135`

```rust
pub enum ConfirmPolicy {
    #[default]
    Deny,
    Approve,
}
```

Pinned by `safety.rs:228`: `assert_eq!(ConfirmPolicy::default(), ConfirmPolicy::Deny)`.

A client that never answers `confirm.request` therefore **denies by default** —
the absence of an answer is not consent.

---

## 8 · INTERRUPT — the user always outranks the agent

`clients/core/src/safety.rs:96-126`

| Line | Behaviour |
|---|---|
| L97 | `e.tag == EVENT_TAG` → `Ignore` — **the agent's own synthetic input is never read as a user interrupt** (prevents a feedback loop where agent input interrupts agent input) |
| L100-103 | Esc → `kill.on_escape(t)` → `KillAll` on twice within 1 s |
| L110 | `!agent_busy` → `Ignore` |
| L114 | key / mousedown / scroll → `Interrupt` |
| L115-123 | mousemove → `Interrupt` only after 3 within 0.25 s (a nudge is not a takeover) |
| L124 | keyup / mouseup → `Ignore` |

Tests: `escape_twice_within_a_second_kills` (L174),
`agent_input_is_ignored_and_user_input_interrupts` (L183).

---

## 9 · PYTHON GATE — stop is checked first, per line

`src/morpheus/brain/loop.py:1357` `_dispatch`

```
L1367  if self._stopping():      → skip, record "(skipped: interrupted)", return
L1374  refuses(cmd)              → refuse
L1377  refuses_draw()
L1379  skips_past_stroke_limit()
L1381  MUTATING && _repeats()    → gate.finalize(Verdict("deny", "repeated action")), return
L1444  verdict = await self._finalize(cmd, await assessment)
L1452  verdict.action == "deny"  → L1468 return   ← never reaches the executor
L1471  if self._stopping():      → skip           ← "Stopped while the gate ran (a decider
                                                    call, a confirmation): a stopped run
                                                    sends nothing more."
L1482  executor.execute(...)
L1485  res.error == STOPPED_BEFORE_SEND → skip    ← the sink saw the stop before it posted
L1504 / L1509  fast-path fallback re-checks stop
```

**Three independent stop checks between gate and execution** (L1471, L1485,
L1504/L1509), plus the per-line check at L1367.

> **This is what validates the Phase 1 design.** `max_commands_per_turn = 16`
> batches more lines, but `_stopping()` is the *first* statement in `_dispatch`
> and runs per queued line — so a stop during a 16-line batch skips every
> remaining line. The batch size buys staleness, not risk. (The `gate.assess`
> frame was deliberately left untouched.)

---

## 10 · `SafetyGate.assess` — no score means ask, not allow

`src/morpheus/safety/gate.py:2165-2233`

```
L2190  v = self.rule_check(cmd, held)        ← frame-independent, runs FIRST, always
L2191  deny → return immediately
L2193  if v is None and needs_risk_check(...)
L2194    fast_allow() → allow
L2197    score, ms, backend = await self.risk(...)
L2198    floors: unknown focus (L2199), Return may send (L2201), Tab-then-press (L2214)
L2218  if score is None → Verdict("confirm", "no usable risk score: {backend}")
L2222  score >= threshold → confirm
L2224  floor → confirm
L2232  else → allow
L2233  return v or Verdict("allow")
```

**The load-bearing line is L2218**, commented: *"No usable score (a broken
decider…): ask rather than read nothing as 'no risk'."* A failing decider
produces **more** asking, not less.

**L2224** carries the incident that motivated floors: *"the same press on button
'Delete selected' scored 0.93, 0.70 and 0.36, and at 0.36 a report was deleted
without asking"* (dev #353). A target whose own name says send/submit/delete/pay
asks whatever the score.

`rule_check` (L1995) covers text rules, multiline→Return, and held-modifier
chords *before* any model is consulted.

### The `hold`/`release` question — checked, not a gap

`needs_risk_check` (L2020) handles mutating verbs **before** the `CHECK_VERBS`
fallthrough at L2033:

| Line | Case |
|---|---|
| L2021 | `hold`/`release` + `key == "mouse"` → `True` — *"the release is where a button fires (hold on one spot, move, release on Delete)"* |
| L2025 | `release all` with mouse held → `True` |
| L2027 | `is_focus_key` → `True` — *"`hold return` presses the focused button like `press return`"* |
| L2029 | held non-modifier, not in `SAFE_KEYS` → `True` |

`CHECK_VERBS` (L1696) alone would have looked like a bypass for `hold`/`release`;
it is not, because those returns precede the fallthrough.

`ordered_verdict` (L2238) re-runs `rule_check` on allow-verdicts **in command
order**, so a line assessed concurrently before an earlier hold ran is checked
again against the keys actually held (public #332).

---

## 11 · AUTHORITY — who may loosen what

Three **separate** knobs; conflating them is the main misreading risk:

| Knob | Source | Who can change it |
|---|---|---|
| `SafetyGate.mode` = `cfg.risk_check` | config / `.env` | user only |
| `session.confirmations` | `session.create` | **owner token only** |
| `session.mode` (dry-run/guide/drive/background) | `session.create` | `validate_mode` + `self.modes` (L452) |

### `mode == "off"` cannot reach a live session

`src/morpheus/server/dispatch.py:121-140`

```python
live = session.mode != "dry-run"
super().__init__(..., mode=cfg.risk_check if not live else "mutating", ...)
# "risk_check = 'off' only applies to dry runs. In background and drive mode,
#  sends, deletes, purchases, payments and credentials are always risk-checked,
#  whatever the config file says; they ask first unless the user turned
#  confirmations off in the app."
```

**Live sessions are always `"mutating"`.** `risk_check = off` is reachable only
in dry-run, where nothing acts.

Also `dispatch.py:152-154` — an unreadable `held` report counts as **every
modifier held** (*"A report the gate cannot read counts as every modifier held"*).
Fail-closed: malformed input widens asking, never narrows it.

### The owner token

`src/morpheus/server/__init__.py:60-127`

- L61 `os.environ.pop(...)` — token removed from the environment; min length 32
- L56-57 `OWNER_APP_ROLE` / `OWNER_BRAIN_ROLE` — *"two labels keep one side's
  proof from being replayed as the other's"*
- L105 single-use nonces — *"a proof is good once"*
- L117 raw token no longer accepted, HMAC proof only
- L121 `hmac.compare_digest` — constant-time
- **L145-149**: token configured but no proof → `ws.close(1008, "this brain
  serves only the app that started it")` — **no session at all**

Policy at L93-97: *"a brain started by hand (no token) serves any local client,
and those can only make settings stricter."*

### Enforcement of "only the owner may loosen"

`src/morpheus/server/session.py:478-482`

```python
asked = data.get("confirmations")
if asked is True:
    self.confirmations = True   # anyone may ask for confirmations   (tighten)
elif asked is False and self.owner:
    self.confirmations = False  # only the app that started the brain turns them off
```

A non-owner sending `confirmations: False` matches **neither** branch — no
error, but the value stays at its default `True` (L319). Tightening is open to
all; loosening requires the token.

`self.owner` is read in exactly two places: `session.py:481` (confirmations) and
`session.py:1438` (drive consent).

---

## 12 · THE ACTING LOCK

`src/morpheus/safety/acting.py`

- **L69-71 `lock_path()`** — `Path.home() / ".morpheus" / "acting.lock"`,
  *"Fixed per user: a run cannot pick another lock with `--data-dir`"* — path
  bypass is closed.
- **L49-53 `LockUnavailable`** — *"the lock cannot be taken… the run refuses,
  since it could not tell whether another one acts"* — fail-closed on unknown
  state, whether the file cannot be opened or this Python has no locking
  primitive at all.
- **L100-101** — dir `0o700`, file `0o600`.
- **L109** second holder → `AgentActing` (a `ValueError`, so control/MCP callers
  get the message rather than "control request failed").
- **L117** `os.close(fd)` releases the flock; a crashed run lets go at once.
- Motivation (L1-17): public #63 — a model that types a Morpheus command into a
  terminal cannot start a second agent behind the first one's back.

### ✅ FIXED — the one genuine fail-open is now a refusal

```python
# acting.py:78 (old)
return True  # no lock call on this system
```

If **neither** `fcntl` nor `msvcrt` is importable, `_try_lock` used to report
success and two agents could both proceed — the opposite of `LockUnavailable`'s
fail-closed stance two lines above, and the only place in the chain where
"I cannot tell" became *proceed* rather than *refuse*.

**Severity was low.** Unreachable on Windows (`msvcrt`), macOS and Linux
(`fcntl`); only exotic embeddings lack both.

**Now (`acting.py:74-90`, `105-107`):** `_try_lock` returns `None` for "no
primitive" — its contract is *True: we hold it / False: another run does /
None: cannot tell* — and `acting()` raises `LockUnavailable()` with its own
message ("this Python has no file locking), so it will not act"). The
originally suggested `return False` was deliberately refined: it would have
failed closed but raised `AgentActing` claiming *another* agent is acting
when none exists. Test: `test_a_python_without_a_locking_primitive_refuses`.

---

## 13 · Gaps and structural risks

Ordered by priority.

### 13.1 ✅ FIXED — `acting.py` — no locking primitive now refuses
See §12. What was the chain's only fail-open (`return True # no lock call on
this system`) now returns `None` from `_try_lock` and raises `LockUnavailable`
with its own accurate message, so "I cannot tell" means *refuse*. Covered by
`test_a_python_without_a_locking_primitive_refuses`.

### 13.2 "Only the owner may loosen" is per-setting, not structural
`session.py:481` and `session.py:1438` each implement the rule individually.
There is no shared helper that says *"this field may only be loosened by an
owner."* **A future setting added without its own check would silently default
to open.** The policy comment at `session.py:320-322` states the rule but does
not enforce it generically.

This is the highest-value hardening: not a bug today, but the pattern that
produces one later.

### 13.3 ✅ VERIFIED — `check_mode`'s `bound` argument
Traced to source. It is **not** a separate boolean that could drift from the
scope; it is derived directly from `CaptureScope`:

```
session.rs:550   let target = self.binding();
session.rs:214   fn binding() { self.cfg.scope.binding() }
privacy.rs:37    Private → Some(binding)  |  FullScreen → None
session.rs:551   safety::check_mode(self.cfg.mode, c.mode, self.cfg.drive_consent,
                                    target.is_some())?
safety.rs:154    Mode::Background if !bound => Err("no_target_app")
```

So `bound == true` is reachable **only** when the scope is `Private`, and
`Private` cannot exist without a `TargetBinding` (§1). The two checks are the
same fact expressed twice, not two facts that can disagree.

Call-site context is also fail-closed:
- `session.rs:543` — `if self.stopped { return Err("bad_command: stopped by the user") }` runs **first**
- `session.rs:547` — `if !line.posts_input() { return Ok(...) }` — the check only matters for lines that actually post input
- `session.rs:668` — `self.binding().ok_or("no_target_app")?` — a second site requiring the binding outright
- `session.rs:229` — the element-table capability is advertised only when `target_app.is_some()`

### 13.4 No single document asserted the chain before this
Several links were documented only in comments incidentally explaining a nearby
line (`privacy.rs:16`, `dispatch.py:132`, `acting.py:1`, `session.py:467`). The
invariant itself appears nowhere in the source as a stated property. This
document is the first place the eleven links are named together.

### 13.5 Verified sound (recorded so they are not re-investigated)
- `FrameGuard` latch and per-frame check — ✅ `session.rs:329`, test `privacy.rs:430`
- Private binding non-optional — ✅ type-enforced, `privacy.rs:31`
- Element table owner + secure filter — ✅ `privacy.rs:277`, `privacy.rs:240`
- Act-time re-verification — ✅ `uia.rs:215`, same rules as the table
- Guide never acts — ✅ `safety.rs:153`, test `safety.rs:224`
- Background needs binding — ✅ `safety.rs:154`
- ConfirmPolicy defaults to Deny — ✅ `safety.rs:131`, test L228
- Stop checked before every line and twice more before send — ✅ `loop.py:1367/1471/1485`
- No risk score → confirm — ✅ `gate.py:2218`
- Live sessions always risk-checked — ✅ `dispatch.py:136`
- Owner-only confirmation opt-out — ✅ `session.py:473`
- Hold/release gated despite not being in `CHECK_VERBS` — ✅ `gate.py:2021-2032`
- Agent's own input cannot fake a user interrupt — ✅ `safety.rs:97`

---

## 14 · Rules for future work on this chain

1. **Do not remove or simplify any link in §1-§12 to reduce file count.**
2. `TargetBinding.start_time`, `CaptureScope::Private`'s non-optional binding,
   `FrameGuard`'s latch, `ConfirmPolicy::default() = Deny`, and the acting lock
   are **load-bearing**, not incidental.
3. The 314 tests in `SECURITY_CLASSIFICATION.md` §3 must stay green — they are
   the tripwire.
4. Any change must show **no new fail-open path**: every "I cannot tell" must
   return *refuse*, never *proceed*.
5. If a new setting is added, it must carry an owner check (`session.py:473`
   pattern) or §13.2 becomes a real hole.
