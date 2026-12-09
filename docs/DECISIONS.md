# Decisions

Decisions taken where the specification (`README.md`) was silent. One bullet per decision.

## Environment

- The spec targets Python 3.12+ and pins `bcrypt==4.0.1`. The project uses Python 3.12.10 so every
  pinned dependency installs from an official wheel without source compilation.

## Phase 1

- `GET /health` reports the application version from a module-level `__version__` constant
  (`app.__version__ = "0.1.0"`) because the spec does not define a version source.
- Access-token `expires_in` is reported as `ACCESS_TOKEN_EXPIRE_MINUTES * 60` seconds.
- Refresh-token reuse detection matches a presented refresh token by its stored SHA-256 hash; a token
  whose `jti` is unknown (never issued) is treated as `INVALID_TOKEN` without a mass revocation.
- `AdminUserCreate` honours an explicit `is_verified`; when omitted it defaults by role
  (`doctor=false`, otherwise `true`), matching self-registration semantics.
- `PATCH /users/{id}` ignores `None` fields (partial update); a field set to `null` in the body is a
  no-op rather than clearing the stored value, since the schema cannot distinguish "absent" from
  "explicit null" for optional strings and clearing is not a stated requirement.
- Phase 1 introduces no session tables; the lazy stale-session sweep arrives with the session lifecycle
  in Phase 3.

## Phase 2

- Enum columns continue the Phase-1 convention of SQLAlchemy name-based storage with
  `native_enum=False` + a `CHECK` constraint. Column `VARCHAR` widths therefore match the longest enum
  member name rather than the lowercase value; SQLite does not enforce the width and the API always
  serialises the lowercase enum value.
- `ExerciseUpdate`/plan-override merges are re-validated with the full exercise validators; a merge that
  violates a rule (e.g. `tolerance` above half the ROM) is rejected with `422 VALIDATION_ERROR`.
- Plan-exercise factory inserts bypass service validation (test-only); the service path validates every
  override merge before persisting.

## Phase 3

- `coordinate_space` is stored with `length=10` (enough for the `THREE_D` member name) instead of the
  spec's `VARCHAR(2)`, to stay on the name-based enum convention; the serialised value is still `2D`/`3D`.
- Landmark coordinate-range checks (§5.0.5) run in `motion_ingestion` (where `landmark_source` is known)
  rather than in the stateless `Landmark` schema, which cannot see the session's source. They still
  return `422 VALIDATION_ERROR`.
- The `AnalysisRunner` is a no-op in Phase 3: a finalized session reaches `completed` with
  `analysis_status='not_run'` and `review_status='not_applicable'`; Phase 4 installs the real runner via
  `session_service.set_analysis_runner`.
- The synthetic generator builds poses in square (height-relative) units and maps them to
  `image_normalized` coordinates using the video aspect ratio, so preprocessing step P4 recovers the true
  angle identically for any frame size.
