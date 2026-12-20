# Explee workflow add-ons

These six additions extend the existing campaign-creation upgrade. They are a separate delivery,
not a replacement for the earlier package. No production deployment or real-company send occurred.

- [Add-on context and installation](ADD_ON_CONTEXT.md): what changed, why, exact adaptation,
  operating controls, budgets, reconciliation, privacy and remaining prerequisites.
- [Explee context and official API documentation](EXPLEE_CONTEXT.md): verified public workflow,
  unknown internals, and the complete captured official agent guide and API reference inline.
- [Official API snapshots](official-api/): full OpenAPI JSON, Markdown references and capture manifest.
- [Verification](VERIFICATION.md): actual local checks, browser flow and external-validation limits.

Open `/projects/{project-id}/addons` from an owned business workspace. Admins can change data;
other owners' projects and operation results remain inaccessible. Each paid acquisition needs an
approved filter plan, explicit paid confirmation, real provider binding, Postgres and existing approved
campaign/month budget scopes. No fake provider is selected implicitly.

The portable ZIP additionally contains `changed-files/`, patches, Git bundles, screenshots and a
package manifest. Install with ONE compatible method described in its top-level README.
