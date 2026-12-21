# FastAPI Project - Frontend

The frontend is built with [Vite](https://vitejs.dev/), [React](https://react.dev/), [TypeScript](https://www.typescriptlang.org/), [TanStack Query](https://tanstack.com/query), [TanStack Router](https://tanstack.com/router), [Tailwind CSS](https://tailwindcss.com/), and [shadcn/ui](https://ui.shadcn.com/).

## Requirements

- [Bun](https://bun.sh/)

## Quick Start

From the project root, create the local frontend configuration if it is missing, then install the dependencies and start Vite.

```bash
test -f frontend/.env || cp frontend/.env.example frontend/.env
bun install --frozen-lockfile
bun run dev
```

Then open <http://localhost:5173/> in your browser. The [example](.env.example) points to the local API and Mailpit. Keep secrets out of `VITE_*` variables because Vite exposes them to the browser. The [Docker quick start](../README.md#docker-快速启动) serves the built app without this file.

Run `uv run bash scripts/prestart.sh` and `uv run fastapi dev` from the `backend` directory, with PostgreSQL running in Docker Compose. See [../development.md](../development.md) for the complete setup.

To serve the frontend with FastAPI, run `bun run build` from the `frontend` directory before starting the backend. Vite writes only to `backend/app/frontend/` and rejects other output directories before cleaning them. Open `http://localhost:8000` to verify the new build. Production requests use the same origin. The development server still honors `VITE_API_URL`.

Check `frontend/package.json` to see the other available commands.

## Removing the Frontend

If you are developing an API-only app and want to remove the frontend, you can do it easily:

- Remove the `./frontend` directory.

- In the `backend/app/main.py` file, remove the `app.frontend()` call.

- In the `backend/Dockerfile` file, remove the frontend build stage and the `COPY --from=frontend-build` instruction.

- In the `compose.override.yml` file, remove the `playwright` service.

- In the `.github/workflows/deploy.yml` file, remove the **Set up Bun**, **Install frontend dependencies**, and **Build frontend** steps.

- In the `.fastapicloudignore` file, remove the `!backend/app/frontend/` entry.

Done, you now have an API-only app. 🤓

## Generate Client

### Automatically

- From the project root, run the script:

```bash
bash ./scripts/generate-client.sh
```

- Commit the changes.

### Manually

- Make sure the backend is running.

- Download the OpenAPI JSON file from `http://localhost:8000/api/v1/openapi.json` and copy it to a new file `openapi.json` at the root of the `frontend` directory.

- To generate the frontend client, run:

```bash
bun run generate-client
```

- Commit the changes.

Regenerate the client whenever backend changes affect the OpenAPI schema.

## Product catalog and static images

The authenticated catalog is at `/products`. Both roles can manage product details and listings. Only administrators can approve or delete products. See [the permissions and status rules](../docs/api.md).

The login illustration, fallback thumbnail and empty-state samples are prebuilt WebP files in `public/images/`. To regenerate them from the `frontend` directory, run the following local script with Python, httpx and Pillow installed.

```bash
python scripts/generate_images.py
```

Use `--only login` or `--only products` to regenerate one set. The script reads `GOOGLE_GEMINI_BASE_URL`, `GEMINI_MODEL` and `CALLAI_GEMINI_IMAGE_API_KEY` (or `GEMINI_API_KEY`) from the local environment. Keep these variables outside Vite's `VITE_` namespace. The browser serves the static files. The AI button in the form stays disabled until a backend generation endpoint is available.

## Using a Remote API

By default, the built frontend uses the same origin as the FastAPI app. If you want to use a remote API while running the Vite development server, you can set the environment variable `VITE_API_URL` to the URL of the remote API. For example, you can set it in the `frontend/.env` file:

```env
VITE_API_URL=https://my-domain.example.com
```

Then, when you run the frontend, it will use that URL as the base URL for the API.

## Code Structure

The frontend code is structured as follows:

- `frontend/src` - The main frontend code.
- `frontend/public` - Static assets.
- `frontend/src/client` - The generated OpenAPI client.
- `frontend/src/components` - The components of the frontend, including the shadcn/ui components in `frontend/src/components/ui`.
- `frontend/src/hooks` - Custom hooks.
- `frontend/src/lib` - Shared frontend utilities.
- `frontend/src/routes` - The frontend routes and pages.

## End-to-End Testing with Playwright

Use an isolated development database and a local Mailpit instance. These tests create accounts via the development API and exercise real product writes, including a 101-product pagination fixture. The fixture deletes its own products on completion.

The frontend includes initial end-to-end tests using Playwright. To run the tests, you need to have the Docker Compose stack running. Start the stack with the following command:

```bash
docker compose run --rm backend bash scripts/prestart.sh
docker compose up -d --wait backend
```

Then, you can run the tests with the following command:

```bash
bunx playwright test
```

You can also run your tests in UI mode to see the browser and interact with it running:

```bash
bunx playwright test --ui
```

To stop and remove the Docker Compose stack and clean the data created in tests, use the following command:

```bash
docker compose down -v
```

To update the tests, navigate to the tests directory and modify the existing test files or add new ones as needed.

For more information on writing and running Playwright tests, refer to the official [Playwright documentation](https://playwright.dev/docs/intro).
