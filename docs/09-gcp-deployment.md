# 09. Deployment

| Part | Where |
|---|---|
| Frontend | Vercel, https://swasthyagrid.vercel.app, built from every push to `master` |
| Backend | Google Cloud Run, service `swasthyagrid-api`, region `us-central1`, deployed by hand |
| Secrets | Secret Manager: `sarvam-api-key`, `logistics-service-token` |
| Data | Bundled seed data (`DATA_SOURCE=seed`). Firestore is optional |

## First deployment

```bash
cd backend
export GCP_PROJECT_ID=<your project>
bash scripts/setup_secrets.sh                # stores SARVAM_API_KEY from your shell in Secret Manager
cp deploy.env.yaml.example deploy.env.yaml   # set FRONTEND_ORIGINS
bash scripts/deploy.sh
```

`deploy.sh` builds with Cloud Build and deploys with at most one instance, because the simulation, register drafts and page scans live in memory. It scales to zero to stay in the free tier.

## Changing the Sarvam key

Add a new version of `sarvam-api-key`, then deploy a new revision. Instances that are already running keep the old key.

## Check a deployment

```bash
curl https://<service url>/health
curl https://<service url>/api/v1/register/status     # names the Sarvam models in use
curl -H "content-type: application/json" -d '{"message":"Kota mein kitne PHC critical hain?"}' https://<service url>/api/v1/ask
```

The last call is the important one. The first two pass even when the key has no credits.

## Roll back

```bash
gcloud run services update-traffic swasthyagrid-api --to-revisions <revision>=100 --region us-central1 --project <your project>
```

`.github/workflows/ci-cd.yml` runs lint, tests and builds. It does not deploy.
