# Deploying GladAItor with Vercel and Neon

The website and API run on Vercel, event data is stored in Neon, and the match machine
connects to the API over HTTPS. The match machine does not need an incoming port or tunnel.
The site remains available when the match machine is offline, but queued jobs and live
matches wait for it to reconnect.

## Vercel project

1. Push the intended, tested commit to the Git branch Vercel will deploy, then import the
   repository into Vercel. Use the repository root as the root directory, choose the FastAPI
   framework if prompted, and use Node.js 22.12 or newer. The FastAPI entry point, frontend
   build command and Singapore function region are configured in the repo.
2. Set these **Production** environment variables before deploying:
   - `DATABASE_URL`: the pooled PostgreSQL connection string from the Neon `gladaitor`
     project. It includes a password; treat the entire value as a secret.
   - `GLADAITOR_ADMIN_PASSWORD`: a unique organiser password, at least 12 characters.
   - `GLADAITOR_HOST_TOKEN`: a random secret of at least 32 characters. Use the same token
     only on the match machine.
3. Deploy and check the Vercel build and function logs. The app creates no schema at runtime:
   run `PostgresStore(DATABASE_URL).initialize()` as a deliberate setup step for a new database.
   The connected Singapore Neon project already has the required tables.
4. In Vercel, open the project's **Settings → Domains**, add
   `gladaitor.manan1511.me`, and follow the DNS instructions Vercel shows. Verify the domain
   and HTTPS certificate before handing out the link. Keep any existing domain records for
   other sites intact.

Use separate secrets and ideally a separate Neon database for preview deployments. Production
uses the event ID `main`; Git preview deployments default to an ID based on the commit SHA.
`GLADAITOR_EVENT_ID` explicitly overrides that choice, so do not set the same value in preview
and production. Sessions and team revocations are isolated by event ID.

## Match machine and audience

On the organiser's machine, follow [host/README.md](../host/README.md) to install WSL2,
update the checkout to the deployed commit, build the Docker worker, prepare the house bots,
and start the host agent. Set
`GLADAITOR_HOST_TOKEN` to the Vercel value and use
`--server https://gladaitor.manan1511.me`. Keep the machine awake and connected during matches.

Sign in at `/admin`, create teams and distribute their join codes, and monitor the match
machine status and queue. Participants sign in and upload their ZIPs on the website. For a
round, use the organiser controls to start the live job; the host runs each fight and publishes
its turns as it happens. If a bot fails, the stage can wait for an organiser's ruling. Open
`/tv` on the hall display and on spectators' devices. The **Battle only** control hides the
standings; tap or move the pointer to reveal screen controls.

## Before an event

- Exercise sign-in, a real ZIP upload and validation, a live round, a failure ruling and the TV
  viewer using the actual Vercel domain and Docker worker. Verify that results appear only
  after each fight and that interrupted connections recover.
- Test the expected number of simultaneous spectators on the deployed setup. A local burst
  test is not a substitute for a sustained venue test; Vercel and Neon usage limits and
  network latency can affect the live experience.
- Monitor Neon storage and Vercel usage. Uploads and replays are stored in Neon; chunked
  uploads keep individual requests below the function request-size limit.
- Back up both the Neon database and the host event directory. The host's existing event
  backup does not include the website's Neon database.

See the [organiser runbook](organiser-runbook.md) for match-machine recovery and event operation.
