# ZOGO Home Real-Device Gate

ZOGO Home is simulator-first. The initial implementation does not connect to, operate or claim
to operate a physical valve or other household device. A simulated readback verifies only
simulated world state.

No real device provider is enabled in the first scope. Before any real provider can be
implemented, it must have:

- a hardware-specific safety review by a named accountable person;
- explicit per-device user setup and scoped authorization;
- credentials stored outside the repository in a secret manager;
- capability discovery from the physical device;
- approval by a second human;
- an immutable action receipt;
- an independent physical readback sensor; and
- an executed, reproducible containment verification plan.

None of these preconditions is met in the current demo. ZOGO Home is not a replacement for
smoke alarms, certified safety systems, emergency services or human judgment.
