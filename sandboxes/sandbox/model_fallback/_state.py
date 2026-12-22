"""Factory policy persistence and atomic registration of an existing T3 conversation."""
from ._models import Policy


class FallbackStateMixin:
    def get_fallback_policy(self) -> Policy:
        # Compatibility read (ADR 0239 decision 6): the Orchestration Spec's fallback section is retired,
        # so no stored policy remains. Until this package is deleted (#727 BE-2), reads answer the
        # built-in disabled policy, which keeps default-mode enrollments without a fallback sequence.
        return Policy()

    def save_fallback_policy(self, policy: Policy) -> Policy:
        # Refused rather than stored: no section holds a policy, and a silent no-op would report a save that did not happen.
        raise ValueError("Model Fallback is retired (ADR 0239): its policy can no longer be saved.")

    def register_existing_thread(self, app):
        # BEGIN IMMEDIATE serializes concurrent imports, including imports through different workers.
        from sandbox.apps._models import FactoryAppRecord, derive_app_slug
        with self._tx() as conn:
            rows = conn.execute("SELECT data_json FROM apps WHERE sandbox_id = ?", (app.sandbox_id,)).fetchall()
            for (raw,) in rows:
                current = FactoryAppRecord.model_validate_json(raw)
                if current.thread_id == app.thread_id:
                    return current, False
            slugs = {row[0] for row in conn.execute("SELECT slug FROM apps").fetchall()}
            app = app.model_copy(update={"slug": derive_app_slug(app.title, app.slug, existing_slugs=slugs)})
            self._db_put_app(conn, app)
            return app, True
