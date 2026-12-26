# Local Langfuse

This folder runs the official Langfuse self-hosted Docker Compose stack for local
training. It includes Langfuse and its backing services. The stack is deliberately
kept separate from the MCP Notes application; it does not instrument or change
the MCP server.

## Start the local Dashboard

1. Install and start Docker Desktop. The local Compose stack uses several
   containers and needs more disk and memory than a single-container demo.
2. From the repository root, run:

   ```sh
   ./infra/langfuse/start.sh
   ```

   On first run, the script generates random secrets for local Langfuse services
   in `infra/langfuse/.env`, which is ignored by Git. It does not create project
   API keys or configure MCP Notes instrumentation.
3. Check startup and health:

   ```sh
   cd infra/langfuse
   docker compose ps
   curl -fsS http://localhost:3000/api/public/health
   ```

4. Open [http://localhost:3000](http://localhost:3000), choose **Sign up**, and
   create your local account and organization.
5. In the Dashboard, create a project named **MCP Notes**. Keep the project's
   generated API keys in the Dashboard/password manager if you later need them;
   do not put them in this repository. No SDK setup is part of this exercise.
6. Use the project's **Observability / Tracing** interface to inspect traces
   after instrumentation is added on a later day. This project will have no
   application traces yet.

The Dashboard, AI Gateway, MinIO, and backend service ports are bound to
`127.0.0.1`, so this setup is intended for use on this machine only.
PostgreSQL is available to host-side database clients at `127.0.0.1:5433`;
Langfuse containers still connect to it on Docker's internal port `5432`. If
port `5433` is also occupied, set `POSTGRES_HOST_PORT` in `infra/langfuse/.env`
to another unused local port, then restart the stack.

## Stop and retain local data

From this directory:

```sh
docker compose down
```

This stops the containers and keeps their volumes. To start them again, run
`./start.sh` from this directory, or `./infra/langfuse/start.sh` from the
repository root.

## Troubleshooting

- **Port 5432 is already in use:** The host mapping defaults to `5433`, while
  Langfuse continues to use PostgreSQL on Docker's internal port `5432`. If
  `5433` is also occupied, set `POSTGRES_HOST_PORT` in `.env` to another
  unused local port.
- **Langfuse tries to connect to `localhost:5432`:** Start the stack with
  `start.sh`. Docker Compose prioritizes exported shell variables over `.env`;
  the launcher clears the local stack's database/secret variables so that the
  generated Compose settings are used.

**Data removal warning:** `docker compose down -v` deletes Langfuse's local
database, object storage, and other volumes. Only use it when you intentionally
want to erase the local Langfuse instance and its project data.

## Compose source

`docker-compose.yml` is based on the
[official Langfuse Compose deployment](https://github.com/langfuse/langfuse/blob/main/docker-compose.yml).
The image tag defaults to the current Langfuse major version (`4`). Compare this
file with the upstream deployment when updating Langfuse.
