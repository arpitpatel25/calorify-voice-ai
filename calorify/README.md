# CalorifyAI V2 Backend

Modular backend for CalorifyAI, deployed as a standalone Lambda function.

## Prerequisites

- Python 3.10+
- pip
- MongoDB Atlas access (credentials in AWS SSM)

## Local Development

### 1. Virtual environment

```bash
python -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r calorify/requirements.txt
```

### 3. Environment variables

Create a `.env` file in the project root:

```env
MONGODB_ATLAS_USER_PASSWORD=<your-password>
MONGODB_CLUSTER_HOST=<cluster-host>
MONGODB_CLUSTER_USER=<cluster-user>
DB_NAME=<database-name>
MY_AWS_REGION=ap-south-1
STAGE=dev
FIREBASE_SECRET_NAME=firebase-admin-credentials
```

Every request to the API must carry a Firebase ID token (Bearer) or an
`X-Admin-Key`. There is no `AUTH_DISABLED` mode — unauthenticated requests
are rejected with `401 Unauthorized`.

### 4. Run the server

```bash
uvicorn calorify.app.server:app --reload
```

Swagger UI: http://localhost:8000/docs

### 5. Example requests

```bash
# List events for a module
curl http://localhost:8000/v2/modules/nutrition/events?user_id=test_user

# Create an event
curl -X POST http://localhost:8000/v2/modules/nutrition/events \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test_user", "data": {}}'
```

## Formatting

```bash
black calorify/
```

## Deployment

Deployed via the **Deploy V2 API to Dev** GitHub Actions workflow (`workflow_dispatch`).

To deploy manually:

```bash
sls deploy --config calorify/serverless.yaml --stage dev
```
