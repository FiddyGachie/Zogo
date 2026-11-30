# ZOGO Cloud deployment unit

Frontend project: `cloud-web`. API and worker: separate managed Python processes.
Database: `ZOGO_DATABASE_URL_CLOUD`. Approval TTL: `ZOGO_APPROVAL_TTL_SECONDS_CLOUD=900`.
The deployment does not require redeploying ZOGO Home. Hosting facts remain unverified until dated rows exist in `docs/hosting-matrix.md`.
