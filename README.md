# TOEFL Practice

Flask grammar/structure practice app that recreates the legacy Macromedia Director quiz in the browser, with a partner JSON API so another webapp can run sessions and store scores elsewhere.

This is **not** a full TOEFL iBT (no Listening / Speaking / Writing).

## Quick start

```powershell
cd TOEFL-Practice
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000/`.

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `SECRET_KEY` | `dev-secret-key-change-me` | Flask cookie signing |
| `ADMIN_PASSWORD` | `admin` | Admin UI password |
| `API_KEY` | `dev-api-key-change-me` | Partner API (`X-API-Key`) |
| `API_SIGNING_SECRET` | same as `SECRET_KEY` | HMAC for webhooks + `/launch` tokens |
| `API_CORS_ORIGINS` | `*` | Comma-separated allowed Origins for `/api/*` |
| `PUBLIC_BASE_URL` | _(empty)_ | External base for launch URLs (e.g. `http://localhost:5020` or `https://host/toefl`) |
| `APPLICATION_ROOT` | _(empty)_ | Path prefix behind reverse proxy (e.g. `/toefl`) |

## Docker

```powershell
cd TOEFL-Practice
docker build -t toefl-practice .
docker run --rm -p 5020:5000 `
  -e SECRET_KEY=change-me `
  -e API_KEY=change-me `
  -e API_SIGNING_SECRET=change-me `
  -e PUBLIC_BASE_URL=http://localhost:5020 `
  -v toefl_sessions:/app/data/sessions `
  toefl-practice
```

Health check: `GET /healthz`. When mounted under nginx at `/toefl/`, set `APPLICATION_ROOT=/toefl` and `PUBLIC_BASE_URL=https://<host>/toefl`.

## Practice flow

1. Home → pick an exam
2. **Start (type + categories)** → choose a macro section and/or fine categories
3. Answer 20 questions one at a time
4. Results show score, category breakdown, study suggestions, and **Retake weak areas**

## Re-extract Director bank

Requires `director_dir_out\director\chunks\` from projectorRays:

```powershell
python extract_director_bank.py
```

Writes:

- `data\director_bank.json`
- `data\director_extracted.json` (exam_code `director_extracted`)
- `data\category_map.json`

Unkeyed dumps belong under `data\_raw\` so they are not loaded as exams.

## Partner API

All `/api/v1/*` routes require header:

```http
X-API-Key: <API_KEY>
```

Answer keys (`correct_choice_index`) are omitted until submit.

### List exams

```powershell
curl -s -H "X-API-Key: dev-api-key-change-me" http://127.0.0.1:5000/api/v1/exams
```

### Create session → answer → submit

```powershell
# create
curl -s -X POST http://127.0.0.1:5000/api/v1/sessions `
  -H "X-API-Key: dev-api-key-change-me" `
  -H "Content-Type: application/json" `
  -d "{\"exam_code\":\"director_extracted\",\"macro_id\":\"all\",\"n\":5,\"client_ref\":\"student-123\",\"callback_url\":\"https://example.com/hooks/toefl\"}"

# answer (use session_id from response)
curl -s -X POST http://127.0.0.1:5000/api/v1/sessions/<session_id>/answer `
  -H "X-API-Key: dev-api-key-change-me" `
  -H "Content-Type: application/json" `
  -d "{\"choice\":0,\"action\":\"next\"}"

# submit
curl -s -X POST http://127.0.0.1:5000/api/v1/sessions/<session_id>/submit `
  -H "X-API-Key: dev-api-key-change-me" `
  -H "Content-Type: application/json" `
  -d "{}"
```

### Hosted UI launch + signed callback

1. Partner calls `POST /api/v1/launch-token` with `exam_code`, optional `callback_url`, `return_url`, `client_ref`.
2. Redirect the student to the returned `launch_url`.
3. On submit, this app POSTs the scored JSON to `callback_url` with:

```http
Content-Type: application/json
X-Webhook-Signature: sha256=<hex>
```

4. Then redirects to `return_url?session_id=...&client_ref=...` (score is not in the query string).

### Verify HMAC (Python)

```python
import hashlib, hmac, json

def verify(body: bytes, signature: str, secret: str) -> bool:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={digest}", signature or "")
```

Use the **raw request body** bytes, not a re-serialized dict.

## Smoke tests

```powershell
python smoke_test_app.py
```

## Admin

`/login` (default password `admin`) → edit exams, questions, and category macros.
