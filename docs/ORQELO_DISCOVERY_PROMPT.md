# Prompt: collect Orqelo facts for the Social add-on

Paste everything below the line into Claude Code, opened in the **Orqelo**
repository. It only reads code and writes one report file. Send the resulting
`ORQELO_FACTS.md` back.

---

I'm integrating a separate service, **Orqelo Social** (Django + Celery API and
a Vue 3 UI that schedules posts to Instagram, Facebook, LinkedIn, YouTube and
TikTok), into Orqelo as a paid add-on with a "Social" tab. Before I write any
integration code I need facts about this codebase.

Rules:
- **Read only.** Don't change, install, run migrations or start services.
  You may run read-only commands (ls, grep, git log, reading config).
- For every answer give the **file paths** (and line numbers where useful) it
  comes from.
- If you can't find something, write **"Not found"** and where you looked.
  Don't guess, and mark anything you infer as "(inferred)".
- **Never copy secrets** (keys, tokens, passwords, DSNs, connection strings).
  Name the env var or setting instead.
- Write the result to `ORQELO_FACTS.md` at the repo root, using exactly the
  section headings below, then show me a short summary.

## 1. Stack and layout
- Backend language, framework and versions; frontend framework and versions
  (Vue version, build tool, router, state management, UI/component library).
- Repo layout: where backend apps/modules, frontend app and deployment
  config live. Monorepo or several repos?

## 2. Tenants, users and roles
- How a tenant/workspace/business is modeled (model/table name, primary key
  type and format, e.g. int, UUID, slug).
- How users relate to tenants (one or many), and the roles that exist
  (owner/admin/agent...). Which roles should manage social posts (inferred is fine).

## 3. Authentication
- How the frontend authenticates to the backend: session cookie, JWT, other.
- If JWTs exist: library, algorithm (HS256/RS256), where keys come from
  (env var names only), claims included, lifetime, refresh flow.
- Is there an existing way to issue a token for **another service**
  (service-to-service, audience/issuer claims, JWKS endpoint)?
- Where the frontend keeps the token and how API calls attach it
  (file path of the HTTP client/interceptor).

## 4. Plans, billing and entitlements
- Plan tiers and their internal names/IDs, and where they are defined.
- How features/limits per plan are stored and checked (feature flags,
  entitlements, quotas). Example of an existing limit check (file path).
- Billing provider and how add-ons or extra paid features are (or could be)
  represented.

## 5. Notifications to the business owner
- How Orqelo notifies **tenant owners/admins** (not end customers) today:
  email, WhatsApp, in-app, push. Service/class names and file paths.
- For WhatsApp: provider (Cloud API, BSP), how business-initiated messages
  and **message templates** are managed, and whether there is an internal
  function like `notify_owner(tenant, template, params)`.
- Is there an inbound webhook pattern already (how Orqelo receives signed
  webhooks from other services)? Signature scheme if any.

## 6. LLM orchestration layer
- How the multi-LLM layer is called (module/class/function, HTTP endpoint if
  any), its request/response shape, and how the model is chosen (routing config).
- How usage/cost is tracked per tenant.
- Could an external service call it over HTTP today? If not, what would be
  the smallest internal endpoint to expose (inferred)?

## 7. Frontend integration points
- Main layout/navigation file where a new "Social" tab/route would go.
- How routes are registered and guarded (auth, role, plan/feature gate).
- Design tokens: primary colors, font, spacing, dark mode (file paths).
- i18n: libraries used, languages supported, **RTL/Arabic** handling.
- Is embedding a separately built Vue app feasible (micro-frontend, iframe,
  or importing components as a package)? Note any constraints (inferred is fine).

## 8. Deployment and infrastructure
- Where and how it's deployed (server/provider, Docker/compose, process
  manager, reverse proxy, domains/subdomains as named in config).
- Databases/queues/caches in use (Postgres, Redis, Celery/RQ...) and whether
  a new service could share them or should run its own (inferred is fine).
- CI/CD pipeline files.

## 9. Anything that would block or shape this integration
List risks or conventions I should follow (naming, API versioning, error
format, logging, audit trails, data residency), with file paths.
