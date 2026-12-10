# The Lost & Found Detective

**An AI-powered campus Lost & Found platform that connects lost-item reports with found-item submissions through a coordinated five-agent workflow.**

Live Cloud Run URL: `https://lost-found-detective-<hash>-el.a.run.app` *(replace with deployed service URL)*

---

## The Problem

Educational institutions, public spaces, and large events frequently experience cases of lost and misplaced belongings, such as identification cards, electronic devices, wallets, books, and personal accessories. Identifying and returning these items to their rightful owners is often a manual and time-consuming process, as lost and found reports are maintained separately and matching information is difficult.

## The Solution

**The Lost & Found Detective** replaces manual spreadsheet matching with an autonomous, privacy-preserving multi-agent pipeline powered by Google Gemini on Vertex AI and Google Cloud. Whenever a user submits a lost or found report (with photo, description, timestamp, and campus location), five single-responsibility agents analyse the item, redact personal IDs, score candidate matches inline inside the create request with a timeout, generate non-revealing verification questions from hidden details, notify both parties, and coordinate pickup at the nearest staffed campus desk using a one-time pickup code confirmed at the Security Desk.

---

## Architecture Diagram

```mermaid
flowchart TD
    User["Campus User & Security Desk"] -->|"HTTPS + Jinja2 / Vanilla JS + HttpOnly Cookie"| CloudRun["Cloud Run (FastAPI + Uvicorn)"]
    CloudRun --> Orchestrator["Agent Orchestrator (app/agents/orchestrator.py)"]

    Orchestrator -->|"1. Multimodal Extract + Blur + Embed"| Intake["Intake Agent (app/agents/intake.py)"]
    Orchestrator -->|"2. Inline Timeout-Bounded Pre-filter + Score"| Matching["Matching Agent (app/agents/matching.py)"]
    Orchestrator -->|"3. 3 Questions + Atomic Evaluation"| Verification["Verification Agent (app/agents/verification.py)"]
    Orchestrator -->|"4. In-App Alerts"| Notification["Notification Agent (app/agents/notification.py)"]
    Orchestrator -->|"5. State Machine + Pickup Code + Desk Confirm"| Recovery["Recovery Coordinator Agent (app/agents/recovery.py)"]

    Intake -->|"google-genai (Vertex AI asia-south1)"| Gemini["Google Gemini (gemini-2.5-flash + gemini-embedding-001)"]
    Verification -->|"Structured JSON Output"| Gemini
    Intake -->|"Blurred & Private JPEG Objects"| GCS["Google Cloud Storage (Private Bucket)"]
    Orchestrator -->|"Reports, Matches, Claims, Logs"| Firestore["Google Cloud Firestore"]
    Notification -->|"Notifications"| Firestore
    CloudRun -->|"TOKEN_PEPPER & STAFF_PASSCODE"| SecretMgr["Google Secret Manager"]
    CloudRun -->|"Structured JSON stdout"| CloudLog["Google Cloud Logging"]
```

---

## Multi-Agent Workflow (Step by Step)

1. **Intake Agent (`app/agents/intake.py`)**
   - Validates JPEG/PNG/WebP uploads via magic bytes, 5 MB size cap, and 25 MP pixel-count limit (`app/services/image_service.py`), strips EXIF/GPS metadata, and resizes to max 1024 px.
   - Uses Gemini multimodal structured JSON extraction (`app/services/gemini_client.py`) to detect category, sub-type, colours, brand, material, distinguishing marks, visible text, and personal ID presence.
   - Blurs public thumbnails of ID cards via Pillow Gaussian blur while keeping clean originals private; splits public attributes from private verification details; computes the normalized-description embedding **once**.
2. **Matching Agent (`app/agents/matching.py`)**
   - Runs automatically on every new report **inline inside the create request** with a `5.0 s` timeout (`MATCH_TIMEOUT_SECONDS`) so Cloud Run CPU throttling cannot stall it.
   - Pre-filters opposite-type active reports by compatible category, post-loss 14-day window (with a 30-minute tolerance for estimated lost times), and haversine campus distance (`app/services/geo.py`).
   - Scores remaining candidates with a pure weighted formula (`embedding_similarity` 0.45, `attribute_overlap` 0.30, `time_proximity` 0.15, `location_proximity` 0.10 in `app/config.py`) and stores a plain-English reason.
3. **Verification Agent (`app/agents/verification.py`)**
   - Generates 3 non-revealing verification questions strictly from private details that cannot be answered from public text or photos. If private details are too sparse, routes straight to `locked_manual_review`.
   - Combines a Gemini structured verdict with a deterministic keyword check. Enforces 3 attempts atomically (`ClaimRepository.atomic_update`, using `@firestore.transactional` in Firestore) before flagging manual review. If Gemini fails at runtime, falls back to manual review and **never auto-approves**.
4. **Notification Agent (`app/agents/notification.py`)**
   - Delivers owner-authenticated in-app notices for both sides across stages (`possible_match`, `questions_waiting`, `verified`, `pickup_arranged`, `returned`, `manual_review_required`) behind a `NotificationChannel` interface extensible to email.
5. **Recovery Coordinator Agent (`app/agents/recovery.py`)**
   - Enforces the item state machine (`reported -> matched -> claimed -> verified -> pickup_scheduled -> returned`, plus `closed` / `expired`) and rejects invalid transitions.
   - Assigns the nearest staffed campus desk and issues a one-time pickup code. The **Security Desk** (`/desk`) confirms the pickup code using `STAFF_PASSCODE` from Secret Manager to mark the item `returned`.

---

## Problem Statement to Feature, File, and Test Mapping

| Problem Statement Requirement | Feature Implemented | Primary Files | Automated Tests |
| :--- | :--- | :--- | :--- |
| *"lost and misplaced belongings, such as identification cards, electronic devices, wallets, books, and personal accessories"* | Fixed 11 campus coordinates, 9 item categories, 10 seeded fake items with matching pairs, and an isolated `"Try the demo"` 2-minute journey. | [`app/config.py`](app/config.py), [`app/models/enums.py`](app/models/enums.py), [`app/services/seed.py`](app/services/seed.py), [`app/api/demo.py`](app/api/demo.py) | `test_campus_locations_all_configured`, `test_seed_demo_data_populates_matching_pairs`, `test_try_the_demo_isolated_journey` |
| *"Identifying and returning these items ... is often a manual and time-consuming process, as lost and found reports are maintained separately"* | Unified repository layer, paginated `/browse` filters, server-rendered HTML detail views, and Security Desk handoff (`/desk`). | [`app/repositories/base.py`](app/repositories/base.py), [`app/templates/browse.html`](app/templates/browse.html), [`app/templates/desk.html`](app/templates/desk.html) | `test_public_pages_render_full_html_and_accessibility`, `test_authenticated_journey_pages_render_full_html` |
| *"connects lost-item reports with found-item submissions by analysing images, descriptions, timestamps, and locations"* | Multimodal Gemini intake extraction, Pillow EXIF strip + pixel limit + ID blur, single-pass embeddings, and haversine + temporal scoring. | [`app/agents/intake.py`](app/agents/intake.py), [`app/services/image_service.py`](app/services/image_service.py), [`app/services/geo.py`](app/services/geo.py) | `test_intake_redacts_id_card_photo_and_computes_embedding`, `test_exif_metadata_is_stripped_and_image_resized`, `test_rejects_excessive_pixel_count`, `test_haversine_distance_sanity` |
| *"autonomously identify potential matches"* | Timeout-bounded inline matching inside `POST /api/reports`, cheap pre-filtering, and pure weighted scoring with readable reasons. | [`app/agents/matching.py`](app/agents/matching.py), [`app/api/reports.py`](app/api/reports.py) | `test_prefilter_rejects_same_type_incompatible_and_bad_time`, `test_prefilter_allows_small_lost_time_estimate_tolerance`, `test_score_candidate_ranks_close_matching_pair_higher` |
| *"verify ownership through relevant questions"* | 3 non-revealing questions from private details, Gemini + deterministic checks, atomic 3-attempt cap, sparse/AI-failure manual review fallback. | [`app/agents/verification.py`](app/agents/verification.py), [`app/api/claims.py`](app/api/claims.py) | `test_verification_attempt_limit_locks_after_three_failures`, `test_sparse_private_details_route_straight_to_manual_review`, `test_ai_failure_fallback_never_auto_approves_claim` |
| *"notify users about possible matches"* | Authenticated per-report notifications at every stage behind extensible `NotificationChannel`. | [`app/agents/notification.py`](app/agents/notification.py), [`app/api/notifications.py`](app/api/notifications.py) | `test_private_detail_redaction_and_token_enforcement`, `test_full_api_match_claim_verify_and_security_desk_return` |
| *"facilitate the recovery of belongings through a coordinated agentic workflow"* | Shared orchestrator, agent activity timeline, validated state machine, nearest staffed desk, pickup code, and Security Desk passcode return confirmation. | [`app/agents/orchestrator.py`](app/agents/orchestrator.py), [`app/agents/recovery.py`](app/agents/recovery.py), [`app/api/desk.py`](app/api/desk.py) | `test_valid_full_recovery_lifecycle`, `test_invalid_transitions_rejected`, `test_security_desk_passcode_and_pickup_code_return` |

---

## Google Services Used

| Google Service | Purpose in Architecture | Implementation |
| :--- | :--- | :--- |
| **Google Gemini (`google-genai` on Vertex AI)** | Multimodal image/text intake (`GEMINI_MODEL=gemini-2.5-flash`), single-pass embeddings (`EMBEDDING_MODEL=gemini-embedding-001`), verification question generation, and conservative answer evaluation with structured JSON schemas. | [`app/services/gemini_client.py`](app/services/gemini_client.py) |
| **Google Cloud Firestore** | Persistent collections (`items`, `matches`, `claims`, `notifications`) with transactional atomic claim updates and composite indexes. | [`app/repositories/firestore_repo.py`](app/repositories/firestore_repo.py) |
| **Google Cloud Storage** | Private bucket storing blurred public thumbnails and private original images served via short-lived signed URLs or authenticated backend stream. | [`app/repositories/storage.py`](app/repositories/storage.py), [`app/api/media.py`](app/api/media.py) |
| **Google Secret Manager** | Injects `TOKEN_PEPPER` and `STAFF_PASSCODE` into Cloud Run environment variables with no secrets in code or git history. | [`app/config.py`](app/config.py) |
| **Google Cloud Logging** | Single-line JSON logs written to `stdout` for automatic Cloud Logging ingestion without leaking tokens or emails. | [`app/logging_config.py`](app/logging_config.py) |
| **Google Cloud Run** | Public serverless deployment (`python:3.12-slim`, non-root user, `$PORT`, `/health` probe, `--min-instances=1 --max-instances=1`). | [`Dockerfile`](Dockerfile), [`app/api/health.py`](app/api/health.py) |

---

## Security & Accessibility Highlights

* **URL Fragment -> `HttpOnly` Cookie + CSRF**: Management links carry `#token=...` in the URL fragment; `POST /api/auth/session` exchanges it for an `HttpOnly`, `SameSite=Strict` (`Secure` in production) cookie so tokens never hit request logs. State-changing `POST` endpoints enforce double-submit CSRF tokens (`X-CSRF-Token` matching `lfd_csrf` cookie).
* **Upload & Prompt Hardening**: Magic-byte verification (JPEG/PNG/WebP), 5 MB and 25 MP pixel-count limits, Pillow re-encoding with EXIF stripping, automatic Gaussian blur on ID cards, CSP (`script-src 'self'`), security headers, restricted CORS, sliding-window rate limits on report creation (`20/min`), claims (`15/min`), and Security Desk passcodes (`10/min`).
* **WCAG 2.2 AA**: `lang="en"`, skip-to-content link, semantic landmarks (`header`, `nav`, `main`, `footer`), sequential headings, `<label for="...">` on every input, `aria-describedby` field errors, `aria-live="polite"` status regions, 360 px responsive CSS, and `prefers-reduced-motion` support.

---

## Testing & Verification Results

All tests run offline with zero network calls and zero cloud credentials (Gemini calls mocked in `tests/conftest.py`):

* **Lint**: `python -m ruff check app tests` — **All checks passed**
* **Type Check**: `python -m mypy app` — **Success: no issues found in 43 source files**
* **Test Suite & Coverage**: `python -m pytest --cov=app --cov-report=term-missing -v` — **48 passed, 94% coverage** across unit, security, API, and server-rendered HTML/accessibility checks.

CI runs `ruff`, `mypy`, and `pytest --cov` on every push to `main` via [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## Local Setup (Zero Cloud Credentials Required)

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate

pip install -r requirements-dev.txt
cp .env.example .env

uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

Open `http://127.0.0.1:8080` and click **Try the demo** to walk through the complete journey in under two minutes.

---

## Deployment to Google Cloud Run (`asia-south1`)

```bash
export PROJECT_ID="your-gcp-project-id"
export REGION="asia-south1"
export BUCKET_NAME="${PROJECT_ID}-lost-found-media"
export SA_NAME="lost-found-sa"
export SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

gcloud config set project "${PROJECT_ID}"
```

### 1. Enable APIs

```bash
gcloud services enable \
  run.googleapis.com \
  firestore.googleapis.com \
  storage.googleapis.com \
  secretmanager.googleapis.com \
  aiplatform.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com
```

### 2. Create Firestore Database, Composite Index & Private Bucket

```bash
gcloud firestore databases create --location="${REGION}" --type=firestore-native

# Composite index for pair lookups in matches collection
gcloud firestore indexes composite create \
  --collection-group=matches \
  --field-config=field-path=lost_item_id,order=ascending \
  --field-config=field-path=found_item_id,order=ascending

# Composite index for claim lookups
gcloud firestore indexes composite create \
  --collection-group=claims \
  --field-config=field-path=lost_item_id,order=ascending \
  --field-config=field-path=match_id,order=ascending

gcloud storage buckets create "gs://${BUCKET_NAME}" \
  --location="${REGION}" \
  --uniform-bucket-level-access \
  --public-access-prevention
```

### 3. Create Least-Privilege Service Account & Secrets

```bash
gcloud iam service-accounts create "${SA_NAME}" \
  --display-name="Lost & Found Detective Cloud Run SA"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/datastore.user"

gcloud storage buckets add-iam-policy-binding "gs://${BUCKET_NAME}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/storage.objectAdmin"

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/aiplatform.user"

openssl rand -hex 32 | gcloud secrets create lost-found-token-pepper --data-file=-
printf '%s' 'ChooseAStrongDeskPasscode!' | gcloud secrets create lost-found-staff-passcode --data-file=-

for SECRET in lost-found-token-pepper lost-found-staff-passcode; do
  gcloud secrets add-iam-policy-binding "${SECRET}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="roles/secretmanager.secretAccessor"
done
```

### 4. Deploy to Cloud Run (`--min-instances=1 --max-instances=1`)

```bash
gcloud run deploy lost-found-detective \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --min-instances=1 \
  --max-instances=1 \
  --service-account "${SA_EMAIL}" \
  --set-secrets "TOKEN_PEPPER=lost-found-token-pepper:latest,STAFF_PASSCODE=lost-found-staff-passcode:latest" \
  --set-env-vars "APP_ENV=production,STORAGE_BACKEND=gcp,USE_VERTEX_AI=true,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},GCS_BUCKET_NAME=${BUCKET_NAME},GEMINI_MODEL=gemini-2.5-flash,EMBEDDING_MODEL=gemini-embedding-001"
```

### Likely Cost & Teardown After Judging

* **Estimated Cloud Run Cost (`--min-instances=1 --max-instances=1`, 1 vCPU / 512 MiB in `asia-south1`)**: keeping 1 warm idle instance uses ~2.59M vCPU-seconds/month (above the 180k free-tier vCPU-seconds), typically around **\$12–\$18 USD/month** while kept running, plus minimal Firestore/GCS/Gemini Flash usage for hackathon traffic.
* **Shutdown After Judging**:
  ```bash
  gcloud run services delete lost-found-detective --region asia-south1 --quiet
  ```

---

## Limitations & Future Work

* **Single-instance in-memory rate limiting**: relies on `--max-instances=1` (as configured above) rather than a shared Redis store; migrating `InMemoryRateLimiter` to Memorystore/Redis would allow horizontal autoscaling.
* **Email notifications**: `NotificationAgent` is abstracted behind `NotificationChannel`, so an SMTP / SendGrid / Gmail channel can be plugged in without modifying the orchestrator.
* **Security Desk auth**: currently protected by a rate-limited Secret Manager passcode (`STAFF_PASSCODE`); production campus deployments can upgrade this to institutional OIDC/SSO.
#   p r o m p t - w a r  
 