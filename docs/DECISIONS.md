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
- The lazy stale-session sweep referenced by the session lifecycle is implemented from Phase 4; Phase 1
  introduces no session tables.
