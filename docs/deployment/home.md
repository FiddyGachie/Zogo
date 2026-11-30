# ZOGO Home deployment unit

Frontend project: `home-web`. API and worker: separate managed Python processes.
Database: `ZOGO_DATABASE_URL_HOME`. Approval TTL: `ZOGO_APPROVAL_TTL_SECONDS_HOME=300`.
The deployment does not require redeploying ZOGO Cloud. Hosting facts remain unverified until dated rows exist in `docs/hosting-matrix.md`.
